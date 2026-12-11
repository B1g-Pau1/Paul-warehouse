# -*- coding: utf-8 -*-
"""基于 HMAC-SHA256 的无状态签名 Token 鉴权与三级权限依赖（admin/editor/viewer）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Depends, Header, HTTPException, Query, status

from .db import db_session, get_setting

TOKEN_TTL_SECONDS = 7 * 24 * 3600


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _get_secret() -> bytes:
    with db_session() as conn:
        sec = get_setting(conn, "auth_secret", "fallback-workbench-secret")
    return sec.encode("utf-8")


def create_token(user: dict[str, Any]) -> str:
    payload = {
        "uid": int(user["id"]),
        "username": user["username"],
        "role": user["role"],
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = _b64_encode(raw)
    sig = hmac.new(_get_secret(), b64.encode("ascii"), hashlib.sha256).digest()
    return f"{b64}.{_b64_encode(sig)}"


def decode_token(token: str) -> dict[str, Any]:
    try:
        b64, sig_b64 = token.split(".", 1)
        expected = hmac.new(_get_secret(), b64.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64_encode(expected), sig_b64):
            raise ValueError("invalid signature")
        payload = json.loads(_b64_decode(b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            raise ValueError("token expired")
        return payload
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录状态无效或已过期，请重新登录",
        ) from exc


def require_user(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> dict[str, Any]:
    raw_token = ""
    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization[7:].strip()
    elif token:
        raw_token = token.strip()
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")

    payload = decode_token(raw_token)
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, username, display_name, role, is_active FROM users WHERE id = ?",
            (payload["uid"],),
        ).fetchone()
    if not row or not row["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已停用")
    return dict(row)


def require_editor(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前账号为只读权限（viewer），请联系管理员授予编辑权限",
        )
    return user


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="仅管理员（admin）可执行此操作",
        )
    return user
