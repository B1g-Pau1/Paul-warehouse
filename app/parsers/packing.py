# -*- coding: utf-8 -*-
"""多格式出货装箱单智能解析器（覆盖柜次明细、实际装箱单、巧阳模板、装车计划、出货计划及 AI 兜底）。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import llm_client
from .grid_reader import clean_cell, load_workbook_sheets, norm_header, parse_float

DIM_TEXT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*[×xX*＊]\s*(\d+(?:\.\d+)?)\s*[×xX*＊]\s*(\d+(?:\.\d+)?)"
)
CONTAINER_RE = re.compile(r"\b([A-Z]{4}\d{7})\b")
ORDER_NO_RE = re.compile(r"\b((?:DP|ETE|ET|LF|OM|JX)[A-Z0-9\-]{4,18})\b", re.I)

PACKING_FIELD_LABELS = {
    "raw_order_no": "订单号",
    "sku_code": "货号/型号",
    "product_name": "品名",
    "category": "品类",
    "brand": "品牌",
    "material": "材质",
    "outer_pack": "装箱数/箱率",
    "pcs": "总数量(PCS)",
    "ctns": "箱数(CTNS)",
    "l_cm": "外箱长(cm)",
    "w_cm": "外箱宽(cm)",
    "h_cm": "外箱高(cm)",
    "dims_text": "箱规文本",
    "nw_unit": "单箱净重",
    "gw_unit": "单箱毛重",
    "cbm_unit": "单箱体积",
    "nw_total": "总净重",
    "gw_total": "总毛重",
    "cbm_total": "总体积",
    "loading_address": "装车地址",
}


def _build_merged_lookup(merged: list[tuple[int, int, int, int]]) -> dict[tuple[int, int], tuple[int, int]]:
    """返回 (r, c) -> (origin_r, origin_c) 的映射，仅保留前 20 行与跨列合并（用于父表头）。"""
    mp: dict[tuple[int, int], tuple[int, int]] = {}
    for r1, c1, r2, c2 in merged:
        if r1 <= 25:
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    mp[(r, c)] = (r1, c1)
    return mp


def _cell_with_merge(grid: list[list[str]], merged_mp: dict[tuple[int, int], tuple[int, int]], r: int, c: int) -> str:
    if r < 0 or r >= len(grid) or c < 0 or c >= len(grid[r]):
        return ""
    val = clean_cell(grid[r][c])
    if val:
        return val
    orig = merged_mp.get((r, c))
    if orig and orig != (r, c):
        or_r, or_c = orig
        if 0 <= or_r < len(grid) and 0 <= or_c < len(grid[or_r]):
            return clean_cell(grid[or_r][or_c])
    return ""


def _is_header_candidate(row: list[str]) -> bool:
    """判断一行是否像表头行。"""
    joined = "|".join(norm_header(x) for x in row if x)
    if not joined:
        return False
    hits = 0
    keywords = (
        "code", "型号", "货号", "产品", "品名", "商品名",
        "ctns", "箱数", "pcs", "数量", "总数量", "outer", "箱率", "装箱",
        "体积", "measm", "volume", "cbm", "方数", "毛重", "净重", "g.w", "n.w",
        "外箱", "箱规", "订单号", "orderno", "长", "宽", "高",
    )
    for kw in keywords:
        if kw in joined:
            hits += 1
    return hits >= 2


def _find_header_blocks(grid: list[list[str]]) -> list[tuple[int, int]]:
    """
    找出 sheet 内所有表头区段 [(header_start_row, header_end_row)]。
    支持同一 sheet 多段堆叠（如 29号出运清单 的 底层/上层），也支持 1~3 行复合表头。
    """
    blocks: list[tuple[int, int]] = []
    ri = 0
    n = len(grid)
    while ri < n:
        if _is_header_candidate(grid[ri]):
            start = ri
            end = ri
            # 最多向下合并 2 行连续副表头（要求下一行不能已是真实数据行）
            for offset in (1, 2):
                nxt = ri + offset
                if nxt >= n:
                    break
                nxt_row = grid[nxt]
                if not any(nxt_row):
                    break
                # 如果包含“长/宽/高/型号/箱率/订单号/l/w/h”等典型副表头，且不是货号+大数字的数据行
                norms = [norm_header(x) for x in nxt_row if x]
                sub_kw = sum(
                    1
                    for x in norms
                    if x in (
                        "型号", "品名", "箱率", "长", "宽", "高", "净重", "毛重", "体积",
                        "订单号", "l长", "w宽", "h高", "l", "w", "h", "内盒尺寸",
                        "code", "outer", "n.w", "g.w", "measmt", "pcs", "ctns",
                        "图片", "picture",
                    )
                    or ("数量" in x and len(x) <= 8)
                )
                has_sku_like = any(
                    re.match(r"^[A-Z]{2,5}[-_]?[A-Z0-9]{2,}", clean_cell(c))
                    for c in nxt_row[:4]
                )
                if sub_kw >= 2 and not has_sku_like:
                    end = nxt
                else:
                    break
            # 仅保留真正含列数据的表头（排除顶部标题/单列说明）
            blocks.append((start, end))
            ri = end + 1
        else:
            ri += 1
    return blocks


def _classify_column(parent_norm: str, cur_norm: str, all_norms: list[str]) -> str | None:
    """结合父表头与当前格文本，精确识别列语义。"""
    # 排除内包装/产品自身尺寸列，避免抢占外箱尺寸
    if any(k in parent_norm for k in ("产品包装", "产品尺寸", "内盒", "内箱")):
        return None
    if cur_norm in ("内盒尺寸", "产品尺寸", "产品条码", "条形码", "图片", "picture", "#", "序号"):
        return None
    if "条码" in cur_norm or "barcode" in cur_norm:
        return None

    # 精确当前格优先
    if cur_norm in ("code", "型号", "货号", "产品型号", "产品编号", "productno", "sku"):
        return "sku_code"
    if cur_norm == "产品" and not any(x in ("品名", "型号", "货号", "code") for x in all_norms):
        return "sku_code"
    if cur_norm in ("品名", "商品名", "商品名称", "产品名称"):
        return "product_name"
    if cur_norm in ("品类", "类别"):
        return "category"
    if cur_norm in ("品牌", "brand"):
        return "brand"
    if cur_norm in ("材质", "material"):
        return "material"
    if cur_norm in ("orderno.", "orderno", "订单号", "order#") or ("order" in cur_norm and "no" in cur_norm):
        return "raw_order_no"
    if cur_norm in ("装车地址", "装柜地址", "工厂地址", "发货地址"):
        return "loading_address"

    if cur_norm in ("outer", "箱率", "装箱数", "装箱量", "装箱数/箱", "箱装数", "pcs/ctn", "pcs/箱", "pcs/ctn个/箱"):
        return "outer_pack"
    if cur_norm in ("ctns", "箱数", "ctns箱数"):
        return "ctns"
    if cur_norm in ("pcs", "总数量", "数量", "quantity(pcs)数量", "quantity"):
        return "pcs"

    # 长宽高：区分外箱/包装尺寸 vs 产品包装尺寸
    if cur_norm in ("l", "长", "l长"):
        return "l_cm"
    if cur_norm in ("w", "宽", "w宽"):
        return "w_cm"
    if cur_norm in ("h", "高", "h高"):
        return "h_cm"
    if "箱规" in cur_norm:
        return "dims_text"
    if "外箱尺寸" in cur_norm or "外箱" in cur_norm and "尺寸" in cur_norm:
        # 如果是文本列如 48.5*32*29 还是跨3列，外层会再探测
        return "dims_group"
    if "packingsize" in cur_norm or "包装尺寸" in cur_norm:
        return "dims_group"

    # 重量与体积（结合父表头 Order / Total 判断是单箱还是总计）
    is_total_parent = any(k in parent_norm for k in ("order", "total", "汇总", "总"))
    if cur_norm.startswith("总净重") or ("total" in cur_norm and "n.w" in cur_norm):
        return "nw_total"
    if cur_norm.startswith("总毛重") or ("total" in cur_norm and "g.w" in cur_norm):
        return "gw_total"
    if cur_norm.startswith("总体积") or ("total" in cur_norm and "volume" in cur_norm) or cur_norm == "方数":
        return "cbm_total"
    if cur_norm in ("单箱(kg)", "单箱kg", "单箱毛重", "单箱毛重(kg)"):
        return "gw_unit"
    if cur_norm in ("单箱净重", "单箱净重(kg)"):
        return "nw_unit"
    if cur_norm in ("每箱体积", "单箱体积", "单箱体积(立方米)", "cartonvolume体积", "cartonvolume"):
        return "cbm_unit"

    if cur_norm in ("n.w", "净重", "净重(kg)", "净重kg"):
        return "nw_total" if is_total_parent else "nw_unit"
    if cur_norm in ("g.w", "毛重", "毛重(kg)", "毛重kg"):
        return "gw_total" if is_total_parent else "gw_unit"
    if "measm" in cur_norm or cur_norm in ("体积", "cbm", "volume"):
        return "cbm_total" if is_total_parent else "cbm_unit"

    return None


def _detect_block_columns(
    grid: list[list[str]], merged_mp: dict[tuple[int, int], tuple[int, int]], start_r: int, end_r: int
) -> tuple[dict[str, int], list[tuple[str, int]], int]:
    """
    分析一个表头区块，返回 (col_map, extras, max_col_limit)。
    自动截断右侧空白分隔列后的无关汇总小表（如 投光灯 25号出货计划.xlsx）。
    """
    max_cols = max((len(grid[r]) for r in range(start_r, end_r + 1)), default=0)
    # 寻找主表最大连续列边界：先收集所有主表头的底行/合行标签
    col_texts: list[list[str]] = []
    for c in range(max_cols):
        stack = []
        for r in range(start_r, end_r + 1):
            t = _cell_with_merge(grid, merged_mp, r, c)
            stack.append(t)
        col_texts.append(stack)

    # 截断判断：如果在已有 >=4 个有效表头列之后，遇到连续 >=2 列全空，或者右侧出现“总数/已贴标/未贴标”独立小表
    main_limit = max_cols
    valid_seen = 0
    empty_run = 0
    for c, stack in enumerate(col_texts):
        has_any = any(clean_cell(x) for x in stack)
        if has_any:
            joined = "".join(norm_header(x) for x in stack)
            if valid_seen >= 5 and empty_run >= 1 and any(k in joined for k in ("总数", "已贴标", "未贴标", "高帅新单")):
                main_limit = c
                break
            valid_seen += 1
            empty_run = 0
        else:
            if valid_seen >= 5:
                empty_run += 1
                if empty_run >= 3:
                    # 再看看后面是不是附属汇总表
                    rest_txt = "".join(norm_header(x) for st in col_texts[c + 1 : c + 5] for x in st)
                    if "已贴标" in rest_txt or "未贴标" in rest_txt or not rest_txt:
                        main_limit = c - empty_run + 1
                        break

    all_norms = [norm_header(x) for c in range(main_limit) for x in col_texts[c] if x]
    col_map: dict[str, int] = {}
    extras: list[tuple[str, int]] = []

    for c in range(main_limit):
        stack = col_texts[c]
        non_empty = [x for x in stack if x]
        if not non_empty:
            continue
        cur_raw = non_empty[-1]
        cur_norm = norm_header(cur_raw)
        parent_norm = "".join(norm_header(x) for x in stack[:-1])

        field = _classify_column(parent_norm, cur_norm, all_norms)
        if field == "dims_group":
            if c in (col_map.get("w_cm"), col_map.get("h_cm")):
                continue
            # 若没有单独子表头 L/W/H，则判断下一行是文本(48*32*29)还是3列数字
            data_r = end_r + 1
            sample_val = clean_cell(grid[data_r][c]) if data_r < len(grid) and c < len(grid[data_r]) else ""
            if DIM_TEXT_RE.search(sample_val):
                col_map.setdefault("dims_text", c)
            else:
                # 若后面紧跟着空表头列（合并3列），直接占位 l/w/h
                nxt_empty = (
                    c + 2 < main_limit
                    and not clean_cell(grid[end_r][c + 1])
                    and not clean_cell(grid[end_r][c + 2])
                )
                if nxt_empty:
                    col_map.setdefault("l_cm", c)
                    col_map.setdefault("w_cm", c + 1)
                    col_map.setdefault("h_cm", c + 2)
                else:
                    col_map.setdefault("dims_text", c)
            continue

        if field:
            # 同一块里，如果已有 nw_unit 且再次出现未标明总计的 N.W，第二列归为 nw_total
            if field == "nw_unit" and "nw_unit" in col_map and "nw_total" not in col_map:
                col_map["nw_total"] = c
            elif field == "gw_unit" and "gw_unit" in col_map and "gw_total" not in col_map:
                col_map["gw_total"] = c
            elif field == "cbm_unit" and "cbm_unit" in col_map and "cbm_total" not in col_map:
                col_map["cbm_total"] = c
            else:
                col_map.setdefault(field, c)
        else:
            if any(k in cur_norm for k in ("报关", "清关", "单价", "金额", "备注", "功率", "班别")):
                extras.append((cur_raw.replace("\n", " "), c))

    return col_map, extras, main_limit


def _extract_sheet_meta(grid: list[list[str]], first_hdr_row: int, sheet_name: str) -> dict[str, str]:
    meta = {"container_no": "", "loading_date": "", "loading_address": "", "default_order_no": ""}
    for r in range(min(first_hdr_row, 8)):
        for c, cell in enumerate(grid[r]):
            txt = clean_cell(cell)
            if not txt:
                continue
            m_con = CONTAINER_RE.search(txt)
            if m_con and not meta["container_no"]:
                meta["container_no"] = m_con.group(1)
            if "装柜时间" in txt or "装车时间" in txt:
                val = txt.split("：", 1)[-1].split(":", 1)[-1].strip()
                if not val and c + 1 < len(grid[r]):
                    val = clean_cell(grid[r][c + 1])
                if val:
                    meta["loading_date"] = val
            elif "装柜地址" in txt or "装车地址" in txt:
                val = txt.split("：", 1)[-1].split(":", 1)[-1].strip()
                if not val and c + 1 < len(grid[r]):
                    val = clean_cell(grid[r][c + 1])
                if val:
                    meta["loading_address"] = val
            elif not meta["default_order_no"]:
                # 例如 柜1.xlsx 的 40HQ (2) 第一行有 LF25ASD002
                m_ord = ORDER_NO_RE.fullmatch(txt)
                if m_ord:
                    meta["default_order_no"] = m_ord.group(1)
    return meta


def _is_summary_or_empty_row(row_vals: list[str], sku: str, name: str, ctns: float, pcs: float) -> bool:
    joined = "".join(clean_cell(x) for x in row_vals)
    if not joined:
        return True
    first_non_empty = next((clean_cell(x) for x in row_vals if clean_cell(x)), "")
    for bad in ("合计", "小计", "总计", "TOTAL", "Total", "SUBTOTAL", "备注："):
        if first_non_empty.startswith(bad) or f"{bad}" in " ".join(row_vals[:3]):
            return True
    # 过滤空模板 0 行与底部 SUM 全 0 行（例如 箱单202611.xlsx 最后一行 0,0,0,96.7,...）
    if sku in ("", "0", "0.0") and name in ("", "0", "0.0"):
        return True
    if sku in ("0", "0.0") and name in ("0", "0.0"):
        return True
    if not sku and not name and ctns == 0 and pcs == 0:
        return True
    # 如果没有货号也没有品名，只有纯数字（例如 R4 仅标了 54 投光灯），过滤
    if not sku and name in ("投光灯", "") and ctns == 0 and pcs == 0:
        return True
    return False


def _extract_rows_from_block(
    grid: list[list[str]],
    data_start: int,
    data_end: int,
    col_map: dict[str, int],
    extras: list[tuple[str, int]],
    sheet_name: str,
    default_order_no: str,
    default_address: str,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    inherited_addr = default_address

    def _get(row: list[str], key: str) -> str:
        ci = col_map.get(key)
        if ci is None or ci < 0 or ci >= len(row):
            return ""
        return clean_cell(row[ci])

    for r in range(data_start, data_end):
        row = grid[r]
        if not any(row):
            continue
        # 若遇到新的区块标题行（如 【上层】其余货），跳过
        first_txt = next((clean_cell(x) for x in row if clean_cell(x)), "")
        if first_txt.startswith("【") and "|" in first_txt:
            continue

        sku = _get(row, "sku_code")
        name = _get(row, "product_name")
        ctns = parse_float(_get(row, "ctns"))
        pcs = parse_float(_get(row, "pcs"))
        outer = parse_float(_get(row, "outer_pack"))

        if _is_summary_or_empty_row(row, sku, name, ctns, pcs):
            continue
        # 模板空行过滤（例如 装箱单模版.xlsx 只有品名/型号全空、全0公式）
        if not sku and not name:
            continue
        if ctns == 0 and pcs == 0 and outer == 0 and not _get(row, "raw_order_no"):
            continue

        l_cm = parse_float(_get(row, "l_cm"))
        w_cm = parse_float(_get(row, "w_cm"))
        h_cm = parse_float(_get(row, "h_cm"))
        dims_txt = _get(row, "dims_text")
        if (l_cm == 0 or w_cm == 0 or h_cm == 0) and dims_txt:
            m_dim = DIM_TEXT_RE.search(dims_txt)
            if m_dim:
                l_cm = float(m_dim.group(1))
                w_cm = float(m_dim.group(2))
                h_cm = float(m_dim.group(3))

        nw_u = parse_float(_get(row, "nw_unit"))
        gw_u = parse_float(_get(row, "gw_unit"))
        cbm_u = parse_float(_get(row, "cbm_unit"))
        nw_t = parse_float(_get(row, "nw_total"))
        gw_t = parse_float(_get(row, "gw_total"))
        cbm_t = parse_float(_get(row, "cbm_total"))

        # 自动补齐推算
        if pcs == 0 and outer > 0 and ctns > 0:
            pcs = round(outer * ctns, 4)
        if outer == 0 and pcs > 0 and ctns > 0:
            outer = round(pcs / ctns, 4)
        if cbm_u == 0 and l_cm > 0 and w_cm > 0 and h_cm > 0:
            cbm_u = round((l_cm * w_cm * h_cm) / 1_000_000.0, 6)
        if cbm_t == 0 and cbm_u > 0 and ctns > 0:
            cbm_t = round(cbm_u * ctns, 6)
        if cbm_u == 0 and cbm_t > 0 and ctns > 0:
            cbm_u = round(cbm_t / ctns, 6)
        if nw_t == 0 and nw_u > 0 and ctns > 0:
            nw_t = round(nw_u * ctns, 4)
        if gw_t == 0 and gw_u > 0 and ctns > 0:
            gw_t = round(gw_u * ctns, 4)

        raw_ord = _get(row, "raw_order_no") or default_order_no
        addr = _get(row, "loading_address")
        if addr:
            inherited_addr = addr
        else:
            addr = inherited_addr

        extra_parts: list[str] = []
        for label, ci in extras:
            if 0 <= ci < len(row):
                v = clean_cell(row[ci])
                if v:
                    extra_parts.append(f"{label}:{v}")

        items.append(
            {
                "sheet_name": sheet_name,
                "raw_order_no": raw_ord.strip(),
                "sku_code": sku.strip(),
                "product_name": name.strip(),
                "category": _get(row, "category"),
                "brand": _get(row, "brand"),
                "material": _get(row, "material"),
                "outer_pack": outer,
                "pcs": pcs,
                "ctns": ctns,
                "l_cm": l_cm,
                "w_cm": w_cm,
                "h_cm": h_cm,
                "nw_unit": nw_u,
                "gw_unit": gw_u,
                "cbm_unit": cbm_u,
                "nw_total": nw_t,
                "gw_total": gw_t,
                "cbm_total": cbm_t,
                "loading_address": addr,
                "extra_note": " | ".join(extra_parts),
            }
        )
    return items


def _llm_infer_col_map(preview_rows: list[list[str]]) -> dict[str, int]:
    """当确定性引擎置信度不足且已配置云端 LLM 时，调用 LLM 推断列下标映射。"""
    if not llm_client.is_llm_configured():
        return {}
    numbered = [
        {"row": i, "cols": [{ "col": c, "val": v} for c, v in enumerate(r) if v]}
        for i, r in enumerate(preview_rows[:12])
    ]
    prompt = (
        "请分析以下装箱单前几行单元格（col 为从 0 开始的列号），推断各业务字段对应的列号。\n"
        "可选字段：raw_order_no, sku_code, product_name, outer_pack, pcs, ctns, "
        "l_cm, w_cm, h_cm, dims_text, nw_unit, gw_unit, cbm_unit, nw_total, gw_total, cbm_total, loading_address。\n"
        "仅返回 JSON 对象：{\"header_rows\": 整数(表头结束行号,0-based), \"col_map\": {\"字段名\": 列号整数}}。\n"
        f"数据：{json.dumps(numbered, ensure_ascii=False)}"
    )
    try:
        res = llm_client.chat_json(prompt, system_prompt="你是外贸装箱单结构分析助手，只输出严格 JSON。")
        if isinstance(res, dict) and isinstance(res.get("col_map"), dict):
            return {
                str(k): int(v)
                for k, v in res["col_map"].items()
                if k in PACKING_FIELD_LABELS and isinstance(v, (int, float))
            }
    except Exception:
        return {}
    return {}


def parse_packing(
    path: str | Path,
    col_override: dict[str, int] | None = None,
    header_end_override: int | None = None,
    template_name: str = "",
) -> dict[str, Any]:
    """
    解析任意格式的出货装箱单（.xls/.xlsx）。
    支持手动 col_override 重算，返回完整结构、预览网格、置信度与统计汇总。
    """
    p = Path(path)
    sheets = load_workbook_sheets(p)
    all_items: list[dict[str, Any]] = []
    warnings: list[str] = []
    first_preview_grid: list[list[str]] = []
    primary_col_map: dict[str, int] = {}
    primary_headers: list[str] = []
    primary_header_end = 0
    meta_all = {"container_no": "", "loading_date": "", "loading_address": ""}
    used_llm = False

    m_file_con = CONTAINER_RE.search(p.name)
    if m_file_con:
        meta_all["container_no"] = m_file_con.group(1)

    for sh in sheets:
        grid: list[list[str]] = sh["grid"]
        if not grid:
            continue
        merged_mp = _build_merged_lookup(sh["merged"])

        if col_override and header_end_override is not None:
            blocks = [(0, header_end_override)]
        else:
            blocks = _find_header_blocks(grid)

        if not blocks:
            continue

        sh_meta = _extract_sheet_meta(grid, blocks[0][0], sh["name"])
        for k in ("container_no", "loading_date", "loading_address"):
            if sh_meta.get(k) and not meta_all[k]:
                meta_all[k] = sh_meta[k]

        if not first_preview_grid:
            first_preview_grid = [r[:20] for r in grid[:15]]

        for bi, (h_start, h_end) in enumerate(blocks):
            if col_override:
                col_map = dict(col_override)
                extras: list[tuple[str, int]] = []
            else:
                col_map, extras, _ = _detect_block_columns(grid, merged_mp, h_start, h_end)
                # 如果既没有型号也没有品名，尝试 LLM 兜底
                if "sku_code" not in col_map and "product_name" not in col_map:
                    llm_map = _llm_infer_col_map(grid[h_start : min(len(grid), h_start + 12)])
                    if llm_map:
                        col_map.update(llm_map)
                        used_llm = True

            if not primary_col_map and col_map:
                primary_col_map = dict(col_map)
                primary_header_end = h_end
                max_c = max((len(grid[r]) for r in range(h_start, h_end + 1)), default=0)
                primary_headers = [
                    " / ".join(
                        dict.fromkeys(
                            _cell_with_merge(grid, merged_mp, r, c)
                            for r in range(h_start, h_end + 1)
                            if _cell_with_merge(grid, merged_mp, r, c)
                        )
                    )
                    or f"列{c + 1}"
                    for c in range(min(max_c, 22))
                ]

            if "sku_code" not in col_map and "product_name" not in col_map:
                warnings.append(f"工作表「{sh['name']}」未能自动定位型号/品名列，可在下方调整列映射")
                continue

            data_start = h_end + 1
            data_end = blocks[bi + 1][0] if bi + 1 < len(blocks) else len(grid)
            items = _extract_rows_from_block(
                grid,
                data_start,
                data_end,
                col_map,
                extras,
                sh["name"],
                sh_meta.get("default_order_no", ""),
                sh_meta.get("loading_address", ""),
            )
            all_items.extend(items)

    total_ctns = round(sum(x["ctns"] for x in all_items), 2)
    total_pcs = round(sum(x["pcs"] for x in all_items), 2)
    total_gw = round(sum(x["gw_total"] for x in all_items), 2)
    total_cbm = round(sum(x["cbm_total"] for x in all_items), 4)

    confidence = 0.0
    if primary_col_map:
        score = 0.0
        if "sku_code" in primary_col_map or "product_name" in primary_col_map:
            score += 0.4
        if "ctns" in primary_col_map or "pcs" in primary_col_map:
            score += 0.3
        if any(k in primary_col_map for k in ("cbm_unit", "cbm_total", "l_cm", "dims_text")):
            score += 0.2
        if "raw_order_no" in primary_col_map:
            score += 0.1
        confidence = round(min(1.0, score), 2)

    return {
        "file_name": p.name,
        "template_name": template_name or ("AI智能识别" if used_llm else "通用多格式引擎"),
        "container_no": meta_all["container_no"],
        "loading_date": meta_all["loading_date"],
        "loading_address": meta_all["loading_address"],
        "headers": primary_headers,
        "header_end_row": primary_header_end,
        "col_map": primary_col_map,
        "field_labels": PACKING_FIELD_LABELS,
        "preview_grid": first_preview_grid,
        "items": all_items,
        "summary": {
            "total_rows": len(all_items),
            "total_ctns": total_ctns,
            "total_pcs": total_pcs,
            "total_gw": total_gw,
            "total_cbm": total_cbm,
            "unlinked_rows": sum(1 for x in all_items if not x["raw_order_no"]),
        },
        "confidence": confidence,
        "used_llm": used_llm,
        "warnings": warnings,
    }
