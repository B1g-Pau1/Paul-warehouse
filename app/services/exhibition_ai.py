# -*- coding: utf-8 -*-
"""展会名片/摊位图识别与目录册智能匹配服务。"""
from __future__ import annotations

import difflib
import sqlite3
from pathlib import Path
from typing import Any

from .. import llm_client
from ..config import UPLOADS_DIR
from ..parsers.grid_reader import extract_pdf_text, load_workbook_sheets


def extract_catalog_summary(path: Path) -> str:
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            txt = extract_pdf_text(path, max_pages=3)
            return txt[:700].replace("\n", " ")
        if ext in (".xls", ".xlsx", ".xlsm"):
            sheets = load_workbook_sheets(path)
            lines: list[str] = []
            for sh in sheets[:2]:
                for r in sh["grid"][:12]:
                    row_txt = " ".join(c for c in r if c)
                    if row_txt:
                        lines.append(row_txt)
            return " | ".join(lines)[:700]
    except Exception as exc:
        return f"(读取摘要异常: {exc})"
    return path.stem


def _heuristic_match(card_name: str, catalogs: list[dict[str, Any]]) -> tuple[int | None, float, str]:
    """未配置云端 LLM 时的文件名/关键词兜底配对。"""
    if not catalogs:
        return None, 0.0, "暂无目录册可匹配"
    stem = Path(card_name).stem.lower()
    best_id: int | None = None
    best_score = 0.0
    for cat in catalogs:
        cat_txt = (Path(cat["orig_name"]).stem + " " + (cat.get("extracted_summary") or "")).lower()
        ratio = difflib.SequenceMatcher(None, stem, Path(cat["orig_name"]).stem.lower()).ratio()
        # 额外奖励共同中文词/前缀
        tokens = [t for t in stem.replace("-", "_").split("_") if len(t) >= 2]
        bonus = 0.25 if any(t in cat_txt for t in tokens) else 0.0
        score = min(0.95, ratio + bonus)
        if score > best_score:
            best_score = score
            best_id = int(cat["id"])
    if best_score < 0.28:
        return None, round(best_score, 2), "待AI识别名片或手动关联目录册"
    return best_id, round(best_score, 2), "按文件名/摘要关键词预匹配"


def analyze_exhibition_batch(conn: sqlite3.Connection, batch_id: int) -> dict[str, Any]:
    """对展会批次中的所有名片/摊位照片执行识别与目录册匹配。"""
    catalogs = [
        dict(r)
        for r in conn.execute("SELECT * FROM exhibition_catalogs WHERE batch_id = ?", (batch_id,)).fetchall()
    ]
    cards = [
        dict(r)
        for r in conn.execute("SELECT * FROM exhibition_cards WHERE batch_id = ?", (batch_id,)).fetchall()
    ]

    use_llm = llm_client.is_llm_configured()
    cat_brief = [
        {
            "catalog_id": int(c["id"]),
            "file_name": c["orig_name"],
            "summary": (c.get("extracted_summary") or "")[:300],
        }
        for c in catalogs
    ]

    matched_count = 0
    for card in cards:
        img_path = UPLOADS_DIR / card["rel_path"]
        if use_llm and img_path.exists():
            prompt = (
                "请识别这张展会名片/摊位照片上的供应商信息，并从以下目录册列表中选出最可能对应的那一份。\n"
                f"目录册列表：{cat_brief}\n"
                "请严格返回 JSON 对象：\n"
                '{"factory_name":"工厂全称(无则空)","contact_name":"联系人","contact_phone":"电话/微信",'
                '"email":"邮箱","products":"主营产品关键词","booth_no":"摊位号",'
                '"matched_catalog_id":数字或null,"match_confidence":0到1小数,"match_reason":"简短匹配依据"}'
            )
            try:
                res = llm_client.chat_json(
                    prompt,
                    system_prompt="你是外贸展会名片识别与目录册配对助手，只输出严格 JSON。",
                    image_paths=[img_path],
                )
                if isinstance(res, dict):
                    cat_id = res.get("matched_catalog_id")
                    valid_ids = {int(c["id"]) for c in catalogs}
                    if cat_id is not None and int(cat_id) not in valid_ids:
                        cat_id = None
                    conf = float(res.get("match_confidence") or (0.85 if cat_id else 0.0))
                    conn.execute(
                        """UPDATE exhibition_cards
                           SET factory_name=?, contact_name=?, contact_phone=?, email=?,
                               products=?, booth_no=?, matched_catalog_id=?,
                               match_confidence=?, match_reason=?
                           WHERE id=?""",
                        (
                            str(res.get("factory_name") or card["factory_name"]),
                            str(res.get("contact_name") or ""),
                            str(res.get("contact_phone") or ""),
                            str(res.get("email") or ""),
                            str(res.get("products") or ""),
                            str(res.get("booth_no") or ""),
                            int(cat_id) if cat_id is not None else None,
                            round(conf, 2),
                            str(res.get("match_reason") or "AI视觉识别匹配"),
                            card["id"],
                        ),
                    )
                    if cat_id is not None:
                        matched_count += 1
                    continue
            except Exception as exc:
                # 失败时降级到启发式匹配，不中断批次
                cid, conf, reason = _heuristic_match(card["orig_name"], catalogs)
                conn.execute(
                    "UPDATE exhibition_cards SET matched_catalog_id=?, match_confidence=?, match_reason=? WHERE id=?",
                    (cid, conf, f"AI调用失败({str(exc)[:40]})；{reason}", card["id"]),
                )
                continue

        # 启发式兜底匹配
        cid, conf, reason = _heuristic_match(card["orig_name"], catalogs)
        conn.execute(
            "UPDATE exhibition_cards SET matched_catalog_id=?, match_confidence=?, match_reason=? WHERE id=?",
            (cid, conf, reason, card["id"]),
        )
        if cid is not None:
            matched_count += 1

    return {"total_cards": len(cards), "matched_count": matched_count, "used_llm": use_llm}
