# -*- coding: utf-8 -*-
"""SQLite 数据库连接、建表与基础辅助方法（16 张核心表）。"""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

from .config import DB_PATH, DEFAULT_APP_TITLE, ensure_dirs


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    iters = 120_000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iters)
    return f"pbkdf2_sha256${iters}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        alg, iters_s, salt, hex_hash = stored.split("$", 3)
        if alg != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_s)
        )
        return secrets.compare_digest(dk.hex(), hex_hash)
    except Exception:
        return False


def get_conn() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer' CHECK(role IN ('admin','editor','viewer')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    short_name TEXT NOT NULL DEFAULT '',
    contact_name TEXT NOT NULL DEFAULT '',
    contact_phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT UNIQUE NOT NULL,
    internal_no TEXT NOT NULL DEFAULT '',
    supplier_id INTEGER REFERENCES suppliers(id) ON DELETE SET NULL,
    buyer_company TEXT NOT NULL DEFAULT '',
    customer_name TEXT NOT NULL DEFAULT '',
    currency TEXT NOT NULL DEFAULT 'CNY',
    total_amount REAL NOT NULL DEFAULT 0,
    deposit_ratio REAL NOT NULL DEFAULT 0,
    payment_terms TEXT NOT NULL DEFAULT '',
    has_deposit INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'ordering',
    status_pinned INTEGER NOT NULL DEFAULT 0,
    sign_date TEXT NOT NULL DEFAULT '',
    contract_delivery_date TEXT NOT NULL DEFAULT '',
    current_delivery_date TEXT NOT NULL DEFAULT '',
    actual_ship_date TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_timeline (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    file_type TEXT NOT NULL,
    orig_name TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    uploaded_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contract_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    sku_code TEXT NOT NULL DEFAULT '',
    barcode TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    packaging_spec TEXT NOT NULL DEFAULT '',
    qty_pcs REAL NOT NULL DEFAULT 0,
    qty_sets REAL NOT NULL DEFAULT 0,
    unit_price REAL NOT NULL DEFAULT 0,
    line_amount REAL NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS packing_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_name TEXT NOT NULL,
    orig_name TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    sha256 TEXT UNIQUE NOT NULL,
    container_no TEXT NOT NULL DEFAULT '',
    loading_date TEXT NOT NULL DEFAULT '',
    loading_address TEXT NOT NULL DEFAULT '',
    template_name TEXT NOT NULL DEFAULT '',
    total_rows INTEGER NOT NULL DEFAULT 0,
    total_ctns REAL NOT NULL DEFAULT 0,
    total_pcs REAL NOT NULL DEFAULT 0,
    total_gw REAL NOT NULL DEFAULT 0,
    total_cbm REAL NOT NULL DEFAULT 0,
    uploaded_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS packing_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES packing_batches(id) ON DELETE CASCADE,
    order_id INTEGER REFERENCES orders(id) ON DELETE SET NULL,
    raw_order_no TEXT NOT NULL DEFAULT '',
    sheet_name TEXT NOT NULL DEFAULT '',
    sku_code TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    material TEXT NOT NULL DEFAULT '',
    outer_pack REAL NOT NULL DEFAULT 0,
    pcs REAL NOT NULL DEFAULT 0,
    ctns REAL NOT NULL DEFAULT 0,
    l_cm REAL NOT NULL DEFAULT 0,
    w_cm REAL NOT NULL DEFAULT 0,
    h_cm REAL NOT NULL DEFAULT 0,
    nw_unit REAL NOT NULL DEFAULT 0,
    gw_unit REAL NOT NULL DEFAULT 0,
    cbm_unit REAL NOT NULL DEFAULT 0,
    nw_total REAL NOT NULL DEFAULT 0,
    gw_total REAL NOT NULL DEFAULT 0,
    cbm_total REAL NOT NULL DEFAULT 0,
    loading_address TEXT NOT NULL DEFAULT '',
    extra_note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    supplier_id INTEGER REFERENCES suppliers(id) ON DELETE SET NULL,
    pay_date TEXT NOT NULL,
    amount REAL NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CNY',
    category TEXT NOT NULL DEFAULT 'deposit' CHECK(category IN ('deposit','balance','extra_fee')),
    fee_label TEXT NOT NULL DEFAULT '',
    slip_file_id INTEGER REFERENCES order_files(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inspections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    inspector TEXT NOT NULL DEFAULT '',
    inspect_date TEXT NOT NULL DEFAULT '',
    photo_file_ids_json TEXT NOT NULL DEFAULT '[]',
    packaging_file_ids_json TEXT NOT NULL DEFAULT '[]',
    ai_report_md TEXT NOT NULL DEFAULT '',
    checklist_json TEXT NOT NULL DEFAULT '[]',
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK(review_status IN ('pending','approved','rejected')),
    review_note TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exhibition_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    event_date TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exhibition_catalogs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES exhibition_batches(id) ON DELETE CASCADE,
    orig_name TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    file_ext TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    extracted_summary TEXT NOT NULL DEFAULT '',
    inferred_supplier TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exhibition_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES exhibition_batches(id) ON DELETE CASCADE,
    orig_name TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    factory_name TEXT NOT NULL DEFAULT '',
    contact_name TEXT NOT NULL DEFAULT '',
    contact_phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    products TEXT NOT NULL DEFAULT '',
    booth_no TEXT NOT NULL DEFAULT '',
    matched_catalog_id INTEGER REFERENCES exhibition_catalogs(id) ON DELETE SET NULL,
    match_confidence REAL NOT NULL DEFAULT 0,
    match_reason TEXT NOT NULL DEFAULT '',
    confirmed INTEGER NOT NULL DEFAULT 0,
    supplier_id INTEGER REFERENCES suppliers(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    urgency TEXT NOT NULL DEFAULT 'medium' CHECK(urgency IN ('high','medium','low')),
    due_date TEXT NOT NULL DEFAULT '',
    order_id INTEGER REFERENCES orders(id) ON DELETE SET NULL,
    is_done INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS parse_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_type TEXT NOT NULL CHECK(doc_type IN ('packing','contract')),
    name TEXT NOT NULL,
    supplier_name TEXT NOT NULL DEFAULT '',
    fingerprint_json TEXT NOT NULL DEFAULT '{}',
    col_map_json TEXT NOT NULL DEFAULT '{}',
    header_rows INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(doc_type, name)
);

CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_internal ON orders(internal_no);
CREATE INDEX IF NOT EXISTS idx_packing_items_order ON packing_items(order_id);
CREATE INDEX IF NOT EXISTS idx_packing_items_raw ON packing_items(raw_order_no);
CREATE INDEX IF NOT EXISTS idx_payments_order ON payments(order_id);
CREATE INDEX IF NOT EXISTS idx_todos_done ON todos(is_done, urgency);
"""


DEFAULT_SETTINGS = {
    "app_title": DEFAULT_APP_TITLE,
    "llm_provider": "gemini",
    "llm_protocol": "gemini",
    "llm_base_url": "https://generativelanguage.googleapis.com/v1beta",
    "llm_api_key": "",
    "llm_text_model": "gemini-2.5-flash",
    "llm_vision_model": "gemini-2.5-flash",
}


def init_db() -> None:
    """初始化表结构、默认设置与默认管理员账号。"""
    with db_session() as conn:
        conn.executescript(SCHEMA_SQL)
        ts = now_str()
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                (k, v, ts),
            )
        # 持久化 JWT/HMAC 秘钥
        sec_row = conn.execute("SELECT value FROM settings WHERE key='auth_secret'").fetchone()
        if not sec_row or not sec_row["value"]:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES ('auth_secret', ?, ?)",
                (secrets.token_hex(32), ts),
            )
        # 默认管理员（仅当没有任何用户时创建）
        cnt = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if cnt == 0:
            conn.execute(
                """INSERT INTO users (username, display_name, password_hash, role, is_active, created_at)
                   VALUES (?, ?, ?, 'admin', 1, ?)""",
                ("admin", "Paul（管理员）", hash_password("admin123"), ts),
            )


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
        (key, value, now_str()),
    )


def get_public_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute("SELECT key, value FROM settings WHERE key != 'auth_secret'").fetchall()
    data = {r["key"]: r["value"] for r in rows}
    raw_key = data.get("llm_api_key", "")
    data["llm_configured"] = bool(raw_key.strip()) or data.get("llm_provider") == "ollama"
    if raw_key:
        data["llm_api_key_masked"] = (
            raw_key[:4] + "****" + raw_key[-4:] if len(raw_key) > 10 else "****"
        )
    else:
        data["llm_api_key_masked"] = ""
    data.pop("llm_api_key", None)
    return data


def add_timeline_event(
    conn: sqlite3.Connection,
    order_id: int,
    event_type: str,
    title: str,
    detail: str = "",
    operator: str = "",
) -> None:
    conn.execute(
        """INSERT INTO order_timeline (order_id, event_type, title, detail, operator, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (order_id, event_type, title, detail, operator, now_str()),
    )
