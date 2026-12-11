# -*- coding: utf-8 -*-
"""恩顿采购跟单工作台 FastAPI 主应用与全部 REST API。"""
from __future__ import annotations

import json
import mimetypes
import shutil
import subprocess
import traceback
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import llm_client
from .auth import create_token, require_admin, require_editor, require_user
from .config import APP_HOME, DATA_DIR, STATIC_DIR, UPLOADS_DIR, ensure_dirs
from .db import (
    add_timeline_event,
    db_session,
    get_public_settings,
    get_setting,
    hash_password,
    init_db,
    now_str,
    set_setting,
    verify_password,
)
from .parsers import parse_contract, parse_packing
from .parsers.grid_reader import file_sha256
from .services.exhibition_ai import analyze_exhibition_batch, extract_catalog_summary
from .services.inspection_ai import generate_inspection_report
from .services.secretary_ai import ask_secretary
from .services.status_engine import (
    FILE_TYPES,
    ORDER_STATES,
    STATE_LABEL,
    advance_status_by_file,
    calc_order_finance,
    match_order_id,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_dirs()
    init_db()
    yield


app = FastAPI(title="恩顿采购跟单工作台 API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def _global_exception_handler(request: Request, exc: Exception):
    try:
        ensure_dirs()
        log_path = DATA_DIR / "server_error.log"
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n[{now_str()}] {request.method} {request.url.path}\n")
            f.write(traceback.format_exc())
    except Exception:
        pass
    return JSONResponse(
        status_code=500,
        content={"detail": f"服务器内部错误（{type(exc).__name__}）：{exc}"},
    )


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _safe_filename(name: str) -> str:
    clean = Path(name or "file").name.replace("..", "_")
    return "".join(ch for ch in clean if ch not in '\\/:*?"<>|') or "file"


def _save_upload_file(upload: UploadFile, subdir: str) -> tuple[Path, str, int, str]:
    ensure_dirs()
    orig = _safe_filename(upload.filename or "upload.bin")
    rel = f"{subdir}/{uuid.uuid4().hex[:12]}_{orig}"
    dest = (UPLOADS_DIR / rel).resolve()
    if UPLOADS_DIR.resolve() not in dest.parents:
        raise HTTPException(status_code=400, detail="非法文件路径")
    with open(dest, "wb") as f:
        shutil.copyfileobj(upload.file, f)
    size = dest.stat().st_size
    sha = file_sha256(dest)
    return dest, rel.replace("\\", "/"), size, sha


def _upsert_supplier(
    conn,
    name: str,
    contact_name: str = "",
    contact_phone: str = "",
    address: str = "",
    source: str = "order",
) -> int | None:
    name = (name or "").strip()
    if not name:
        return None
    row = conn.execute("SELECT id, contact_name, contact_phone, address FROM suppliers WHERE name = ?", (name,)).fetchone()
    ts = now_str()
    if row:
        conn.execute(
            """UPDATE suppliers
               SET contact_name = COALESCE(NULLIF(?, ''), contact_name),
                   contact_phone = COALESCE(NULLIF(?, ''), contact_phone),
                   address = COALESCE(NULLIF(?, ''), address),
                   updated_at = ?
               WHERE id = ?""",
            (contact_name, contact_phone, address, ts, row["id"]),
        )
        return int(row["id"])
    cur = conn.execute(
        """INSERT INTO suppliers (name, contact_name, contact_phone, address, source, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (name, contact_name, contact_phone, address, source, ts, ts),
    )
    return int(cur.lastrowid)


# ---------------- 健康检查与静态资源 ----------------

@app.get("/api/health")
def health():
    with db_session() as conn:
        title = get_setting(conn, "app_title", "恩顿采购跟单工作台")
    return {"ok": True, "app_title": title, "time": now_str()}


def _find_git_exe() -> str:
    cand = shutil.which("git")
    if cand:
        return cand
    for p in (
        r"C:\Program Files\Git\cmd\git.exe",
        r"C:\Program Files (x86)\Git\cmd\git.exe",
    ):
        if Path(p).exists():
            return p
    return ""


@app.get("/api/version")
def get_version():
    info = {
        "version": "2.1.0",
        "commit": "",
        "commit_time": "",
        "commit_message": "",
        "branch": "",
        "remote_configured": False,
        "git_available": False,
    }
    git_exe = _find_git_exe()
    if not git_exe or not (APP_HOME / ".git").exists():
        return info
    info["git_available"] = True
    kw = {"cwd": str(APP_HOME), "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "timeout": 3}
    try:
        r_hash = subprocess.run([git_exe, "rev-parse", "--short", "HEAD"], **kw)
        if r_hash.returncode == 0:
            info["commit"] = r_hash.stdout.strip()
        r_br = subprocess.run([git_exe, "rev-parse", "--abbrev-ref", "HEAD"], **kw)
        if r_br.returncode == 0:
            info["branch"] = r_br.stdout.strip()
        r_log = subprocess.run([git_exe, "log", "-1", "--format=%ci||%s"], **kw)
        if r_log.returncode == 0 and "||" in r_log.stdout:
            ct, cm = r_log.stdout.strip().split("||", 1)
            info["commit_time"] = ct.strip()
            info["commit_message"] = cm.strip()
        r_rem = subprocess.run([git_exe, "remote", "get-url", "origin"], **kw)
        info["remote_configured"] = r_rem.returncode == 0 and bool(r_rem.stdout.strip())
    except Exception:
        pass
    return info


@app.get("/api/meta")
def public_meta():
    with db_session() as conn:
        title = get_setting(conn, "app_title", "恩顿采购跟单工作台")
    return {
        "app_title": title,
        "states": ORDER_STATES,
        "file_types": FILE_TYPES,
        "llm_presets": llm_client.PROVIDER_PRESETS,
    }


# ---------------- 登录与用户权限 ----------------

class LoginReq(BaseModel):
    username: str
    password: str


class CreateUserReq(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    display_name: str = ""
    password: str = Field(min_length=4, max_length=64)
    role: str = Field(default="viewer", pattern="^(admin|editor|viewer)$")


class UpdateUserReq(BaseModel):
    display_name: str | None = None
    role: str | None = Field(default=None, pattern="^(admin|editor|viewer)$")
    is_active: int | None = None
    password: str | None = None


@app.post("/api/auth/login")
def login(req: LoginReq):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?", (req.username.strip(),)
        ).fetchone()
        if not row or not verify_password(req.password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        if not row["is_active"]:
            raise HTTPException(status_code=403, detail="该账号已被停用")
        user_dict = {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"] or row["username"],
            "role": row["role"],
        }
        title = get_setting(conn, "app_title", "恩顿采购跟单工作台")
    return {"token": create_token(user_dict), "user": user_dict, "app_title": title}


@app.get("/api/auth/me")
def me(user: dict = Depends(require_user)):
    with db_session() as conn:
        pub = get_public_settings(conn)
    return {"user": user, "settings": pub}


@app.get("/api/users")
def list_users(_user: dict = Depends(require_admin)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, username, display_name, role, is_active, created_at FROM users ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/users")
def create_user(req: CreateUserReq, _user: dict = Depends(require_admin)):
    with db_session() as conn:
        exists = conn.execute("SELECT id FROM users WHERE username = ?", (req.username.strip(),)).fetchone()
        if exists:
            raise HTTPException(status_code=400, detail="用户名已存在")
        cur = conn.execute(
            """INSERT INTO users (username, display_name, password_hash, role, is_active, created_at)
               VALUES (?, ?, ?, ?, 1, ?)""",
            (req.username.strip(), req.display_name or req.username.strip(), hash_password(req.password), req.role, now_str()),
        )
        return {"id": cur.lastrowid}


@app.patch("/api/users/{uid}")
def update_user(uid: int, req: UpdateUserReq, admin: dict = Depends(require_admin)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="用户不存在")
        if uid == admin["id"] and req.role and req.role != "admin":
            raise HTTPException(status_code=400, detail="不能降低自己的管理员权限")
        if req.display_name is not None:
            conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (req.display_name, uid))
        if req.role is not None:
            conn.execute("UPDATE users SET role = ? WHERE id = ?", (req.role, uid))
        if req.is_active is not None:
            conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if req.is_active else 0, uid))
        if req.password:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(req.password), uid))
    return {"ok": True}


# ---------------- 系统设置与大模型配置 ----------------

class SettingsUpdateReq(BaseModel):
    app_title: str | None = None
    llm_provider: str | None = None
    llm_protocol: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_text_model: str | None = None
    llm_vision_model: str | None = None


class TestLLMReq(BaseModel):
    provider: str | None = None
    protocol: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    text_model: str | None = None


@app.get("/api/settings")
def get_settings(_user: dict = Depends(require_user)):
    with db_session() as conn:
        return {"settings": get_public_settings(conn), "presets": llm_client.PROVIDER_PRESETS}


@app.put("/api/settings")
def update_settings(req: SettingsUpdateReq, _user: dict = Depends(require_admin)):
    with db_session() as conn:
        for k, v in req.model_dump(exclude_none=True).items():
            # 如果 API Key 为空字符串且原本已有值，跳过以免误清空；若传 "__CLEAR__" 则清空
            if k == "llm_api_key":
                if v == "__CLEAR__":
                    set_setting(conn, k, "")
                elif v.strip():
                    set_setting(conn, k, v.strip())
                continue
            set_setting(conn, k, str(v).strip())
        return {"settings": get_public_settings(conn)}


@app.post("/api/settings/test-llm")
def test_llm(req: TestLLMReq, _user: dict = Depends(require_admin)):
    override = req.model_dump(exclude_none=True)
    return llm_client.test_connection(override)


# ---------------- 首页总览与待办提醒 ----------------

class TodoCreateReq(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    urgency: str = Field(default="medium", pattern="^(high|medium|low)$")
    due_date: str = ""
    order_id: int | None = None
    notes: str = ""


class TodoUpdateReq(BaseModel):
    title: str | None = None
    urgency: str | None = Field(default=None, pattern="^(high|medium|low)$")
    due_date: str | None = None
    is_done: int | None = None
    notes: str | None = None


@app.get("/api/dashboard")
def get_dashboard(_user: dict = Depends(require_user)):
    today = datetime.now().strftime("%Y-%m-%d")
    soon = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")

    with db_session() as conn:
        orders = conn.execute(
            """SELECT o.*, COALESCE(s.name, '') AS supplier_name
               FROM orders o LEFT JOIN suppliers s ON o.supplier_id = s.id
               ORDER BY o.updated_at DESC"""
        ).fetchall()

        state_counts = {s["key"]: 0 for s in ORDER_STATES}
        overdue: list[dict] = []
        due_soon: list[dict] = []
        total_amount = 0.0
        paid_goods = 0.0
        unpaid_goods = 0.0
        extra_fees = 0.0

        for o in orders:
            st = o["status"]
            state_counts[st] = state_counts.get(st, 0) + 1
            fin = calc_order_finance(conn, o)
            total_amount += fin["total_amount"]
            paid_goods += fin["paid_goods"]
            unpaid_goods += fin["unpaid_goods"]
            extra_fees += fin["extra_fees"]

            dl = o["current_delivery_date"] or o["contract_delivery_date"]
            if dl and st in ("ordering", "deposit", "producing", "ready", "inspecting"):
                item = {
                    "id": o["id"],
                    "order_no": o["order_no"],
                    "supplier_name": o["supplier_name"],
                    "status": st,
                    "status_label": STATE_LABEL.get(st, st),
                    "delivery_date": dl,
                    "unpaid_goods": fin["unpaid_goods"],
                }
                if dl < today:
                    overdue.append(item)
                elif dl <= soon:
                    due_soon.append(item)

        todos = [
            dict(r)
            for r in conn.execute(
                """SELECT t.*, COALESCE(o.order_no, '') AS order_no
                   FROM todos t LEFT JOIN orders o ON t.order_id = o.id
                   ORDER BY t.is_done ASC,
                            CASE t.urgency WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                            t.id DESC"""
            ).fetchall()
        ]
        unlinked_packing = conn.execute(
            "SELECT COUNT(*) AS c FROM packing_items WHERE order_id IS NULL"
        ).fetchone()["c"]
        sup_cnt = conn.execute("SELECT COUNT(*) AS c FROM suppliers").fetchone()["c"]
        pending_insp = conn.execute(
            "SELECT COUNT(*) AS c FROM inspections WHERE review_status = 'pending'"
        ).fetchone()["c"]

    return {
        "kpis": {
            "total_orders": len(orders),
            "active_orders": sum(v for k, v in state_counts.items() if k != "received"),
            "received_orders": state_counts.get("received", 0),
            "overdue_count": len(overdue),
            "due_soon_count": len(due_soon),
            "total_amount": round(total_amount, 2),
            "paid_goods": round(paid_goods, 2),
            "unpaid_goods": round(unpaid_goods, 2),
            "extra_fees": round(extra_fees, 2),
            "unlinked_packing": unlinked_packing,
            "supplier_count": sup_cnt,
            "pending_inspections": pending_insp,
        },
        "state_counts": state_counts,
        "overdue_orders": sorted(overdue, key=lambda x: x["delivery_date"]),
        "due_soon_orders": sorted(due_soon, key=lambda x: x["delivery_date"]),
        "todos": todos,
    }


@app.post("/api/todos")
def create_todo(req: TodoCreateReq, user: dict = Depends(require_editor)):
    ts = now_str()
    with db_session() as conn:
        cur = conn.execute(
            """INSERT INTO todos (title, urgency, due_date, order_id, is_done, notes, created_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?)""",
            (req.title.strip(), req.urgency, req.due_date, req.order_id, req.notes, user["username"], ts, ts),
        )
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


@app.patch("/api/todos/{tid}")
def update_todo(tid: int, req: TodoUpdateReq, _user: dict = Depends(require_editor)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (tid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="待办不存在")
        data = req.model_dump(exclude_none=True)
        for k, v in data.items():
            conn.execute(f"UPDATE todos SET {k} = ?, updated_at = ? WHERE id = ?", (v, now_str(), tid))
        updated = conn.execute("SELECT * FROM todos WHERE id = ?", (tid,)).fetchone()
        return dict(updated)


@app.delete("/api/todos/{tid}")
def delete_todo(tid: int, _user: dict = Depends(require_editor)):
    with db_session() as conn:
        conn.execute("DELETE FROM todos WHERE id = ?", (tid,))
    return {"ok": True}


# ---------------- 统一导入中心（合同单/批量导入 + 多格式装箱单预览/映射/入库） ----------------

@app.post("/api/import/contract/preview")
def preview_contract_import(file: UploadFile = File(...), _user: dict = Depends(require_editor)):
    dest, rel, size, sha = _save_upload_file(file, "staging")
    try:
        parsed = parse_contract(dest, orig_name=file.filename or "")
    except Exception as exc:
        _safe_unlink(dest)
        raise HTTPException(status_code=400, detail=f"合同解析失败：{exc}") from exc

    with db_session() as conn:
        exists = conn.execute(
            "SELECT id, order_no FROM orders WHERE UPPER(order_no) = UPPER(?)",
            (parsed["order_no"],),
        ).fetchone()
    return {
        "staging_rel": rel,
        "orig_name": _safe_filename(file.filename or "contract.xls"),
        "file_size": size,
        "sha256": sha,
        "existing_order": dict(exists) if exists else None,
        "parsed": parsed,
    }


@app.post("/api/import/contract/batch-preview")
def batch_preview_contracts(files: list[UploadFile] = File(...), _user: dict = Depends(require_editor)):
    results: list[dict[str, Any]] = []
    with db_session() as conn:
        for f in files:
            dest, rel, size, sha = _save_upload_file(f, "staging")
            try:
                parsed = parse_contract(dest, orig_name=f.filename or "")
                exists = conn.execute(
                    "SELECT id, order_no FROM orders WHERE UPPER(order_no) = UPPER(?)",
                    (parsed["order_no"],),
                ).fetchone()
                results.append(
                    {
                        "ok": True,
                        "staging_rel": rel,
                        "orig_name": _safe_filename(f.filename or "contract"),
                        "file_size": size,
                        "sha256": sha,
                        "existing_order": dict(exists) if exists else None,
                        "parsed": parsed,
                    }
                )
            except Exception as exc:
                _safe_unlink(dest)
                results.append({"ok": False, "orig_name": f.filename, "error": str(exc)})
    return {"items": results}


class ContractConfirmReq(BaseModel):
    staging_rel: str
    orig_name: str
    file_size: int = 0
    sha256: str = ""
    order_no: str
    internal_no: str = ""
    supplier_name: str = ""
    supplier_contact: str = ""
    supplier_phone: str = ""
    buyer_company: str = ""
    customer_name: str = ""
    currency: str = "CNY"
    total_amount: float = 0.0
    deposit_ratio: float = 0.0
    payment_terms: str = ""
    has_deposit: bool = True
    sign_date: str = ""
    delivery_deadline: str = ""
    initial_status: str = "ordering"
    overwrite_existing: bool = False
    items: list[dict[str, Any]] = []


def _persist_single_contract(conn, req: ContractConfirmReq, operator: str) -> dict[str, Any]:
    src = (UPLOADS_DIR / req.staging_rel).resolve()
    if UPLOADS_DIR.resolve() not in src.parents or not src.exists():
        raise HTTPException(status_code=400, detail=f"暂存文件已失效，请重新上传：{req.orig_name}")

    order_no = req.order_no.strip()
    if not order_no:
        raise HTTPException(status_code=400, detail="合同单号不能为空")

    sup_id = _upsert_supplier(
        conn, req.supplier_name, req.supplier_contact, req.supplier_phone, source="order"
    )
    ts = now_str()
    existing = conn.execute("SELECT id FROM orders WHERE UPPER(order_no) = UPPER(?)", (order_no,)).fetchone()

    if existing:
        if not req.overwrite_existing:
            raise HTTPException(status_code=409, detail=f"订单 {order_no} 已存在，请勾选覆盖更新或修改单号")
        order_id = int(existing["id"])
        conn.execute(
            """UPDATE orders
               SET internal_no=?, supplier_id=COALESCE(?, supplier_id), buyer_company=?, customer_name=?,
                   currency=?, total_amount=?, deposit_ratio=?, payment_terms=?, has_deposit=?,
                   sign_date=?, contract_delivery_date=?, current_delivery_date=COALESCE(NULLIF(current_delivery_date,''), ?),
                   updated_at=?
               WHERE id=?""",
            (
                req.internal_no.strip(),
                sup_id,
                req.buyer_company,
                req.customer_name,
                req.currency or "CNY",
                float(req.total_amount or 0),
                float(req.deposit_ratio or 0),
                req.payment_terms,
                1 if req.has_deposit else 0,
                req.sign_date,
                req.delivery_deadline,
                req.delivery_deadline,
                ts,
                order_id,
            ),
        )
        conn.execute("DELETE FROM contract_items WHERE order_id = ?", (order_id,))
    else:
        st = req.initial_status if req.initial_status in STATE_LABEL else "ordering"
        cur = conn.execute(
            """INSERT INTO orders
               (order_no, internal_no, supplier_id, buyer_company, customer_name, currency,
                total_amount, deposit_ratio, payment_terms, has_deposit, status, sign_date,
                contract_delivery_date, current_delivery_date, created_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                order_no,
                req.internal_no.strip(),
                sup_id,
                req.buyer_company,
                req.customer_name,
                req.currency or "CNY",
                float(req.total_amount or 0),
                float(req.deposit_ratio or 0),
                req.payment_terms,
                1 if req.has_deposit else 0,
                st,
                req.sign_date,
                req.delivery_deadline,
                req.delivery_deadline,
                operator,
                ts,
                ts,
            ),
        )
        order_id = int(cur.lastrowid)

    for it in req.items:
        conn.execute(
            """INSERT INTO contract_items
               (order_id, sku_code, barcode, product_name, color, description, packaging_spec,
                qty_pcs, qty_sets, unit_price, line_amount)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                order_id,
                str(it.get("sku_code") or ""),
                str(it.get("barcode") or ""),
                str(it.get("product_name") or ""),
                str(it.get("color") or ""),
                str(it.get("description") or ""),
                str(it.get("packaging_spec") or ""),
                float(it.get("qty_pcs") or 0),
                float(it.get("qty_sets") or 0),
                float(it.get("unit_price") or 0),
                float(it.get("line_amount") or 0),
            ),
        )

    # 移动文件至正式 contracts 目录并写入留底记录
    final_rel = f"contracts/{uuid.uuid4().hex[:10]}_{_safe_filename(req.orig_name)}"
    final_path = (UPLOADS_DIR / final_rel).resolve()
    shutil.move(str(src), str(final_path))
    mime = mimetypes.guess_type(req.orig_name)[0] or "application/octet-stream"
    conn.execute(
        """INSERT INTO order_files (order_id, file_type, orig_name, rel_path, file_size, sha256, mime_type, uploaded_by, created_at)
           VALUES (?, 'contract_excel', ?, ?, ?, ?, ?, ?, ?)""",
        (order_id, req.orig_name, final_rel, req.file_size or final_path.stat().st_size, req.sha256, mime, operator, ts),
    )

    # 尝试自动认领历史未挂单的装箱明细行
    auto_linked = 0
    unlinked = conn.execute(
        "SELECT id, raw_order_no FROM packing_items WHERE order_id IS NULL AND raw_order_no != ''"
    ).fetchall()
    for p_row in unlinked:
        if match_order_id(conn, p_row["raw_order_no"]) == order_id:
            conn.execute("UPDATE packing_items SET order_id = ? WHERE id = ?", (order_id, p_row["id"]))
            auto_linked += 1

    add_timeline_event(
        conn,
        order_id,
        "contract_imported",
        f"{'更新' if existing else '新建'}订单并导入合同（{req.orig_name}）",
        f"金额 {req.currency} {req.total_amount:,.2f}，交期 {req.delivery_deadline or '未定'}，明细 {len(req.items)} 行"
        + (f"，自动匹配历史装箱 {auto_linked} 行" if auto_linked else ""),
        operator,
    )
    return {"order_id": order_id, "order_no": order_no, "auto_linked_packing": auto_linked}


@app.post("/api/import/contract/confirm")
def confirm_contract_import(req: ContractConfirmReq, user: dict = Depends(require_editor)):
    with db_session() as conn:
        return _persist_single_contract(conn, req, user["username"])


@app.post("/api/import/contract/batch-confirm")
def batch_confirm_contracts(items: list[ContractConfirmReq], user: dict = Depends(require_editor)):
    saved: list[dict] = []
    errors: list[dict] = []
    with db_session() as conn:
        for req in items:
            try:
                saved.append(_persist_single_contract(conn, req, user["username"]))
            except Exception as exc:
                errors.append({"order_no": req.order_no, "orig_name": req.orig_name, "error": str(exc)})
    return {"saved": saved, "errors": errors}


@app.post("/api/import/packing/preview")
def preview_packing_import(
    file: UploadFile = File(...),
    template_id: int | None = Form(default=None),
    _user: dict = Depends(require_editor),
):
    dest, rel, size, sha = _save_upload_file(file, "staging")

    col_override = None
    hdr_override = None
    tpl_name = ""
    with db_session() as conn:
        dup = conn.execute(
            "SELECT id, batch_name, created_at FROM packing_batches WHERE sha256 = ?", (sha,)
        ).fetchone()
        if template_id:
            tpl = conn.execute("SELECT * FROM parse_templates WHERE id = ?", (template_id,)).fetchone()
            if tpl:
                col_override = json.loads(tpl["col_map_json"])
                hdr_override = int(tpl["header_rows"])
                tpl_name = tpl["name"]

    try:
        parsed = parse_packing(
            dest, col_override=col_override, header_end_override=hdr_override, template_name=tpl_name
        )
    except Exception as exc:
        _safe_unlink(dest)
        raise HTTPException(status_code=400, detail=f"装箱单解析失败：{exc}") from exc

    # 预检查每一行订单号是否能在当前库中匹配到
    with db_session() as conn:
        for it in parsed["items"]:
            oid = match_order_id(conn, it["raw_order_no"])
            it["matched_order_id"] = oid

    return {
        "staging_rel": rel,
        "orig_name": _safe_filename(file.filename or "packing.xlsx"),
        "file_size": size,
        "sha256": sha,
        "duplicate_batch": dict(dup) if dup else None,
        "parsed": parsed,
    }


class PackingRemapReq(BaseModel):
    staging_rel: str
    col_map: dict[str, int]
    header_end_row: int = 0
    save_template_name: str = ""
    supplier_name: str = ""


@app.post("/api/import/packing/remap")
def remap_packing_preview(req: PackingRemapReq, user: dict = Depends(require_editor)):
    src = (UPLOADS_DIR / req.staging_rel).resolve()
    if UPLOADS_DIR.resolve() not in src.parents or not src.exists():
        raise HTTPException(status_code=400, detail="暂存文件已失效，请重新上传")

    parsed = parse_packing(
        src,
        col_override=req.col_map,
        header_end_override=req.header_end_row,
        template_name=req.save_template_name or "自定义映射",
    )
    with db_session() as conn:
        for it in parsed["items"]:
            it["matched_order_id"] = match_order_id(conn, it["raw_order_no"])
        if req.save_template_name.strip():
            conn.execute(
                """INSERT OR REPLACE INTO parse_templates
                   (doc_type, name, supplier_name, fingerprint_json, col_map_json, header_rows, created_by, created_at)
                   VALUES ('packing', ?, ?, ?, ?, ?, ?, ?)""",
                (
                    req.save_template_name.strip(),
                    req.supplier_name.strip(),
                    json.dumps({"headers": parsed["headers"]}, ensure_ascii=False),
                    json.dumps(req.col_map),
                    req.header_end_row,
                    user["username"],
                    now_str(),
                ),
            )
    return {"parsed": parsed, "template_saved": bool(req.save_template_name.strip())}


class PackingConfirmReq(BaseModel):
    staging_rel: str
    orig_name: str
    file_size: int = 0
    sha256: str
    batch_name: str = ""
    container_no: str = ""
    loading_date: str = ""
    loading_address: str = ""
    template_name: str = ""
    actual_ship_date: str = ""
    force_duplicate: bool = False
    items: list[dict[str, Any]]


@app.post("/api/import/packing/confirm")
def confirm_packing_import(req: PackingConfirmReq, user: dict = Depends(require_editor)):
    src = (UPLOADS_DIR / req.staging_rel).resolve()
    if UPLOADS_DIR.resolve() not in src.parents or not src.exists():
        raise HTTPException(status_code=400, detail="暂存文件已失效，请重新上传")

    with db_session() as conn:
        dup = conn.execute("SELECT id, batch_name FROM packing_batches WHERE sha256 = ?", (req.sha256,)).fetchone()
        if dup and not req.force_duplicate:
            raise HTTPException(
                status_code=409,
                detail=f"该装箱单文件已导入过（批次：{dup['batch_name']}），系统已自动拦截防重",
            )

        final_sha = req.sha256 if not dup else f"{req.sha256}_{uuid.uuid4().hex[:6]}"
        final_rel = f"packing/{uuid.uuid4().hex[:10]}_{_safe_filename(req.orig_name)}"
        final_path = (UPLOADS_DIR / final_rel).resolve()
        shutil.move(str(src), str(final_path))

        ts = now_str()
        total_ctns = round(sum(float(x.get("ctns") or 0) for x in req.items), 2)
        total_pcs = round(sum(float(x.get("pcs") or 0) for x in req.items), 2)
        total_gw = round(sum(float(x.get("gw_total") or 0) for x in req.items), 2)
        total_cbm = round(sum(float(x.get("cbm_total") or 0) for x in req.items), 4)

        cur = conn.execute(
            """INSERT INTO packing_batches
               (batch_name, orig_name, rel_path, sha256, container_no, loading_date, loading_address,
                template_name, total_rows, total_ctns, total_pcs, total_gw, total_cbm, uploaded_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                req.batch_name.strip() or Path(req.orig_name).stem,
                req.orig_name,
                final_rel,
                final_sha,
                req.container_no.strip(),
                req.loading_date.strip(),
                req.loading_address.strip(),
                req.template_name,
                len(req.items),
                total_ctns,
                total_pcs,
                total_gw,
                total_cbm,
                user["username"],
                ts,
            ),
        )
        batch_id = int(cur.lastrowid)

        matched_orders: set[int] = set()
        linked_cnt = 0
        for it in req.items:
            raw_no = str(it.get("raw_order_no") or "").strip()
            oid = it.get("order_id") or match_order_id(conn, raw_no)
            if oid:
                matched_orders.add(int(oid))
                linked_cnt += 1
            conn.execute(
                """INSERT INTO packing_items
                   (batch_id, order_id, raw_order_no, sheet_name, sku_code, product_name, category,
                    brand, material, outer_pack, pcs, ctns, l_cm, w_cm, h_cm, nw_unit, gw_unit,
                    cbm_unit, nw_total, gw_total, cbm_total, loading_address, extra_note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    batch_id,
                    oid,
                    raw_no,
                    str(it.get("sheet_name") or ""),
                    str(it.get("sku_code") or ""),
                    str(it.get("product_name") or ""),
                    str(it.get("category") or ""),
                    str(it.get("brand") or ""),
                    str(it.get("material") or ""),
                    float(it.get("outer_pack") or 0),
                    float(it.get("pcs") or 0),
                    float(it.get("ctns") or 0),
                    float(it.get("l_cm") or 0),
                    float(it.get("w_cm") or 0),
                    float(it.get("h_cm") or 0),
                    float(it.get("nw_unit") or 0),
                    float(it.get("gw_unit") or 0),
                    float(it.get("cbm_unit") or 0),
                    float(it.get("nw_total") or 0),
                    float(it.get("gw_total") or 0),
                    float(it.get("cbm_total") or 0),
                    str(it.get("loading_address") or ""),
                    str(it.get("extra_note") or ""),
                ),
            )

        # 对关联到的订单挂接留底文件并推进状态至“出货”
        mime = mimetypes.guess_type(req.orig_name)[0] or "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        for oid in matched_orders:
            conn.execute(
                """INSERT INTO order_files (order_id, file_type, orig_name, rel_path, file_size, sha256, mime_type, uploaded_by, created_at)
                   VALUES (?, 'packing_list', ?, ?, ?, ?, ?, ?, ?)""",
                (oid, req.orig_name, final_rel, req.file_size or final_path.stat().st_size, final_sha, mime, user["username"], ts),
            )
            if req.actual_ship_date.strip():
                conn.execute(
                    "UPDATE orders SET actual_ship_date = ?, updated_at = ? WHERE id = ?",
                    (req.actual_ship_date.strip(), ts, oid),
                )
            advance_status_by_file(conn, oid, "packing_list", user["username"], req.orig_name)

        return {
            "batch_id": batch_id,
            "total_rows": len(req.items),
            "linked_rows": linked_cnt,
            "unlinked_rows": len(req.items) - linked_cnt,
            "matched_order_count": len(matched_orders),
        }


@app.get("/api/templates")
def list_templates(_user: dict = Depends(require_user)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM parse_templates ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


@app.delete("/api/templates/{tpl_id}")
def delete_template(tpl_id: int, _user: dict = Depends(require_editor)):
    with db_session() as conn:
        conn.execute("DELETE FROM parse_templates WHERE id = ?", (tpl_id,))
    return {"ok": True}


# ---------------- 订单管理（9 态看板/列表/详情/留底预览/改期/出货时间） ----------------

class OrderCreateReq(BaseModel):
    order_no: str
    internal_no: str = ""
    supplier_name: str = ""
    customer_name: str = ""
    currency: str = "CNY"
    total_amount: float = 0.0
    has_deposit: bool = True
    contract_delivery_date: str = ""
    notes: str = ""


class OrderUpdateReq(BaseModel):
    internal_no: str | None = None
    customer_name: str | None = None
    total_amount: float | None = None
    has_deposit: bool | None = None
    status: str | None = None
    status_pinned: int | None = None
    current_delivery_date: str | None = None
    delivery_change_reason: str = ""
    actual_ship_date: str | None = None
    notes: str | None = None


@app.get("/api/orders")
def list_orders(
    q: str = "",
    status_filter: str = "",
    supplier_id: int | None = None,
    _user: dict = Depends(require_user),
):
    with db_session() as conn:
        sql = """SELECT o.*, COALESCE(s.name, '') AS supplier_name
                 FROM orders o LEFT JOIN suppliers s ON o.supplier_id = s.id WHERE 1=1"""
        params: list[Any] = []
        if status_filter:
            sql += " AND o.status = ?"
            params.append(status_filter)
        if supplier_id:
            sql += " AND o.supplier_id = ?"
            params.append(supplier_id)
        if q.strip():
            like = f"%{q.strip()}%"
            sql += " AND (o.order_no LIKE ? OR o.internal_no LIKE ? OR s.name LIKE ? OR o.customer_name LIKE ?)"
            params.extend([like, like, like, like])
        sql += " ORDER BY o.updated_at DESC, o.id DESC"
        rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["status_label"] = STATE_LABEL.get(d["status"], d["status"])
            d["finance"] = calc_order_finance(conn, d)
            d["packing_rows"] = conn.execute(
                "SELECT COUNT(*) AS c FROM packing_items WHERE order_id = ?", (d["id"],)
            ).fetchone()["c"]
            d["file_count"] = conn.execute(
                "SELECT COUNT(*) AS c FROM order_files WHERE order_id = ?", (d["id"],)
            ).fetchone()["c"]
            out.append(d)
    return out


@app.post("/api/orders")
def create_order(req: OrderCreateReq, user: dict = Depends(require_editor)):
    order_no = req.order_no.strip()
    if not order_no:
        raise HTTPException(status_code=400, detail="订单号不能为空")
    with db_session() as conn:
        if conn.execute("SELECT id FROM orders WHERE UPPER(order_no)=UPPER(?)", (order_no,)).fetchone():
            raise HTTPException(status_code=409, detail=f"订单 {order_no} 已存在")
        sup_id = _upsert_supplier(conn, req.supplier_name, source="order")
        ts = now_str()
        cur = conn.execute(
            """INSERT INTO orders
               (order_no, internal_no, supplier_id, customer_name, currency, total_amount,
                has_deposit, status, contract_delivery_date, current_delivery_date, notes,
                created_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'ordering', ?, ?, ?, ?, ?, ?)""",
            (
                order_no,
                req.internal_no.strip(),
                sup_id,
                req.customer_name.strip(),
                req.currency or "CNY",
                float(req.total_amount or 0),
                1 if req.has_deposit else 0,
                req.contract_delivery_date,
                req.contract_delivery_date,
                req.notes,
                user["username"],
                ts,
                ts,
            ),
        )
        oid = int(cur.lastrowid)
        add_timeline_event(conn, oid, "created", "手工新建订单", req.notes, user["username"])
        return {"id": oid, "order_no": order_no}


@app.get("/api/orders/{oid}")
def get_order_detail(oid: int, _user: dict = Depends(require_user)):
    with db_session() as conn:
        row = conn.execute(
            """SELECT o.*, COALESCE(s.name, '') AS supplier_name,
                      COALESCE(s.contact_name, '') AS supplier_contact,
                      COALESCE(s.contact_phone, '') AS supplier_phone
               FROM orders o LEFT JOIN suppliers s ON o.supplier_id = s.id
               WHERE o.id = ?""",
            (oid,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="订单不存在")
        order = dict(row)
        order["status_label"] = STATE_LABEL.get(order["status"], order["status"])
        order["finance"] = calc_order_finance(conn, order)

        contract_items = [
            dict(r) for r in conn.execute("SELECT * FROM contract_items WHERE order_id = ? ORDER BY id", (oid,)).fetchall()
        ]
        packing_items = [
            dict(r)
            for r in conn.execute(
                """SELECT pi.*, pb.batch_name, pb.container_no
                   FROM packing_items pi LEFT JOIN packing_batches pb ON pi.batch_id = pb.id
                   WHERE pi.order_id = ? ORDER BY pi.id""",
                (oid,),
            ).fetchall()
        ]
        files = [
            dict(r) for r in conn.execute("SELECT * FROM order_files WHERE order_id = ? ORDER BY id DESC", (oid,)).fetchall()
        ]
        for f in files:
            f["file_type_label"] = FILE_TYPES.get(f["file_type"], f["file_type"])
        payments = [
            dict(r)
            for r in conn.execute(
                """SELECT p.*, ofi.orig_name AS slip_name
                   FROM payments p LEFT JOIN order_files ofi ON p.slip_file_id = ofi.id
                   WHERE p.order_id = ? ORDER BY p.pay_date DESC, p.id DESC""",
                (oid,),
            ).fetchall()
        ]
        inspections = [
            dict(r) for r in conn.execute("SELECT * FROM inspections WHERE order_id = ? ORDER BY id DESC", (oid,)).fetchall()
        ]
        timeline = [
            dict(r) for r in conn.execute("SELECT * FROM order_timeline WHERE order_id = ? ORDER BY id DESC", (oid,)).fetchall()
        ]

    return {
        "order": order,
        "contract_items": contract_items,
        "packing_items": packing_items,
        "files": files,
        "payments": payments,
        "inspections": inspections,
        "timeline": timeline,
    }


@app.patch("/api/orders/{oid}")
def update_order(oid: int, req: OrderUpdateReq, user: dict = Depends(require_editor)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="订单不存在")
        ts = now_str()

        if req.status is not None:
            if req.status not in STATE_LABEL:
                raise HTTPException(status_code=400, detail="无效的订单状态")
            if req.status != row["status"]:
                pin = 1 if req.status_pinned is None else req.status_pinned
                conn.execute(
                    "UPDATE orders SET status = ?, status_pinned = ?, updated_at = ? WHERE id = ?",
                    (req.status, pin, ts, oid),
                )
                add_timeline_event(
                    conn,
                    oid,
                    "status_manual",
                    f"手动切换阶段：{STATE_LABEL.get(row['status'], row['status'])} → {STATE_LABEL[req.status]}",
                    "已锁定当前阶段" if pin else "",
                    user["username"],
                )
        elif req.status_pinned is not None:
            conn.execute("UPDATE orders SET status_pinned = ?, updated_at = ? WHERE id = ?", (req.status_pinned, ts, oid))

        if req.current_delivery_date is not None and req.current_delivery_date != row["current_delivery_date"]:
            old_dl = row["current_delivery_date"] or row["contract_delivery_date"] or "未设定"
            conn.execute(
                "UPDATE orders SET current_delivery_date = ?, updated_at = ? WHERE id = ?",
                (req.current_delivery_date, ts, oid),
            )
            add_timeline_event(
                conn,
                oid,
                "delivery_changed",
                f"更新预计交期：{old_dl} → {req.current_delivery_date}",
                req.delivery_change_reason or "手动调整交期",
                user["username"],
            )

        if req.actual_ship_date is not None and req.actual_ship_date != row["actual_ship_date"]:
            conn.execute(
                "UPDATE orders SET actual_ship_date = ?, updated_at = ? WHERE id = ?",
                (req.actual_ship_date, ts, oid),
            )
            add_timeline_event(
                conn,
                oid,
                "ship_date_updated",
                f"填写实际出货时间：{req.actual_ship_date}",
                "",
                user["username"],
            )

        for field in ("internal_no", "customer_name", "total_amount", "notes"):
            val = getattr(req, field)
            if val is not None:
                conn.execute(f"UPDATE orders SET {field} = ?, updated_at = ? WHERE id = ?", (val, ts, oid))

        if req.has_deposit is not None:
            conn.execute("UPDATE orders SET has_deposit = ?, updated_at = ? WHERE id = ?", (1 if req.has_deposit else 0, ts, oid))

    return {"ok": True}


@app.delete("/api/orders/{oid}")
def delete_order(oid: int, _user: dict = Depends(require_admin)):
    with db_session() as conn:
        conn.execute("DELETE FROM orders WHERE id = ?", (oid,))
    return {"ok": True}


@app.post("/api/orders/{oid}/files")
def upload_order_file(
    oid: int,
    file_type: str = Form(...),
    note: str = Form(default=""),
    files: list[UploadFile] = File(...),
    user: dict = Depends(require_editor),
):
    if file_type not in FILE_TYPES:
        raise HTTPException(status_code=400, detail="未知的材料类型")
    with db_session() as conn:
        order = conn.execute("SELECT id, order_no FROM orders WHERE id = ?", (oid,)).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")

        saved_ids: list[int] = []
        ts = now_str()
        for f in files:
            dest, rel, size, sha = _save_upload_file(f, "order_files")
            orig = _safe_filename(f.filename or "file")
            mime = mimetypes.guess_type(orig)[0] or "application/octet-stream"
            cur = conn.execute(
                """INSERT INTO order_files
                   (order_id, file_type, orig_name, rel_path, file_size, sha256, mime_type, note, uploaded_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (oid, file_type, orig, rel, size, sha, mime, note, user["username"], ts),
            )
            saved_ids.append(int(cur.lastrowid))
            add_timeline_event(
                conn,
                oid,
                "file_uploaded",
                f"上传留底：{FILE_TYPES[file_type]}",
                f"{orig}" + (f"（{note}）" if note else ""),
                user["username"],
            )
            advance_status_by_file(conn, oid, file_type, user["username"], orig)

    return {"file_ids": saved_ids}


@app.get("/api/files/{fid}/view")
def view_uploaded_file(fid: int, download: int = 0, _user: dict = Depends(require_user)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM order_files WHERE id = ?", (fid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="文件记录不存在")
    target = (UPLOADS_DIR / row["rel_path"]).resolve()
    if UPLOADS_DIR.resolve() not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail="磁盘文件不存在")
    media = row["mime_type"] or mimetypes.guess_type(row["orig_name"])[0] or "application/octet-stream"
    if download:
        return FileResponse(path=str(target), filename=row["orig_name"], media_type=media)
    return FileResponse(path=str(target), media_type=media)


@app.get("/api/raw-file")
def view_raw_rel_file(rel: str, download: int = 0, _user: dict = Depends(require_user)):
    target = (UPLOADS_DIR / rel).resolve()
    if UPLOADS_DIR.resolve() not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if download:
        return FileResponse(path=str(target), filename=target.name, media_type=media)
    return FileResponse(path=str(target), media_type=media)


# ---------------- 装箱批次与未挂单批量归集 ----------------

@app.get("/api/packing/batches")
def list_packing_batches(_user: dict = Depends(require_user)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM packing_batches ORDER BY id DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["unlinked_count"] = conn.execute(
                "SELECT COUNT(*) AS c FROM packing_items WHERE batch_id = ? AND order_id IS NULL",
                (d["id"],),
            ).fetchone()["c"]
            out.append(d)
    return out


@app.get("/api/packing/items")
def list_packing_items(
    batch_id: int | None = None,
    only_unlinked: int = 0,
    q: str = "",
    _user: dict = Depends(require_user),
):
    with db_session() as conn:
        sql = """SELECT pi.*, pb.batch_name, pb.container_no, COALESCE(o.order_no, '') AS linked_order_no
                 FROM packing_items pi
                 LEFT JOIN packing_batches pb ON pi.batch_id = pb.id
                 LEFT JOIN orders o ON pi.order_id = o.id
                 WHERE 1=1"""
        params: list[Any] = []
        if batch_id:
            sql += " AND pi.batch_id = ?"
            params.append(batch_id)
        if only_unlinked:
            sql += " AND pi.order_id IS NULL"
        if q.strip():
            like = f"%{q.strip()}%"
            sql += " AND (pi.sku_code LIKE ? OR pi.product_name LIKE ? OR pi.raw_order_no LIKE ? OR o.order_no LIKE ?)"
            params.extend([like, like, like, like])
        sql += " ORDER BY pi.id DESC LIMIT 500"
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


class LinkPackingReq(BaseModel):
    packing_item_ids: list[int]
    order_id: int


@app.post("/api/packing/link-order")
def link_packing_to_order(req: LinkPackingReq, user: dict = Depends(require_editor)):
    if not req.packing_item_ids:
        raise HTTPException(status_code=400, detail="请先勾选需要挂单的装箱明细")
    with db_session() as conn:
        order = conn.execute("SELECT id, order_no FROM orders WHERE id = ?", (req.order_id,)).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="目标订单不存在")
        placeholders = ",".join("?" for _ in req.packing_item_ids)
        conn.execute(
            f"UPDATE packing_items SET order_id = ? WHERE id IN ({placeholders})",
            [req.order_id, *req.packing_item_ids],
        )
        add_timeline_event(
            conn,
            req.order_id,
            "packing_linked",
            f"人工挂接装箱明细 {len(req.packing_item_ids)} 行",
            f"订单号：{order['order_no']}",
            user["username"],
        )
    return {"ok": True, "linked": len(req.packing_item_ids)}


# ---------------- 财务往来与水单核销 ----------------

@app.get("/api/finance/summary")
def finance_summary(_user: dict = Depends(require_user)):
    with db_session() as conn:
        orders = conn.execute(
            """SELECT o.*, COALESCE(s.name, '未指定工厂') AS supplier_name
               FROM orders o LEFT JOIN suppliers s ON o.supplier_id = s.id
               ORDER BY o.updated_at DESC"""
        ).fetchall()
        order_rows = []
        by_supplier: dict[str, dict[str, Any]] = {}

        for o in orders:
            fin = calc_order_finance(conn, o)
            sname = o["supplier_name"]
            if sname not in by_supplier:
                by_supplier[sname] = {
                    "supplier_id": o["supplier_id"],
                    "supplier_name": sname,
                    "order_count": 0,
                    "total_amount": 0.0,
                    "paid_goods": 0.0,
                    "unpaid_goods": 0.0,
                    "extra_fees": 0.0,
                }
            agg = by_supplier[sname]
            agg["order_count"] += 1
            agg["total_amount"] = round(agg["total_amount"] + fin["total_amount"], 2)
            agg["paid_goods"] = round(agg["paid_goods"] + fin["paid_goods"], 2)
            agg["unpaid_goods"] = round(agg["unpaid_goods"] + fin["unpaid_goods"], 2)
            agg["extra_fees"] = round(agg["extra_fees"] + fin["extra_fees"], 2)

            order_rows.append(
                {
                    "id": o["id"],
                    "order_no": o["order_no"],
                    "internal_no": o["internal_no"],
                    "supplier_name": sname,
                    "status": o["status"],
                    "status_label": STATE_LABEL.get(o["status"], o["status"]),
                    "currency": o["currency"],
                    **fin,
                }
            )

        payments = [
            dict(r)
            for r in conn.execute(
                """SELECT p.*, o.order_no, COALESCE(s.name, '') AS supplier_name,
                          ofi.orig_name AS slip_name
                   FROM payments p
                   JOIN orders o ON p.order_id = o.id
                   LEFT JOIN suppliers s ON p.supplier_id = s.id
                   LEFT JOIN order_files ofi ON p.slip_file_id = ofi.id
                   ORDER BY p.pay_date DESC, p.id DESC LIMIT 200"""
            ).fetchall()
        ]

    totals = {
        "total_amount": round(sum(x["total_amount"] for x in order_rows), 2),
        "paid_goods": round(sum(x["paid_goods"] for x in order_rows), 2),
        "unpaid_goods": round(sum(x["unpaid_goods"] for x in order_rows), 2),
        "extra_fees": round(sum(x["extra_fees"] for x in order_rows), 2),
    }
    return {
        "totals": totals,
        "by_supplier": sorted(by_supplier.values(), key=lambda x: x["unpaid_goods"], reverse=True),
        "orders": order_rows,
        "payments": payments,
    }


@app.post("/api/finance/payments")
def add_payment(
    order_id: int = Form(...),
    pay_date: str = Form(...),
    amount: float = Form(...),
    category: str = Form(...),
    fee_label: str = Form(default=""),
    notes: str = Form(default=""),
    slip: UploadFile | None = File(default=None),
    user: dict = Depends(require_editor),
):
    if category not in ("deposit", "balance", "extra_fee"):
        raise HTTPException(status_code=400, detail="款项性质仅限 deposit / balance / extra_fee")
    if amount <= 0:
        raise HTTPException(status_code=400, detail="金额必须大于 0")

    with db_session() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")

        ts = now_str()
        slip_file_id: int | None = None
        if slip and slip.filename:
            _, rel, size, sha = _save_upload_file(slip, "order_files")
            orig = _safe_filename(slip.filename)
            mime = mimetypes.guess_type(orig)[0] or "application/octet-stream"
            ftype = "deposit_slip" if category == "deposit" else "payment_slip"
            cur_f = conn.execute(
                """INSERT INTO order_files
                   (order_id, file_type, orig_name, rel_path, file_size, sha256, mime_type, note, uploaded_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, ftype, orig, rel, size, sha, mime, notes, user["username"], ts),
            )
            slip_file_id = int(cur_f.lastrowid)
            if category == "deposit":
                advance_status_by_file(conn, order_id, "deposit_slip", user["username"], orig)

        cur = conn.execute(
            """INSERT INTO payments
               (order_id, supplier_id, pay_date, amount, currency, category, fee_label, slip_file_id, notes, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                order_id,
                order["supplier_id"],
                pay_date,
                float(amount),
                order["currency"] or "CNY",
                category,
                fee_label,
                slip_file_id,
                notes,
                user["username"],
                ts,
            ),
        )
        cat_label = {"deposit": "定金", "balance": "货款/尾款", "extra_fee": f"出货杂费({fee_label or '杂费'})"}[category]
        add_timeline_event(
            conn,
            order_id,
            "payment_added",
            f"登记{cat_label}：{order['currency']} {amount:,.2f}",
            f"日期 {pay_date}" + (f" · {notes}" if notes else ""),
            user["username"],
        )
        return {"id": cur.lastrowid, "finance": calc_order_finance(conn, order)}


@app.delete("/api/finance/payments/{pid}")
def delete_payment(pid: int, _user: dict = Depends(require_editor)):
    with db_session() as conn:
        conn.execute("DELETE FROM payments WHERE id = ?", (pid,))
    return {"ok": True}


# ---------------- 供应商轻量台账 ----------------

class SupplierReq(BaseModel):
    name: str
    short_name: str = ""
    contact_name: str = ""
    contact_phone: str = ""
    address: str = ""
    notes: str = ""


@app.get("/api/suppliers")
def list_suppliers(_user: dict = Depends(require_user)):
    with db_session() as conn:
        sups = conn.execute("SELECT * FROM suppliers ORDER BY id DESC").fetchall()
        out = []
        for s in sups:
            d = dict(s)
            orders = conn.execute(
                "SELECT id, order_no, internal_no, status, total_amount, currency, current_delivery_date FROM orders WHERE supplier_id = ? ORDER BY id DESC",
                (s["id"],),
            ).fetchall()
            order_list = []
            total_amt = 0.0
            unpaid_amt = 0.0
            for o in orders:
                fin = calc_order_finance(conn, o)
                total_amt += fin["total_amount"]
                unpaid_amt += fin["unpaid_goods"]
                od = dict(o)
                od["status_label"] = STATE_LABEL.get(o["status"], o["status"])
                od["unpaid_goods"] = fin["unpaid_goods"]
                order_list.append(od)
            d["orders"] = order_list
            d["order_count"] = len(order_list)
            d["total_amount"] = round(total_amt, 2)
            d["unpaid_goods"] = round(unpaid_amt, 2)
            out.append(d)
    return out


@app.post("/api/suppliers")
def create_supplier(req: SupplierReq, _user: dict = Depends(require_editor)):
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="工厂名称不能为空")
    with db_session() as conn:
        sid = _upsert_supplier(
            conn, req.name, req.contact_name, req.contact_phone, req.address, source="manual"
        )
        conn.execute(
            "UPDATE suppliers SET short_name=?, notes=?, updated_at=? WHERE id=?",
            (req.short_name, req.notes, now_str(), sid),
        )
    return {"id": sid}


# ---------------- 验货中心 ----------------

@app.get("/api/inspections")
def list_inspections(_user: dict = Depends(require_user)):
    with db_session() as conn:
        rows = conn.execute(
            """SELECT i.*, o.order_no, COALESCE(s.name, '') AS supplier_name
               FROM inspections i
               JOIN orders o ON i.order_id = o.id
               LEFT JOIN suppliers s ON o.supplier_id = s.id
               ORDER BY i.id DESC"""
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            photo_ids = json.loads(d["photo_file_ids_json"] or "[]")
            pkg_ids = json.loads(d["packaging_file_ids_json"] or "[]")
            all_ids = list(dict.fromkeys([*photo_ids, *pkg_ids]))
            files_map = {}
            if all_ids:
                ph = ",".join("?" for _ in all_ids)
                for fr in conn.execute(f"SELECT id, orig_name, rel_path, file_type FROM order_files WHERE id IN ({ph})", all_ids).fetchall():
                    files_map[fr["id"]] = dict(fr)
            d["photos"] = [files_map[i] for i in photo_ids if i in files_map]
            d["packaging_files"] = [files_map[i] for i in pkg_ids if i in files_map]
            d["checklist"] = json.loads(d["checklist_json"] or "[]")
            out.append(d)
    return out


@app.post("/api/inspections/create")
def create_inspection(
    order_id: int = Form(...),
    inspector: str = Form(default=""),
    inspect_date: str = Form(default=""),
    photos: list[UploadFile] = File(default=[]),
    packaging_files: list[UploadFile] = File(default=[]),
    user: dict = Depends(require_editor),
):
    with db_session() as conn:
        order = conn.execute("SELECT id FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")

        ts = now_str()
        photo_ids: list[int] = []
        for f in photos:
            if not f.filename:
                continue
            _, rel, size, sha = _save_upload_file(f, "inspections")
            orig = _safe_filename(f.filename)
            mime = mimetypes.guess_type(orig)[0] or "image/jpeg"
            cur = conn.execute(
                """INSERT INTO order_files
                   (order_id, file_type, orig_name, rel_path, file_size, sha256, mime_type, uploaded_by, created_at)
                   VALUES (?, 'inspection_photo', ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, orig, rel, size, sha, mime, user["username"], ts),
            )
            photo_ids.append(int(cur.lastrowid))

        pkg_ids: list[int] = []
        for f in packaging_files:
            if not f.filename:
                continue
            _, rel, size, sha = _save_upload_file(f, "inspections")
            orig = _safe_filename(f.filename)
            mime = mimetypes.guess_type(orig)[0] or "application/octet-stream"
            ftype = "outer_carton" if ("外箱" in orig or "carton" in orig.lower()) else "color_box"
            cur = conn.execute(
                """INSERT INTO order_files
                   (order_id, file_type, orig_name, rel_path, file_size, sha256, mime_type, uploaded_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, ftype, orig, rel, size, sha, mime, user["username"], ts),
            )
            pkg_ids.append(int(cur.lastrowid))

        # 若未新上传照片但该订单已有验货照，也可直接复用
        if not photo_ids:
            existing_photos = conn.execute(
                "SELECT id FROM order_files WHERE order_id = ? AND file_type = 'inspection_photo'",
                (order_id,),
            ).fetchall()
            photo_ids = [int(r["id"]) for r in existing_photos]

        insp = generate_inspection_report(
            conn,
            order_id,
            inspector,
            inspect_date or datetime.now().strftime("%Y-%m-%d"),
            photo_ids,
            pkg_ids,
            user["username"],
        )
    return insp


class InspectionReviewReq(BaseModel):
    review_status: str = Field(pattern="^(pending|approved|rejected)$")
    review_note: str = ""
    checklist: list[dict[str, Any]] | None = None


@app.patch("/api/inspections/{insp_id}/review")
def review_inspection(insp_id: int, req: InspectionReviewReq, user: dict = Depends(require_editor)):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM inspections WHERE id = ?", (insp_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="验货记录不存在")
        ts = now_str()
        checklist_sql = ", checklist_json = ?" if req.checklist is not None else ""
        params: list[Any] = [req.review_status, req.review_note, user["username"], ts, ts]
        if req.checklist is not None:
            params.append(json.dumps(req.checklist, ensure_ascii=False))
        params.append(insp_id)
        conn.execute(
            f"""UPDATE inspections
                SET review_status = ?, review_note = ?, reviewed_by = ?, reviewed_at = ?, updated_at = ?{checklist_sql}
                WHERE id = ?""",
            params,
        )
        label = {"approved": "审核通过", "rejected": "退回整改", "pending": "重设为待审"}[req.review_status]
        add_timeline_event(
            conn,
            row["order_id"],
            "inspection_reviewed",
            f"验货单 #{insp_id} {label}",
            req.review_note,
            user["username"],
        )
    return {"ok": True}


# ---------------- 展会模块（名片+摊位图 ↔ 目录册批量识别配对） ----------------

@app.get("/api/exhibitions")
def list_exhibition_batches(_user: dict = Depends(require_user)):
    with db_session() as conn:
        batches = conn.execute("SELECT * FROM exhibition_batches ORDER BY id DESC").fetchall()
        out = []
        for b in batches:
            d = dict(b)
            d["card_count"] = conn.execute(
                "SELECT COUNT(*) AS c FROM exhibition_cards WHERE batch_id = ?", (b["id"],)
            ).fetchone()["c"]
            d["catalog_count"] = conn.execute(
                "SELECT COUNT(*) AS c FROM exhibition_catalogs WHERE batch_id = ?", (b["id"],)
            ).fetchone()["c"]
            out.append(d)
    return out


@app.post("/api/exhibitions/batches")
def create_exhibition_batch(
    name: str = Form(...),
    event_date: str = Form(default=""),
    location: str = Form(default=""),
    notes: str = Form(default=""),
    user: dict = Depends(require_editor),
):
    with db_session() as conn:
        cur = conn.execute(
            """INSERT INTO exhibition_batches (name, event_date, location, notes, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (name.strip(), event_date, location, notes, user["username"], now_str()),
        )
        return {"id": cur.lastrowid}


@app.get("/api/exhibitions/batches/{bid}")
def get_exhibition_batch(bid: int, _user: dict = Depends(require_user)):
    with db_session() as conn:
        batch = conn.execute("SELECT * FROM exhibition_batches WHERE id = ?", (bid,)).fetchone()
        if not batch:
            raise HTTPException(status_code=404, detail="展会批次不存在")
        catalogs = [
            dict(r) for r in conn.execute("SELECT * FROM exhibition_catalogs WHERE batch_id = ? ORDER BY id", (bid,)).fetchall()
        ]
        cards = [
            dict(r) for r in conn.execute("SELECT * FROM exhibition_cards WHERE batch_id = ? ORDER BY id", (bid,)).fetchall()
        ]
    return {"batch": dict(batch), "catalogs": catalogs, "cards": cards}


@app.post("/api/exhibitions/batches/{bid}/upload")
def upload_exhibition_files(
    bid: int,
    card_images: list[UploadFile] = File(default=[]),
    catalogs: list[UploadFile] = File(default=[]),
    auto_analyze: int = Form(default=1),
    _user: dict = Depends(require_editor),
):
    with db_session() as conn:
        if not conn.execute("SELECT id FROM exhibition_batches WHERE id = ?", (bid,)).fetchone():
            raise HTTPException(status_code=404, detail="展会批次不存在")
        ts = now_str()
        added_catalogs = 0
        for f in catalogs:
            if not f.filename:
                continue
            dest, rel, size, _ = _save_upload_file(f, "exhibitions")
            orig = _safe_filename(f.filename)
            summary = extract_catalog_summary(dest)
            conn.execute(
                """INSERT INTO exhibition_catalogs
                   (batch_id, orig_name, rel_path, file_ext, file_size, extracted_summary, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (bid, orig, rel, dest.suffix.lower(), size, summary, ts),
            )
            added_catalogs += 1

        added_cards = 0
        for f in card_images:
            if not f.filename:
                continue
            _, rel, _, _ = _save_upload_file(f, "exhibitions")
            orig = _safe_filename(f.filename)
            conn.execute(
                """INSERT INTO exhibition_cards (batch_id, orig_name, rel_path, created_at)
                   VALUES (?, ?, ?, ?)""",
                (bid, orig, rel, ts),
            )
            added_cards += 1

        analyze_res = None
        if auto_analyze:
            analyze_res = analyze_exhibition_batch(conn, bid)

    return {"added_cards": added_cards, "added_catalogs": added_catalogs, "analyze": analyze_res}


@app.post("/api/exhibitions/batches/{bid}/analyze")
def trigger_exhibition_analyze(bid: int, _user: dict = Depends(require_editor)):
    with db_session() as conn:
        if not conn.execute("SELECT id FROM exhibition_batches WHERE id = ?", (bid,)).fetchone():
            raise HTTPException(status_code=404, detail="展会批次不存在")
        return analyze_exhibition_batch(conn, bid)


class CardUpdateReq(BaseModel):
    factory_name: str | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    products: str | None = None
    booth_no: str | None = None
    matched_catalog_id: int | None = None
    confirmed: int | None = None
    notes: str | None = None


@app.patch("/api/exhibitions/cards/{cid}")
def update_exhibition_card(cid: int, req: CardUpdateReq, _user: dict = Depends(require_editor)):
    with db_session() as conn:
        if not conn.execute("SELECT id FROM exhibition_cards WHERE id = ?", (cid,)).fetchone():
            raise HTTPException(status_code=404, detail="名片记录不存在")
        for k, v in req.model_dump(exclude_unset=True).items():
            conn.execute(f"UPDATE exhibition_cards SET {k} = ? WHERE id = ?", (v, cid))
    return {"ok": True}


@app.post("/api/exhibitions/cards/{cid}/to-supplier")
def exhibition_card_to_supplier(cid: int, _user: dict = Depends(require_editor)):
    with db_session() as conn:
        card = conn.execute("SELECT * FROM exhibition_cards WHERE id = ?", (cid,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="名片记录不存在")
        if not card["factory_name"].strip():
            raise HTTPException(status_code=400, detail="请先填写或识别出工厂名称再导入供应商库")
        sid = _upsert_supplier(
            conn,
            card["factory_name"],
            card["contact_name"],
            card["contact_phone"],
            source="exhibition",
        )
        conn.execute(
            "UPDATE exhibition_cards SET supplier_id = ?, confirmed = 1 WHERE id = ?", (sid, cid)
        )
        return {"supplier_id": sid}


# ---------------- 全站 AI 悬浮秘书 ----------------

class ChatReq(BaseModel):
    question: str
    history: list[dict[str, str]] = []


@app.post("/api/secretary/chat")
def secretary_chat(req: ChatReq, _user: dict = Depends(require_user)):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="请输入问题")
    with db_session() as conn:
        return ask_secretary(conn, req.question.strip(), req.history)


# ---------------- 静态前端挂载 ----------------

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    idx = STATIC_DIR / "index.html"
    if not idx.exists():
        raise HTTPException(status_code=404, detail="前端页面尚未构建")
    return FileResponse(str(idx))
