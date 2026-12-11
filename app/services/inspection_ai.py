# -*- coding: utf-8 -*-
"""验货核对服务：聚合合同产品明细 + 彩盒/外箱包材文件 + 验货照片，生成简报供人工终审。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .. import llm_client
from ..config import UPLOADS_DIR
from ..db import add_timeline_event, now_str
from .status_engine import advance_status_by_file

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}


def generate_inspection_report(
    conn: sqlite3.Connection,
    order_id: int,
    inspector: str,
    inspect_date: str,
    photo_file_ids: list[int],
    packaging_file_ids: list[int],
    operator: str,
) -> dict[str, Any]:
    order = conn.execute(
        """SELECT o.*, COALESCE(s.name, '') AS supplier_name
           FROM orders o LEFT JOIN suppliers s ON o.supplier_id = s.id
           WHERE o.id = ?""",
        (order_id,),
    ).fetchone()
    if not order:
        raise ValueError("订单不存在")

    items = [
        dict(r)
        for r in conn.execute("SELECT * FROM contract_items WHERE order_id = ?", (order_id,)).fetchall()
    ]

    # 自动补充该订单下已留底的彩盒/外箱文件（若调用方未显式传）
    if not packaging_file_ids:
        pkg_rows = conn.execute(
            "SELECT id FROM order_files WHERE order_id = ? AND file_type IN ('color_box','outer_carton')",
            (order_id,),
        ).fetchall()
        packaging_file_ids = [int(r["id"]) for r in pkg_rows]

    all_ids = list(dict.fromkeys([*photo_file_ids, *packaging_file_ids]))
    files_map: dict[int, dict[str, Any]] = {}
    if all_ids:
        placeholders = ",".join("?" for _ in all_ids)
        for r in conn.execute(
            f"SELECT * FROM order_files WHERE id IN ({placeholders})", all_ids
        ).fetchall():
            files_map[int(r["id"])] = dict(r)

    image_paths: list[Path] = []
    photo_names: list[str] = []
    pkg_names: list[str] = []
    for fid in photo_file_ids:
        f = files_map.get(fid)
        if f:
            photo_names.append(f["orig_name"])
            p = UPLOADS_DIR / f["rel_path"]
            if p.suffix.lower() in IMAGE_EXTS and p.exists():
                image_paths.append(p)
    for fid in packaging_file_ids:
        f = files_map.get(fid)
        if f:
            pkg_names.append(f["orig_name"])
            p = UPLOADS_DIR / f["rel_path"]
            if p.suffix.lower() in IMAGE_EXTS and p.exists():
                image_paths.append(p)

    # 构造结构化核对清单
    checklist: list[dict[str, Any]] = []
    for it in items:
        checklist.append(
            {
                "item": f"{it['sku_code']} · {it['product_name'] or it['description'][:30]}",
                "expected": f"数量 {int(it['qty_pcs'])} pcs | 条码 {it['barcode'] or '-'} | 包装 {it['packaging_spec'] or '按合同'}",
                "checked": False,
                "status": "待核对",
            }
        )
    if pkg_names:
        checklist.append(
            {
                "item": "彩盒 / 外箱包材核对",
                "expected": f"已关联包材文件：{', '.join(pkg_names)}",
                "checked": False,
                "status": "待核对",
            }
        )
    else:
        checklist.append(
            {
                "item": "厂版包装确认",
                "expected": "本单未上传彩盒/外箱文件，按工厂标准版或合同要求核对",
                "checked": False,
                "status": "待核对",
            }
        )

    report_md = ""
    if llm_client.is_llm_configured() and image_paths:
        items_txt = "\n".join(
            f"- 货号:{it['sku_code']} | 条码:{it['barcode']} | 颜色:{it['color']} | 数量:{it['qty_pcs']}pcs | 描述:{it['description']} | 包装:{it['packaging_spec']}"
            for it in items
        ) or "（合同暂无明细行）"
        prompt = (
            f"你是外贸采购质检专员，请结合订单合同明细、包材要求与上传的验货/包材图片，生成简洁明了的中文《验货核对简报》。\n"
            f"订单号：{order['order_no']}，供应商：{order['supplier_name']}，验货人：{inspector or '未填'}，验货日期：{inspect_date or '今日'}。\n"
            f"合同产品与包装要求：\n{items_txt}\n"
            f"已关联彩盒/外箱文件：{', '.join(pkg_names) if pkg_names else '无（厂版直发）'}\n"
            f"请输出结构化 Markdown：\n"
            f"1. **总体核对结论**（正常 / 存在疑问待确认）\n"
            f"2. **产品与外观/颜色/印刷核对要点**\n"
            f"3. **彩盒/外箱/条码/唛头核对要点**\n"
            f"4. **需要跟单员重点人工复核的事项**"
        )
        try:
            report_md = llm_client.chat_vision(prompt, image_paths)
        except Exception as exc:
            report_md = f"> [!WARNING]\n> 云端识图调用失败（{exc}），已切换为结构化核对简报：\n\n"

    if not report_md or report_md.endswith("：\n\n"):
        lines = [
            f"### 验货核对简报 · {order['order_no']}",
            f"- **供应商**：{order['supplier_name'] or '-'}",
            f"- **验货日期 / 人员**：{inspect_date or '-'} / {inspector or '-'}",
            f"- **验货照片**：{len(photo_names)} 张（{', '.join(photo_names[:6]) or '未上传'}）",
            f"- **彩盒/外箱依据**：{', '.join(pkg_names) if pkg_names else '未上传（厂版直发 / 按合同包装）'}",
            "",
            "#### 合同核对基准明细",
        ]
        if items:
            for idx, it in enumerate(items, 1):
                lines.append(
                    f"{idx}. **{it['sku_code']}**（{it['product_name'] or '-'}）｜ 颜色：{it['color'] or '-'} ｜ 条码：{it['barcode'] or '-'} ｜ 数量：{int(it['qty_pcs'])} pcs ｜ 包装：{it['packaging_spec'] or '-'}"
                )
        else:
            lines.append("1. 当前订单尚未录入合同产品明细，请对照原合同 PDF/Excel 复核。")
        if not llm_client.is_llm_configured():
            lines.append("")
            lines.append("> 💡 提示：前往「系统设置」配置云端视觉大模型 API Key 后，可自动识图核对验货照片与彩盒/外箱文字细节。")
        report_md += "\n".join(lines)

    ts = now_str()
    cur = conn.execute(
        """INSERT INTO inspections
           (order_id, inspector, inspect_date, photo_file_ids_json, packaging_file_ids_json,
            ai_report_md, checklist_json, review_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
        (
            order_id,
            inspector,
            inspect_date,
            json.dumps(photo_file_ids),
            json.dumps(packaging_file_ids),
            report_md,
            json.dumps(checklist, ensure_ascii=False),
            ts,
            ts,
        ),
    )
    insp_id = int(cur.lastrowid)
    advance_status_by_file(conn, order_id, "inspection_photo", operator, f"验货单#{insp_id}")
    add_timeline_event(
        conn,
        order_id,
        "inspection_created",
        f"生成验货简报 #{insp_id}（待审核）",
        f"照片 {len(photo_names)} 张，包材文件 {len(pkg_names)} 份",
        operator,
    )
    row = conn.execute("SELECT * FROM inspections WHERE id = ?", (insp_id,)).fetchone()
    return dict(row)
