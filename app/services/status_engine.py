# -*- coding: utf-8 -*-
"""订单 9 态流转引擎、双编号匹配与财务核销汇总服务。"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from ..db import add_timeline_event, now_str

ORDER_STATES: list[dict[str, str]] = [
    {"key": "ordering", "label": "下单中", "hint": "已上传采购合同/PI", "color": "blue"},
    {"key": "deposit", "label": "定金水单", "hint": "支付定金并上传水单（无定金可跳过）", "color": "amber"},
    {"key": "producing", "label": "生产中", "hint": "上传工厂回签件后进入生产", "color": "indigo"},
    {"key": "ready", "label": "已完货", "hint": "按合同交期或已确认完工", "color": "teal"},
    {"key": "inspecting", "label": "验货", "hint": "上传验货照并核对彩盒/外箱", "color": "purple"},
    {"key": "shipped", "label": "出货", "hint": "导入装箱单并填写实际出货时间", "color": "cyan"},
    {"key": "domestic_transit", "label": "国内在途", "hint": "报关单上传前的国内运输阶段", "color": "sky"},
    {"key": "intl_transit", "label": "国外在途", "hint": "上传报关单后进入国外在途", "color": "orange"},
    {"key": "received", "label": "已收货", "hint": "上传海外仓进仓单完成闭环", "color": "green"},
]

STATE_RANK: dict[str, int] = {s["key"]: i for i, s in enumerate(ORDER_STATES)}
STATE_LABEL: dict[str, str] = {s["key"]: s["label"] for s in ORDER_STATES}

FILE_TYPES: dict[str, str] = {
    "contract_excel": "原始采购合同(Excel)",
    "contract_stamped": "我司/工厂盖章件",
    "contract_countersigned": "工厂回签件",
    "deposit_slip": "定金水单",
    "packing_list": "出货装箱单",
    "inspection_photo": "验货照片",
    "color_box": "彩盒文件",
    "outer_carton": "外箱文件",
    "customs_decl": "报关单",
    "warehouse_receipt": "海外仓进仓单",
    "payment_slip": "尾款/杂费水单",
    "other": "其他留底材料",
}

FILE_TO_TARGET_STATE: dict[str, str] = {
    "contract_excel": "ordering",
    "deposit_slip": "deposit",
    "contract_countersigned": "producing",
    "inspection_photo": "inspecting",
    "packing_list": "shipped",
    "customs_decl": "intl_transit",
    "warehouse_receipt": "received",
}


def norm_order_key(s: str) -> str:
    return re.sub(r"\s+", "", (s or "")).upper()


def match_order_id(conn: sqlite3.Connection, raw_order_no: str) -> int | None:
    """按双编号体系（合同号 order_no / 内部单号 internal_no）匹配订单 ID。"""
    key = norm_order_key(raw_order_no)
    if not key:
        return None
    rows = conn.execute("SELECT id, order_no, internal_no FROM orders").fetchall()
    for r in rows:
        if norm_order_key(r["order_no"]) == key:
            return int(r["id"])
        if r["internal_no"]:
            parts = [norm_order_key(p) for p in re.split(r"[,;/，\s]+", r["internal_no"]) if p.strip()]
            if key in parts:
                return int(r["id"])
    return None


def advance_status_by_file(
    conn: sqlite3.Connection,
    order_id: int,
    file_type: str,
    operator: str,
    file_name: str = "",
) -> str | None:
    """上传指定材料后自动向前推进订单状态（若未手动钉住）。"""
    row = conn.execute(
        "SELECT status, status_pinned, has_deposit FROM orders WHERE id = ?", (order_id,)
    ).fetchone()
    if not row:
        return None
    cur_status = row["status"]
    target = FILE_TO_TARGET_STATE.get(file_type)
    if not target:
        return cur_status
    if target == "deposit" and not row["has_deposit"]:
        return cur_status
    if row["status_pinned"]:
        return cur_status

    cur_rank = STATE_RANK.get(cur_status, 0)
    tgt_rank = STATE_RANK.get(target, 0)
    if tgt_rank > cur_rank:
        conn.execute(
            "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
            (target, now_str(), order_id),
        )
        add_timeline_event(
            conn,
            order_id,
            "status_auto",
            f"状态自动推进：{STATE_LABEL.get(cur_status, cur_status)} → {STATE_LABEL.get(target, target)}",
            f"触发材料：{FILE_TYPES.get(file_type, file_type)}（{file_name}）",
            operator,
        )
        return target
    return cur_status


def calc_order_finance(conn: sqlite3.Connection, order_row: sqlite3.Row | dict[str, Any]) -> dict[str, float]:
    oid = int(order_row["id"])
    total_amount = float(order_row["total_amount"] or 0.0)
    rows = conn.execute(
        "SELECT category, COALESCE(SUM(amount), 0) AS s FROM payments WHERE order_id = ? GROUP BY category",
        (oid,),
    ).fetchall()
    by_cat = {r["category"]: float(r["s"] or 0.0) for r in rows}
    deposit_paid = round(by_cat.get("deposit", 0.0), 2)
    balance_paid = round(by_cat.get("balance", 0.0), 2)
    paid_goods = round(deposit_paid + balance_paid, 2)
    extra_fees = round(by_cat.get("extra_fee", 0.0), 2)
    unpaid_goods = round(max(0.0, total_amount - paid_goods), 2)
    return {
        "total_amount": round(total_amount, 2),
        "deposit_paid": deposit_paid,
        "balance_paid": balance_paid,
        "paid_goods": paid_goods,
        "unpaid_goods": unpaid_goods,
        "extra_fees": extra_fees,
    }
