# -*- coding: utf-8 -*-
"""全站统筹 AI 秘书服务：注入实时全库订单/财务/交期/待办/装箱上下文，支持云端 LLM 与本地规则双引擎。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from .. import llm_client
from .status_engine import STATE_LABEL, calc_order_finance


def build_workspace_snapshot(conn: sqlite3.Connection) -> dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d")
    soon = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")

    orders = conn.execute(
        """SELECT o.*, COALESCE(s.name, '未指定工厂') AS supplier_name
           FROM orders o LEFT JOIN suppliers s ON o.supplier_id = s.id
           ORDER BY o.updated_at DESC"""
    ).fetchall()

    status_counts: dict[str, int] = {}
    overdue_orders: list[dict[str, Any]] = []
    soon_orders: list[dict[str, Any]] = []
    unpaid_list: list[dict[str, Any]] = []
    order_briefs: list[dict[str, Any]] = []
    total_contract = 0.0
    total_paid_goods = 0.0
    total_unpaid_goods = 0.0
    total_extra_fees = 0.0

    for o in orders:
        st = o["status"]
        status_counts[STATE_LABEL.get(st, st)] = status_counts.get(STATE_LABEL.get(st, st), 0) + 1
        fin = calc_order_finance(conn, o)
        total_contract += fin["total_amount"]
        total_paid_goods += fin["paid_goods"]
        total_unpaid_goods += fin["unpaid_goods"]
        total_extra_fees += fin["extra_fees"]

        dl = o["current_delivery_date"] or o["contract_delivery_date"]
        if dl and st in ("ordering", "deposit", "producing", "ready", "inspecting"):
            if dl < today:
                overdue_orders.append({"order_no": o["order_no"], "supplier": o["supplier_name"], "deadline": dl, "status": STATE_LABEL.get(st, st)})
            elif dl <= soon:
                soon_orders.append({"order_no": o["order_no"], "supplier": o["supplier_name"], "deadline": dl, "status": STATE_LABEL.get(st, st)})

        if fin["unpaid_goods"] > 0:
            unpaid_list.append({"order_no": o["order_no"], "supplier": o["supplier_name"], "unpaid": fin["unpaid_goods"], "total": fin["total_amount"]})

        if len(order_briefs) < 35:
            order_briefs.append(
                {
                    "order_no": o["order_no"],
                    "internal_no": o["internal_no"],
                    "supplier": o["supplier_name"],
                    "status": STATE_LABEL.get(st, st),
                    "delivery": dl,
                    "ship_date": o["actual_ship_date"],
                    "total": fin["total_amount"],
                    "unpaid": fin["unpaid_goods"],
                }
            )

    unlinked_packing = conn.execute("SELECT COUNT(*) AS c FROM packing_items WHERE order_id IS NULL").fetchone()["c"]
    todos = [
        dict(r)
        for r in conn.execute(
            "SELECT title, urgency, due_date FROM todos WHERE is_done = 0 ORDER BY CASE urgency WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id DESC LIMIT 20"
        ).fetchall()
    ]
    sup_cnt = conn.execute("SELECT COUNT(*) AS c FROM suppliers").fetchone()["c"]

    return {
        "today": today,
        "total_orders": len(orders),
        "supplier_count": sup_cnt,
        "status_counts": status_counts,
        "finance": {
            "total_contract": round(total_contract, 2),
            "total_paid_goods": round(total_paid_goods, 2),
            "total_unpaid_goods": round(total_unpaid_goods, 2),
            "total_extra_fees": round(total_extra_fees, 2),
        },
        "overdue_orders": overdue_orders,
        "due_soon_orders": soon_orders,
        "top_unpaid_orders": sorted(unpaid_list, key=lambda x: x["unpaid"], reverse=True)[:10],
        "unlinked_packing_rows": unlinked_packing,
        "open_todos": todos,
        "recent_orders": order_briefs,
    }


def _rule_based_answer(question: str, snap: dict[str, Any]) -> str:
    q = question.lower().strip()
    lines: list[str] = []

    # 直接查某个单号
    for o in snap["recent_orders"]:
        if o["order_no"].lower() in q or (o["internal_no"] and o["internal_no"].lower() in q):
            lines.append(
                f"### 订单 `{o['order_no']}` 摘要\n"
                f"- **内部单号**：{o['internal_no'] or '-'}\n"
                f"- **工厂**：{o['supplier']}\n"
                f"- **当前阶段**：{o['status']}\n"
                f"- **交期 / 出货**：{o['delivery'] or '-'} / {o['ship_date'] or '-'}\n"
                f"- **合同总额 / 未付货款**：¥{o['total']:,.2f} / **¥{o['unpaid']:,.2f}**"
            )
            return "\n".join(lines)

    if any(k in q for k in ("逾期", "交期", "延误", "风险", "加急")):
        lines.append(f"### 交期与风险汇总（截至 {snap['today']}）")
        if snap["overdue_orders"]:
            lines.append("**已逾期订单：**")
            for x in snap["overdue_orders"]:
                lines.append(f"- `{x['order_no']}`（{x['supplier']}）— 原定交期 {x['deadline']}，当前阶段：{x['status']}")
        else:
            lines.append("- 目前暂无已逾期订单。")
        if snap["due_soon_orders"]:
            lines.append("\n**7 天内即将到期：**")
            for x in snap["due_soon_orders"]:
                lines.append(f"- `{x['order_no']}`（{x['supplier']}）— 交期 {x['deadline']}，当前阶段：{x['status']}")
    elif any(k in q for k in ("钱", "付", "尾款", "账", "财务", "金额", "欠")):
        f = snap["finance"]
        lines.append("### 财务往来汇总")
        lines.append(f"- 合同货款总额：**¥{f['total_contract']:,.2f}**")
        lines.append(f"- 已付货款（定金+尾款）：**¥{f['total_paid_goods']:,.2f}**")
        lines.append(f"- 待付货款余额：**¥{f['total_unpaid_goods']:,.2f}**")
        lines.append(f"- 出货后杂费累计：¥{f['total_extra_fees']:,.2f}")
        if snap["top_unpaid_orders"]:
            lines.append("\n**未付余额靠前订单：**")
            for x in snap["top_unpaid_orders"][:5]:
                lines.append(f"- `{x['order_no']}`（{x['supplier']}）：未付 ¥{x['unpaid']:,.2f} / 总额 ¥{x['total']:,.2f}")
    elif any(k in q for k in ("装箱", "未挂单", "柜")):
        lines.append("### 装箱与挂单情况")
        lines.append(f"- 当前未关联到具体订单的装箱明细行：**{snap['unlinked_packing_rows']}** 行（可前往「装箱数据」页一键批量挂单）。")
    elif any(k in q for k in ("待办", "todo", "提醒")):
        lines.append("### 未完成待办清单")
        if snap["open_todos"]:
            for t in snap["open_todos"]:
                ug = {"high": "高紧急", "medium": "中", "low": "低"}.get(t["urgency"], t["urgency"])
                lines.append(f"- [{ug}] {t['title']}（截止：{t['due_date'] or '未定'}）")
        else:
            lines.append("- 当前没有未完成待办。")
    else:
        f = snap["finance"]
        lines.append(f"### 工作台实时总览（{snap['today']}）")
        lines.append(f"- **订单总数**：{snap['total_orders']} 单 ｜ **合作供应商**：{snap['supplier_count']} 家")
        lines.append(f"- **阶段分布**：{', '.join(f'{k}({v})' for k, v in snap['status_counts'].items()) or '暂无订单'}")
        lines.append(f"- **待付货款**：¥{f['total_unpaid_goods']:,.2f} ｜ **逾期/7日临期**：{len(snap['overdue_orders'])} / {len(snap['due_soon_orders'])} 单")
        lines.append(f"- **未挂单装箱行**：{snap['unlinked_packing_rows']} 行 ｜ **未完成待办**：{len(snap['open_todos'])} 项")

    lines.append("\n> 当前为本地规则摘要模式；去「系统设置」填入任意云端大模型 API Key 后即可自由多轮深度提问。")
    return "\n".join(lines)


def ask_secretary(
    conn: sqlite3.Connection,
    question: str,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    snap = build_workspace_snapshot(conn)
    if llm_client.is_llm_configured():
        sys_prompt = (
            "你是「恩顿采购跟单工作台」的统筹 AI 秘书，服务采购跟单与运营。"
            "请严格依据下方提供的实时数据库快照回答用户问题，给出明确结论、关键数字和单号，不要编造数据。使用简洁中文 Markdown。\n\n"
            f"实时工作台数据快照：\n{json.dumps(snap, ensure_ascii=False)}"
        )
        msgs = [*(history or [])[-8:], {"role": "user", "content": question}]
        try:
            ans = llm_client.chat_text(msgs, system_prompt=sys_prompt)
            return {"answer": ans, "used_llm": True}
        except Exception as exc:
            fallback = _rule_based_answer(question, snap)
            return {"answer": f"> 云端模型暂不可用（{exc}），已切回本地统计回答：\n\n{fallback}", "used_llm": False}

    return {"answer": _rule_based_answer(question, snap), "used_llm": False}
