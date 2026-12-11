# -*- coding: utf-8 -*-
"""统一读取 .xlsx / .xls / .pdf 网格与文本工具（严格只读，零改动原文件）。"""
from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import openpyxl
import xlrd
from pypdf import PdfReader

NUM_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def clean_cell(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).replace("\r\n", "\n").replace("\r", "\n").strip()
    if s.startswith("=DISPIMG") or s.startswith("=IMAGE") or s.startswith("=_xlfn."):
        return ""
    if s.lower() in ("nan", "none"):
        return ""
    return s


def parse_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
            return default
        return float(val)
    s = clean_cell(val).replace(",", "")
    if not s:
        return default
    m = NUM_RE.search(s)
    if not m:
        return default
    try:
        return float(m.group().replace(",", ""))
    except Exception:
        return default


def xls_serial_to_date(serial: float) -> str:
    try:
        if 30000 < float(serial) < 70000:
            return (datetime(1899, 12, 30) + timedelta(days=float(serial))).strftime("%Y-%m-%d")
    except Exception:
        pass
    return ""


def norm_header(s: str) -> str:
    return (
        clean_cell(s)
        .lower()
        .replace(" ", "")
        .replace("\u3000", "")
        .replace("\n", "")
        .replace("（", "(")
        .replace("）", ")")
        .replace("'", "")
        .replace("’", "")
    )


def load_workbook_sheets(path: str | Path) -> list[dict[str, Any]]:
    """
    读取工作簿所有工作表，返回列表：
    [{"name": str, "grid": list[list[str]], "merged": list[tuple[int,int,int,int]]}]
    其中 merged 为 0-based (r1, c1, r2, c2) 闭区间。
    """
    p = Path(path)
    ext = p.suffix.lower()
    sheets: list[dict[str, Any]] = []

    if ext == ".xls":
        try:
            wb = xlrd.open_workbook(str(p), formatting_info=True)
        except Exception:
            wb = xlrd.open_workbook(str(p), formatting_info=False)
        try:
            for sh in wb.sheets():
                grid: list[list[str]] = []
                for r in range(sh.nrows):
                    row: list[str] = []
                    for c in range(sh.ncols):
                        v = sh.cell_value(r, c)
                        t = sh.cell_type(r, c)
                        if t == xlrd.XL_CELL_DATE and isinstance(v, (int, float)):
                            dt = xls_serial_to_date(float(v))
                            row.append(dt if dt else clean_cell(v))
                        elif isinstance(v, float) and v.is_integer():
                            row.append(str(int(v)))
                        else:
                            row.append(clean_cell(v))
                    grid.append(row)
                merged: list[tuple[int, int, int, int]] = []
                for rlo, rhi, clo, chi in getattr(sh, "merged_cells", []):
                    merged.append((rlo, clo, rhi - 1, chi - 1))
                sheets.append({"name": sh.name, "grid": grid, "merged": merged})
        finally:
            try:
                wb.release_resources()
            except Exception:
                pass
        return sheets

    if ext in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(str(p), data_only=True, read_only=False)
        try:
            for sh in wb.worksheets:
                max_r = min(sh.max_row or 0, 1500)
                max_c = min(sh.max_column or 0, 40)
                grid = []
                for row_cells in sh.iter_rows(min_row=1, max_row=max_r, min_col=1, max_col=max_c):
                    row_vals: list[str] = []
                    for cell in row_cells:
                        v = cell.value
                        if isinstance(v, datetime):
                            row_vals.append(v.strftime("%Y-%m-%d"))
                        elif isinstance(v, float) and v.is_integer():
                            row_vals.append(str(int(v)))
                        else:
                            row_vals.append(clean_cell(v))
                    grid.append(row_vals)
                merged = [
                    (rng.min_row - 1, rng.min_col - 1, rng.max_row - 1, rng.max_col - 1)
                    for rng in sh.merged_cells.ranges
                    if rng.max_row <= max_r and rng.max_col <= max_c
                ]
                sheets.append({"name": sh.title, "grid": grid, "merged": merged})
        finally:
            wb.close()
        return sheets

    raise ValueError(f"不支持的表格文件格式：{ext}（请上传 .xls 或 .xlsx）")


def extract_pdf_text(path: str | Path, max_pages: int = 10) -> str:
    reader = PdfReader(str(path))
    chunks: list[str] = []
    for page in reader.pages[:max_pages]:
        txt = (page.extract_text() or "").strip()
        if txt:
            chunks.append(txt)
    return "\n".join(chunks)
