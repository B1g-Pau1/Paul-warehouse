# -*- coding: utf-8 -*-
"""Windows 桌面版托盘启动器：支持本机运行模式与连接公司 NAS 远程模式一键切换。"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

# PyInstaller --windowed 模式下 sys.stdout/stderr 为 None，必须兜底以免 uvicorn/logging 报错
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# 确保项目根目录在 sys.path 中（源码调试时）
if not getattr(sys, "frozen", False):
    ROOT_DIR = Path(__file__).resolve().parent.parent
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))

from PIL import Image
import pystray
import uvicorn

from app.config import APP_HOME, DEFAULT_PORT, RESOURCE_ROOT, ensure_dirs
from app.main import app as fastapi_app

CONFIG_FILE = APP_HOME / "desktop_config.json"


def load_desktop_cfg() -> dict:
    default = {"mode": "local", "port": DEFAULT_PORT, "remote_url": ""}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                default.update(data)
        except Exception:
            pass
    return default


def save_desktop_cfg(cfg: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def find_free_port(start_port: int) -> int:
    for p in range(start_port, start_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start_port


def acquire_single_instance() -> bool:
    if sys.platform != "win32":
        return True
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\EndunWorkbenchSingleInstanceV2")
    last_err = ctypes.windll.kernel32.GetLastError()
    # ERROR_ALREADY_EXISTS = 183
    if last_err == 183:
        return False
    globals()["_MUTEX_HANDLE"] = mutex
    return True


def copy_to_clipboard(text: str) -> None:
    try:
        import tkinter as tk

        r = tk.Tk()
        r.withdraw()
        r.clipboard_clear()
        r.clipboard_append(text)
        r.update()
        r.destroy()
    except Exception:
        pass


def load_tray_image() -> Image.Image:
    for p in (
        RESOURCE_ROOT / "desktop" / "icon.ico",
        APP_HOME / "desktop" / "icon.ico",
    ):
        if p.exists():
            return Image.open(p)
    return Image.new("RGBA", (64, 64), (26, 86, 219, 255))


def main() -> None:
    ensure_dirs()
    cfg = load_desktop_cfg()
    headless = os.environ.get("WORKBENCH_HEADLESS") == "1"

    if not acquire_single_instance():
        target = cfg.get("remote_url") if cfg.get("mode") == "remote" and cfg.get("remote_url") else f"http://127.0.0.1:{cfg.get('port', DEFAULT_PORT)}"
        if not headless:
            webbrowser.open(target)
        return

    server_holder: dict[str, uvicorn.Server | None] = {"srv": None}
    active_port = find_free_port(int(cfg.get("port") or DEFAULT_PORT))

    def current_target_url() -> str:
        c = load_desktop_cfg()
        if c.get("mode") == "remote" and c.get("remote_url"):
            return str(c["remote_url"]).rstrip("/")
        return f"http://127.0.0.1:{active_port}"

    def start_local_server() -> None:
        if server_holder["srv"] is not None:
            return
        uv_cfg = uvicorn.Config(
            fastapi_app,
            host="0.0.0.0",
            port=active_port,
            log_level="warning",
            access_log=False,
            log_config=None,
        )
        srv = uvicorn.Server(uv_cfg)
        server_holder["srv"] = srv

        def _run():
            srv.run()

        t = threading.Thread(target=_run, daemon=True)
        t.start()

        # 等待健康检查就绪
        deadline = time.time() + 12.0
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{active_port}/api/health", timeout=1.0) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.25)

    if cfg.get("mode", "local") == "local":
        start_local_server()

    if not headless:
        webbrowser.open(current_target_url())

    def on_open(icon, _item):
        webbrowser.open(current_target_url())

    def on_copy_lan(icon, _item):
        c = load_desktop_cfg()
        url = (
            str(c["remote_url"]).rstrip("/")
            if c.get("mode") == "remote" and c.get("remote_url")
            else f"http://{get_lan_ip()}:{active_port}"
        )
        copy_to_clipboard(url)
        try:
            icon.notify(f"已复制访问地址：{url}", "恩顿采购跟单工作台")
        except Exception:
            pass

    def on_switch_mode(icon, _item):
        try:
            import tkinter as tk
            from tkinter import simpledialog

            root = tk.Tk()
            root.withdraw()
            c = load_desktop_cfg()
            cur_remote = c.get("remote_url", "")
            ans = simpledialog.askstring(
                "切换运行模式",
                "请输入公司 NAS/公网工作台地址（如 http://100.x.x.x:8765）；\n留空则切回【本机运行模式】：",
                initialvalue=cur_remote,
                parent=root,
            )
            root.destroy()
            if ans is None:
                return
            ans = ans.strip()
            if ans:
                if not ans.startswith(("http://", "https://")):
                    ans = "http://" + ans
                c["mode"] = "remote"
                c["remote_url"] = ans.rstrip("/")
                save_desktop_cfg(c)
                webbrowser.open(c["remote_url"])
            else:
                c["mode"] = "local"
                save_desktop_cfg(c)
                start_local_server()
                webbrowser.open(f"http://127.0.0.1:{active_port}")
        except Exception:
            pass

    def on_open_folder(_icon, _item):
        if sys.platform == "win32":
            os.startfile(str(APP_HOME))

    def on_exit(icon, _item):
        srv = server_holder.get("srv")
        if srv is not None:
            srv.should_exit = True
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("打开工作台", on_open, default=True),
        pystray.MenuItem("复制局域网/手机访问地址", on_copy_lan),
        pystray.MenuItem("切换本机 / 公司 NAS 模式", on_switch_mode),
        pystray.MenuItem("打开数据与留底文件夹", on_open_folder),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出工作台", on_exit),
    )
    tray = pystray.Icon("endun_workbench", load_tray_image(), "恩顿采购跟单工作台", menu)
    tray.run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            err_log = APP_HOME / "launcher_error.log"
            err_log.write_text(traceback.format_exc(), encoding="utf-8")
        except Exception:
            pass
        raise
