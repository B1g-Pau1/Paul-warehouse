# -*- coding: utf-8 -*-
"""采购合同 / PI 解析器：支持传统采购合同（.xls/.xlsx）、扁平 PI 表及 PDF，带云端 LLM 兜底。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .. import llm_client
from .grid_reader import (
    clean_cell,
    extract_pdf_text,
    load_workbook_sheets,
    norm_header,
    parse_float,
    xls_serial_to_date,
)

ORDER_CODE_RE = re.compile(r"\b((?:ETE|ET|DP|LF)[A-Z0-9\-]{3,18})\b", re.I)
BARCODE_RE = re.compile(r"^\d{8,14}$")
CN_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
ISO_DATE_RE = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})")
QTY_UNIT_HEADERS = {
    "盒", "个", "件", "支", "台", "瓶", "把", "组", "只", "条", "对", "包", "袋", "副", "套"
}


def _find_cell(grid: list[list[str]], keyword: str, max_rows: int = 80) -> tuple[int, int, str]:
    for ri, row in enumerate(grid[:max_rows]):
        for ci, cell in enumerate(row):
            if cell and keyword in cell:
                return ri, ci, cell
    return -1, -1, ""


def _find_cell_by(grid: list[list[str]], pred, max_rows: int = 80) -> tuple[int, int, str]:
    for ri, row in enumerate(grid[:max_rows]):
        for ci, cell in enumerate(row):
            if cell and pred(cell):
                return ri, ci, cell
    return -1, -1, ""


def _parse_date_text(s: str) -> str:
    s = clean_cell(s)
    if not s:
        return ""
    m = CN_DATE_RE.search(s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m2 = ISO_DATE_RE.search(s)
    if m2:
        return f"{m2.group(1)}-{int(m2.group(2)):02d}-{int(m2.group(3)):02d}"
    if re.fullmatch(r"\d{5}(?:\.0+)?", s):
        return xls_serial_to_date(float(s))
    return ""


def _parse_grid_contract(grid: list[list[str]], file_name: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "order_no": "",
        "internal_no": "",
        "buyer_company": "",
        "supplier_name": "",
        "supplier_contact": "",
        "supplier_phone": "",
        "sign_date": "",
        "delivery_deadline": "",
        "total_amount": 0.0,
        "currency": "CNY",
        "deposit_ratio": 0.0,
        "payment_terms": "",
        "has_deposit": True,
        "items": [],
        "warnings": [],
        "used_llm": False,
    }

    # 1. 需方公司
    for row in grid[:4]:
        for cell in row:
            if ("有限公司" in cell or "公司" in cell) and not cell.upper().startswith("TO"):
                out["buyer_company"] = cell
                break
        if out["buyer_company"]:
            break

    # 2. 供方（TO 行）
    _, _, to_cell = _find_cell(grid, "TO：")
    if not to_cell:
        _, _, to_cell = _find_cell(grid, "TO:")
    if to_cell:
        out["supplier_name"] = to_cell.split("：", 1)[-1].split(":", 1)[-1].strip()

    # 联系人与电话/邮箱
    _, _, ct_cell = _find_cell(grid, "联系人")
    if ct_cell:
        tail_ct = ct_cell.split("：", 1)[-1].split(":", 1)[-1].strip()
        m_phone = re.search(r"([^\d\s@]+)\s+([\d\-]{6,}|\S+@\S+)", tail_ct)
        if m_phone:
            out["supplier_contact"] = m_phone.group(1).strip()
            out["supplier_phone"] = m_phone.group(2).strip()
        else:
            out["supplier_contact"] = tail_ct

    # 3. 合同号 / 单号
    for key in ("合同号", "订单号", "Order No", "Contract No"):
        ri, ci, cell = _find_cell(grid, key, max_rows=15)
        if ri >= 0:
            if "：" in cell or ":" in cell:
                tail = cell.split("：", 1)[-1].split(":", 1)[-1].strip()
                if tail:
                    out["order_no"] = tail
                    break
            for nc in range(ci + 1, min(len(grid[ri]), ci + 5)):
                v = clean_cell(grid[ri][nc])
                if v and "编号" not in v:
                    out["order_no"] = v
                    break
            if out["order_no"]:
                break

    if not out["order_no"]:
        m_fn = ORDER_CODE_RE.search(file_name)
        if m_fn:
            out["order_no"] = m_fn.group(1).upper()

    # 4. 签定日期 DATE
    for key in ("DATE：", "DATE:", "日期：", "日期"):
        ri, ci, cell = _find_cell(grid, key, max_rows=20)
        if ri >= 0:
            for nc in range(ci, min(len(grid[ri]), ci + 5)):
                dt = _parse_date_text(grid[ri][nc])
                if dt:
                    out["sign_date"] = dt
                    break
        if out["sign_date"]:
            break

    # 5. 产品明细表头定位（兼容标准合同 & 扁平 PI & 多种计量单位/含税价格表头）
    hdr_ri = -1
    for ri, row in enumerate(grid[:40]):
        joined = "".join(norm_header(x) for x in row)
        if any(k in joined for k in ("产品编号", "货号", "型号")) and any(
            k in joined for k in ("数量", "pcs", "单价", "价格", "金额", "总价", "盒", "箱数")
        ):
            hdr_ri = ri
            break

    if hdr_ri >= 0:
        hdr = grid[hdr_ri]
        col_idx: dict[str, int] = {}
        for ci, raw_h in enumerate(hdr):
            h = norm_header(raw_h)
            if not h:
                continue
            if h in ("产品编号", "货号", "型号", "code") and "sku_code" not in col_idx:
                col_idx["sku_code"] = ci
            elif "条形码" in h or "条码" in h:
                col_idx["barcode"] = ci
            elif h in ("品名", "商品名称", "产品名称", "商品名") and "product_name" not in col_idx:
                col_idx["product_name"] = ci
            elif h in ("颜色", "color"):
                col_idx["color"] = ci
            elif any(k in h for k in ("产品性能描述", "性能描述", "参数", "规格描述", "描述")):
                col_idx.setdefault("description", ci)
            elif h in ("装箱数量", "装箱数", "箱率"):
                col_idx.setdefault("outer_pack", ci)
            elif h in ("箱数", "ctns"):
                col_idx.setdefault("ctns", ci)
            elif "外箱尺寸" in h or "包装" in h:
                col_idx.setdefault("outer_spec", ci)
            elif "pcs" in h and "sets" not in h:
                col_idx["qty_pcs"] = ci
            elif "sets" in h:
                col_idx["qty_sets"] = ci
            elif h in ("数量", "qty", "quantity") and "qty_pcs" not in col_idx:
                col_idx["qty_pcs"] = ci
            elif h in QTY_UNIT_HEADERS and "qty_pcs" not in col_idx:
                col_idx["qty_pcs"] = ci
            elif (
                ("单价" in h or "采购价" in h or "价格" in h or "含税" in h)
                and not any(bad in h for bad in ("总价", "总金额", "金额", "套"))
                and "unit_price" not in col_idx
            ):
                col_idx["unit_price"] = ci
            elif "总价" in h or h == "金额" or "人民币总价" in h:
                col_idx["line_amount"] = ci

        # 若未显式匹配到数量列，结合上一行父分组"订单"区间兜底定位数量列
        if "qty_pcs" not in col_idx and hdr_ri > 0:
            parent_row = grid[hdr_ri - 1]
            ord_ci = next((ci for ci, c in enumerate(parent_row) if "订单" in norm_header(c)), -1)
            if ord_ci >= 0:
                for ci in range(ord_ci, min(len(hdr), ord_ci + 4)):
                    h = norm_header(hdr[ci])
                    if h and ci not in (col_idx.get("outer_pack"), col_idx.get("ctns"), col_idx.get("qty_sets")):
                        col_idx["qty_pcs"] = ci
                        break

        # 若有子表头行（如 pcs/set），跳过纯单位副行
        start_data = hdr_ri + 1
        if start_data < len(grid):
            sub_joined = "".join(norm_header(x) for x in grid[start_data])
            if "pcs/set" in sub_joined and not any(
                re.search(r"[A-Za-z0-9]{4,}", x) for x in grid[start_data][:4]
            ):
                start_data += 1

        for ri in range(start_data, len(grid)):
            row = grid[ri]
            joined = "".join(row)
            if not joined:
                continue
            if any(k in joined for k in ("合计", "合同总金额", "总金额", "交货时间", "付款方式", "备注")):
                # 兼容只有最右侧合计数字的尾行（如 DP26OMN024 最后一行只有 179850）
                if "合计" in joined or "总金额" in joined:
                    nums = [parse_float(x) for x in row if clean_cell(x)]
                    if nums and out["total_amount"] == 0:
                        out["total_amount"] = max(nums)
                break

            sku = row[col_idx["sku_code"]] if "sku_code" in col_idx and col_idx["sku_code"] < len(row) else ""
            raw_pname = row[col_idx["product_name"]] if "product_name" in col_idx and col_idx["product_name"] < len(row) else ""
            desc = row[col_idx["description"]] if "description" in col_idx and col_idx["description"] < len(row) else ""
            # 尾部汇总行或定金/尾款行（无货号且无品名/描述）
            if not sku and not desc and not raw_pname:
                nums = [parse_float(x) for x in row if clean_cell(x) and parse_float(x) > 0]
                if len(nums) == 1 and out["total_amount"] == 0 and "订金" not in joined and "定金" not in joined and "尾款" not in joined:
                    out["total_amount"] = nums[0]
                continue

            barcode = row[col_idx["barcode"]] if "barcode" in col_idx and col_idx["barcode"] < len(row) else ""
            if not barcode:
                barcode = next((c for c in row if BARCODE_RE.fullmatch(c)), "")

            qty_pcs = parse_float(row[col_idx["qty_pcs"]]) if "qty_pcs" in col_idx and col_idx["qty_pcs"] < len(row) else 0.0
            qty_sets = parse_float(row[col_idx["qty_sets"]]) if "qty_sets" in col_idx and col_idx["qty_sets"] < len(row) else 0.0
            unit_price = parse_float(row[col_idx["unit_price"]]) if "unit_price" in col_idx and col_idx["unit_price"] < len(row) else 0.0
            line_amt = parse_float(row[col_idx["line_amount"]]) if "line_amount" in col_idx and col_idx["line_amount"] < len(row) else 0.0

            # 数量 / 单价 / 金额数学交叉校验兜底
            if line_amt == 0 and qty_pcs > 0 and unit_price > 0:
                line_amt = round(qty_pcs * unit_price, 2)
            elif qty_pcs == 0 and line_amt > 0 and unit_price > 0:
                qty_pcs = round(line_amt / unit_price, 4)
            elif unit_price == 0 and line_amt > 0 and qty_pcs > 0:
                unit_price = round(line_amt / qty_pcs, 4)

            # 提取品名：独立品名列优先，其次从描述提取"品名：/产品名称：/商品名称："
            pname = raw_pname.strip()
            if not pname and desc:
                m_pm = re.search(r"(?:品名|产品名称|商品名称)[：:]\s*([^\n]+)", desc)
                if m_pm:
                    pname = m_pm.group(1).split("产品尺寸")[0].strip()
                else:
                    pname = desc.splitlines()[0].strip()[:40]

            pack_parts = []
            if "outer_pack" in col_idx and col_idx["outer_pack"] < len(row) and row[col_idx["outer_pack"]]:
                pack_parts.append(f"箱率:{row[col_idx['outer_pack']]}")
            if "ctns" in col_idx and col_idx["ctns"] < len(row) and row[col_idx["ctns"]]:
                pack_parts.append(f"箱数:{row[col_idx['ctns']]}")
            if "outer_spec" in col_idx and col_idx["outer_spec"] < len(row) and row[col_idx["outer_spec"]]:
                pack_parts.append(row[col_idx["outer_spec"]])
            for cell in row:
                if any(w in cell for w in ("外箱尺寸", "内盒", "印唛")) and cell not in pack_parts:
                    pack_parts.append(cell)

            out["items"].append(
                {
                    "sku_code": sku,
                    "barcode": barcode,
                    "product_name": pname,
                    "color": row[col_idx["color"]] if "color" in col_idx and col_idx["color"] < len(row) else "",
                    "description": desc[:260],
                    "packaging_spec": " | ".join(pack_parts)[:220],
                    "qty_pcs": qty_pcs,
                    "qty_sets": qty_sets,
                    "unit_price": unit_price,
                    "line_amount": line_amt,
                }
            )

    # 6. 合同总金额
    tri, _, _ = _find_cell(grid, "合同总金额")
    if tri >= 0:
        nums = [parse_float(x) for x in grid[tri] if clean_cell(x) and parse_float(x) > 0]
        if nums:
            out["total_amount"] = max(nums)
    if out["total_amount"] == 0 and out["items"]:
        out["total_amount"] = round(sum(x["line_amount"] for x in out["items"]), 2)

    # 7. 付款条款与定金比例（优先完整条款句，跳过小计区仅两字的"订金/定金"标签）
    _, _, pay = _find_cell_by(grid, lambda c: ("付款方式" in c or "结算" in c) and len(c.strip()) >= 8)
    if not pay:
        _, _, pay = _find_cell_by(grid, lambda c: ("订金" in c or "定金" in c) and len(c.strip()) >= 8)
    if not pay:
        _, _, pay = _find_cell(grid, "付款方式")
    if pay:
        out["payment_terms"] = pay[:240]
        m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", pay)
        if m_pct:
            out["deposit_ratio"] = round(float(m_pct.group(1)) / 100.0, 4)
            out["has_deposit"] = out["deposit_ratio"] > 0
        elif "无订金" in pay or "无定金" in pay or "月结" in pay:
            out["has_deposit"] = False

    # 8. 交货时间
    _, _, dl = _find_cell(grid, "交货时间")
    if not dl:
        _, _, dl = _find_cell(grid, "交期")
    if dl:
        dt = _parse_date_text(dl)
        if dt:
            out["delivery_deadline"] = dt

    return out


def _llm_extract_contract(raw_text: str, file_name: str) -> dict[str, Any]:
    if not llm_client.is_llm_configured():
        return {}
    prompt = (
        f"请从以下采购合同/PI 文本（文件名：{file_name}）中提取结构化字段，严格返回 JSON：\n"
        '{"order_no":"","internal_no":"","buyer_company":"","supplier_name":"","supplier_contact":"",'
        '"supplier_phone":"","sign_date":"YYYY-MM-DD","delivery_deadline":"YYYY-MM-DD",'
        '"total_amount":0,"currency":"CNY","deposit_ratio":0,"payment_terms":"","has_deposit":true,'
        '"items":[{"sku_code":"","barcode":"","product_name":"","color":"","description":"","packaging_spec":"","qty_pcs":0,"qty_sets":0,"unit_price":0,"line_amount":0}]}\n\n'
        f"原文：\n{raw_text[:8000]}"
    )
    try:
        res = llm_client.chat_json(prompt, system_prompt="你是外贸采购合同解析专家，只输出严格 JSON。")
        return res if isinstance(res, dict) else {}
    except Exception:
        return {}


def parse_contract(path: str | Path, orig_name: str = "") -> dict[str, Any]:
    """解析采购合同或 PI（支持 .xls / .xlsx / .pdf，带云端 LLM 兜底）。"""
    p = Path(path)
    ext = p.suffix.lower()
    display_name = Path(orig_name).name if orig_name else re.sub(r"^[0-9a-f]{10,16}_", "", p.name)

    if ext == ".pdf":
        text = extract_pdf_text(p)
        llm_res = _llm_extract_contract(text, display_name)
        m_fn = ORDER_CODE_RE.search(display_name) or ORDER_CODE_RE.search(text)
        out = {
            "file_name": display_name,
            "order_no": (llm_res.get("order_no") or (m_fn.group(1).upper() if m_fn else Path(display_name).stem)),
            "internal_no": llm_res.get("internal_no", ""),
            "buyer_company": llm_res.get("buyer_company", ""),
            "supplier_name": llm_res.get("supplier_name", ""),
            "supplier_contact": llm_res.get("supplier_contact", ""),
            "supplier_phone": llm_res.get("supplier_phone", ""),
            "sign_date": llm_res.get("sign_date", ""),
            "delivery_deadline": llm_res.get("delivery_deadline", ""),
            "total_amount": parse_float(llm_res.get("total_amount", 0)),
            "currency": llm_res.get("currency", "CNY") or "CNY",
            "deposit_ratio": parse_float(llm_res.get("deposit_ratio", 0)),
            "payment_terms": llm_res.get("payment_terms", ""),
            "has_deposit": bool(llm_res.get("has_deposit", True)),
            "items": llm_res.get("items") or [],
            "used_llm": bool(llm_res),
            "warnings": [] if llm_res else ["PDF 合同建议配置云端大模型 API Key 自动提取明细，或手动补录字段"],
        }
        return out

    sheets = load_workbook_sheets(p)
    if not sheets:
        raise ValueError("工作簿中没有可读工作表")

    out = _parse_grid_contract(sheets[0]["grid"], display_name)
    out["file_name"] = display_name

    # 若关键字段缺失且配置了云端 LLM，则补充提取
    if (not out["items"] or not out["supplier_name"] or out["total_amount"] == 0) and llm_client.is_llm_configured():
        snippet = "\n".join(" | ".join(c for c in r if c) for r in sheets[0]["grid"][:60] if any(r))
        llm_res = _llm_extract_contract(snippet, display_name)
        if llm_res:
            out["used_llm"] = True
            for k in (
                "order_no", "internal_no", "buyer_company", "supplier_name",
                "supplier_contact", "supplier_phone", "sign_date", "delivery_deadline",
                "payment_terms", "currency",
            ):
                if not out.get(k) and llm_res.get(k):
                    out[k] = llm_res[k]
            if out["total_amount"] == 0 and llm_res.get("total_amount"):
                out["total_amount"] = parse_float(llm_res["total_amount"])
            if not out["items"] and isinstance(llm_res.get("items"), list):
                out["items"] = llm_res["items"]

    if not out["order_no"]:
        out["order_no"] = p.stem.split()[0][:24]
        out["warnings"].append("未在表格中检测到明确合同号，已暂用文件名，请在确认入库前核对")
    if not out["supplier_name"]:
        out["warnings"].append("未检测到供方工厂名称（如系内部 PI 清单，请在确认时补充工厂）")

    return out
