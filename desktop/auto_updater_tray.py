# -*- coding: utf-8 -*-
"""公司端实时热更新托盘运行器：后台跑 uvicorn，每 30 秒检查远端 Git 新提交并自动热重启。"""
from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PIL import Image
import pystray

DEFAULT_PORT = int(os.environ.get("WORKBENCH_PORT", "8765"))
POLL_SECONDS = int(os.environ.get("WORKBENCH_UPDATE_POLL_SECONDS", "30"))
DATA_DIR = Path(os.environ.get("WORKBENCH_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
UPLOADS_DIR = Path(os.environ.get("WORKBENCH_UPLOADS_DIR", str(ROOT_DIR / "uploads"))).resolve()
LOG_PATH = DATA_DIR / "updater.log"


def log_msg(msg: str) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def find_git_exe() -> str:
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


def find_python_exe() -> str:
    venv_py = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
    if venv_py.exists():
        return str(venv_py)
    return sys.executable


def acquire_single_instance() -> bool:
    if sys.platform != "win32":
        return True
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\EndunWorkbenchSingleInstanceV2")
    if ctypes.windll.kernel32.GetLastError() == 183:
        return False
    globals()["_MUTEX_HANDLE"] = mutex
    return True


def find_free_port(start_port: int) -> int:
    for p in range(start_port, start_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start_port


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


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


def file_md5(path: Path) -> str:
    if not path.exists():
        return ""
    return hashlib.md5(path.read_bytes()).hexdigest()


def run_git(git_exe: str, args: list[str], repo_dir: Path | None = None, timeout: int = 20) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    kw: dict = {
        "cwd": str(repo_dir or ROOT_DIR),
        "env": env,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run([git_exe, *args], **kw)


def check_and_pull_update(
    git_exe: str,
    repo_dir: Path | None = None,
    python_exe: str | None = None,
) -> tuple[bool, str]:
    """
    检查 origin 当前分支是否有新提交；若有则 git pull --ff-only。
    返回 (updated, info_text)。绝不触碰 data/ 与 uploads/。
    """
    target_dir = repo_dir or ROOT_DIR
    if not git_exe or not (target_dir / ".git").exists():
        return False, "当前目录未初始化 Git"

    r_rem = run_git(git_exe, ["remote", "get-url", "origin"], repo_dir=target_dir, timeout=5)
    if r_rem.returncode != 0 or not r_rem.stdout.strip():
        return False, "尚未绑定远程仓库 origin"

    r_br = run_git(git_exe, ["rev-parse", "--abbrev-ref", "HEAD"], repo_dir=target_dir, timeout=5)
    branch = r_br.stdout.strip() if r_br.returncode == 0 else "main"
    if not branch or branch == "HEAD":
        branch = "main"

    r_fetch = run_git(git_exe, ["fetch", "origin", branch], repo_dir=target_dir, timeout=30)
    if r_fetch.returncode != 0:
        err = (r_fetch.stderr or r_fetch.stdout).strip()
        log_msg(f"fetch 失败: {err[:200]}")
        return False, f"检查远端失败: {err[:120]}"

    r_local = run_git(git_exe, ["rev-parse", "HEAD"], repo_dir=target_dir, timeout=5)
    r_remote = run_git(git_exe, ["rev-parse", f"origin/{branch}"], repo_dir=target_dir, timeout=5)
    if r_local.returncode != 0 or r_remote.returncode != 0:
        return False, "获取提交版本失败"

    local_sha = r_local.stdout.strip()
    remote_sha = r_remote.stdout.strip()
    if local_sha == remote_sha:
        return False, f"已是最新版本 ({local_sha[:7]})"

    req_path = target_dir / "requirements.txt"
    old_req_md5 = file_md5(req_path)

    r_pull = run_git(git_exe, ["pull", "--ff-only", "origin", branch], repo_dir=target_dir, timeout=45)
    if r_pull.returncode != 0:
        err = (r_pull.stderr or r_pull.stdout).strip()
        log_msg(f"pull 失败: {err[:200]}")
        return False, f"自动拉取失败（可能存在本地冲突）: {err[:120]}"

    new_req_md5 = file_md5(req_path)
    if new_req_md5 and new_req_md5 != old_req_md5 and python_exe:
        log_msg("检测到 requirements.txt 变更，自动安装新依赖...")
        kw: dict = {"cwd": str(target_dir), "capture_output": True, "timeout": 180}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run([python_exe, "-m", "pip", "install", "-r", str(req_path)], **kw)

    short_sha = remote_sha[:7]
    r_msg = run_git(git_exe, ["log", "-1", "--format=%s"], repo_dir=target_dir, timeout=5)
    commit_msg = r_msg.stdout.strip() if r_msg.returncode == 0 else ""
    log_msg(f"已自动更新至 {short_sha}: {commit_msg}")
    return True, f"已更新至 {short_sha}（{commit_msg}）"


def load_tray_image() -> Image.Image:
    ico = ROOT_DIR / "desktop" / "icon.ico"
    if ico.exists():
        return Image.open(ico)
    return Image.new("RGBA", (64, 64), (26, 86, 219, 255))


class WorkbenchRunner:
    def __init__(self, port: int) -> None:
        self.port = port
        self.py_exe = find_python_exe()
        self.git_exe = find_git_exe()
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.tray: pystray.Icon | None = None

    def start_server(self) -> None:
        with self.lock:
            self._stop_server_locked()
            env = os.environ.copy()
            env["WORKBENCH_DATA_DIR"] = str(DATA_DIR)
            env["WORKBENCH_UPLOADS_DIR"] = str(UPLOADS_DIR)
            env["WORKBENCH_PORT"] = str(self.port)
            kw: dict = {
                "cwd": str(ROOT_DIR),
                "env": env,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if sys.platform == "win32":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self.proc = subprocess.Popen(
                [self.py_exe, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", str(self.port)],
                **kw,
            )
            log_msg(f"已启动 uvicorn 服务 PID={self.proc.pid}, port={self.port}")

        deadline = time.time() + 15.0
        while time.time() < deadline and not self.stop_event.is_set():
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=1.0) as r:
                    if r.status == 200:
                        return
            except Exception:
                time.sleep(0.3)

    def _stop_server_locked(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None

    def stop_server(self) -> None:
        with self.lock:
            self._stop_server_locked()

    def do_update_cycle(self, notify_if_unchanged: bool = False) -> None:
        with self.lock:
            updated, msg = check_and_pull_update(self.git_exe, ROOT_DIR, self.py_exe)
        if updated:
            self.start_server()
            if self.tray:
                try:
                    self.tray.notify(msg, "恩顿采购跟单工作台 · 自动更新完成")
                except Exception:
                    pass
        elif notify_if_unchanged and self.tray:
            try:
                self.tray.notify(msg, "恩顿采购跟单工作台")
            except Exception:
                pass

    def poll_loop(self) -> None:
        while not self.stop_event.wait(POLL_SECONDS):
            try:
                # 守护崩溃拉起
                if self.proc is not None and self.proc.poll() is not None:
                    log_msg("检测到后端服务意外退出，正在自动拉起...")
                    self.start_server()
                self.do_update_cycle(notify_if_unchanged=False)
            except Exception as exc:
                log_msg(f"轮询异常: {exc}")


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    headless = os.environ.get("WORKBENCH_HEADLESS") == "1"

    if not acquire_single_instance():
        if not headless:
            webbrowser.open(f"http://127.0.0.1:{DEFAULT_PORT}")
        return

    port = find_free_port(DEFAULT_PORT)
    runner = WorkbenchRunner(port)
    runner.start_server()

    if not headless:
        webbrowser.open(f"http://127.0.0.1:{port}")

    t_poll = threading.Thread(target=runner.poll_loop, daemon=True)
    t_poll.start()

    def on_open(_icon, _item):
        webbrowser.open(f"http://127.0.0.1:{port}")

    def on_check_update(_icon, _item):
        threading.Thread(target=lambda: runner.do_update_cycle(notify_if_unchanged=True), daemon=True).start()

    def on_copy_lan(icon, _item):
        url = f"http://{get_lan_ip()}:{port}"
        copy_to_clipboard(url)
        try:
            icon.notify(f"已复制访问地址：{url}", "恩顿采购跟单工作台")
        except Exception:
            pass

    def on_open_folder(_icon, _item):
        if sys.platform == "win32":
            os.startfile(str(ROOT_DIR))

    def on_exit(icon, _item):
        runner.stop_event.set()
        runner.stop_server()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("打开工作台", on_open, default=True),
        pystray.MenuItem("立即检查并更新版本", on_check_update),
        pystray.MenuItem("复制局域网/手机访问地址", on_copy_lan),
        pystray.MenuItem("打开工作台与数据目录", on_open_folder),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出工作台", on_exit),
    )
    tray = pystray.Icon("endun_workbench_updater", load_tray_image(), "恩顿采购跟单工作台（自动热更新）", menu)
    runner.tray = tray
    tray.run()


if __name__ == "__main__":
    main()
