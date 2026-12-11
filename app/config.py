# -*- coding: utf-8 -*-
"""应用路径与运行时配置。支持源码、PyInstaller .exe 以及 Docker NAS 三种运行形态。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

DEFAULT_APP_TITLE = "恩顿采购跟单工作台"
DEFAULT_PORT = int(os.environ.get("WORKBENCH_PORT", "8765"))


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_app_home() -> Path:
    """持久化可写根目录（exe 模式为 exe 同级目录，源码模式为项目根目录）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_resource_root() -> Path:
    """只读静态资源根目录（exe 模式优先 sys._MEIPASS，源码模式为项目根目录）。"""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parent.parent


APP_HOME = get_app_home()
RESOURCE_ROOT = get_resource_root()
STATIC_DIR = RESOURCE_ROOT / "static"

DATA_DIR = Path(os.environ.get("WORKBENCH_DATA_DIR", str(APP_HOME / "data"))).resolve()
UPLOADS_DIR = Path(os.environ.get("WORKBENCH_UPLOADS_DIR", str(APP_HOME / "uploads"))).resolve()
DB_PATH = DATA_DIR / "workbench.db"

UPLOAD_SUBDIRS = (
    "contracts",
    "packing",
    "order_files",
    "inspections",
    "exhibitions",
    "staging",
)


def ensure_dirs() -> None:
    """确保数据目录与各分类上传目录存在。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    for sub in UPLOAD_SUBDIRS:
        (UPLOADS_DIR / sub).mkdir(parents=True, exist_ok=True)
