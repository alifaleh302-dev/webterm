#!/usr/bin/env python3
"""webterm — a browser terminal and control panel for this container."""

from __future__ import annotations

import asyncio
import datetime as dt
import errno
import fcntl
import functools
import getpass
import hmac
import json
import os
import pty
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path
from typing import Any

import psutil
import websockets
from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

HOST = os.environ.get("WEBTERM_HOST", "0.0.0.0")
PORT = int(os.environ.get("WEBTERM_PORT", "12000"))
PASSWORD = os.environ.get("WEBTERM_PASSWORD", "")
TMUX = shutil.which("tmux")
SOCKET = os.environ.get("WEBTERM_TMUX_SOCKET", "webterm")
DEFAULT_CWD = os.environ.get("WEBTERM_CWD", "/workspace")
SHELL_RC = BASE_DIR / "shellrc"
ZSH_DIR = BASE_DIR / "shellrc.d"
BASH = shutil.which("bash") or "/bin/sh"
ZSH = shutil.which("zsh")
USE_RC = SHELL_RC.is_file()

SHELLS: dict[str, str] = {"bash": BASH}
if ZSH:
    SHELLS["zsh"] = ZSH
DEFAULT_SHELL = os.environ.get("WEBTERM_SHELL", "")
if DEFAULT_SHELL not in SHELLS:
    DEFAULT_SHELL = "zsh" if ZSH else "bash"
SHELL = SHELLS[DEFAULT_SHELL]


def shell_argv(name: str) -> list[str]:
    """Command that starts an interactive shell with a clean, quiet prompt."""
    if name == "zsh" and ZSH:
        # ZDOTDIR is injected per session, so zsh never reads the user's rc files
        return [ZSH, "-d", "-i"]
    if USE_RC:
        return [BASH, "--rcfile", str(SHELL_RC), "-i"]
    return [BASH, "-l"]

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")

app = FastAPI(title="webterm", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=512)


def cached(ttl: float):
    """Tiny TTL cache for the polling endpoints."""
    def decorator(func):
        state: dict[str, Any] = {"at": 0.0, "value": None}

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            now = time.time()
            if state["value"] is not None and now - state["at"] < ttl:
                return state["value"]
            state["value"] = func(*args, **kwargs)
            state["at"] = now
            return state["value"]

        return wrapper
    return decorator


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def run(cmd: list[str], timeout: float = 15) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI
        return 1, "", str(exc)


def check_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise HTTPException(400, "اسم جلسة غير صالح")
    return name


def authed(scope) -> bool:
    if not PASSWORD:
        return True
    cookie = scope.cookies.get("webterm_auth")
    if cookie and hmac.compare_digest(cookie, PASSWORD):
        return True
    header = scope.headers.get("authorization", "")
    return header.startswith("Bearer ") and hmac.compare_digest(header[7:], PASSWORD)


@app.middleware("http")
async def auth_guard(request: Request, call_next):
    if not PASSWORD:
        return await call_next(request)
    path = request.url.path
    if path.startswith("/static") or path in ("/login", "/favicon.ico", "/health"):
        return await call_next(request)
    if authed(request):
        return await call_next(request)
    if path.startswith("/api"):
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    return RedirectResponse("/login")


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=2592000"
    elif path == "/":
        response.headers["Cache-Control"] = "no-cache"
    return response


LOGIN_HTML = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>webterm — دخول</title>
<style>
body{margin:0;height:100vh;display:grid;place-items:center;background:#0b0f16;
font-family:system-ui,sans-serif;color:#e6edf7}
form{background:#121826;padding:32px;border-radius:16px;border:1px solid #22304a;
display:flex;flex-direction:column;gap:14px;min-width:300px;box-shadow:0 20px 60px #0008}
h1{margin:0 0 6px;font-size:19px;font-weight:600}
input{padding:12px;border-radius:10px;border:1px solid #22304a;background:#0b0f16;color:#fff;font-size:15px}
button{padding:12px;border:0;border-radius:10px;background:linear-gradient(135deg,#4f7cff,#22d3ee);
color:#06101f;font-weight:700;font-size:15px;cursor:pointer}
p{margin:0;color:#f87171;font-size:13px;height:16px}
</style></head><body>
<form method="post" action="/login">
<h1>webterm</h1>
<p>{error}</p>
<input type="password" name="password" placeholder="كلمة المرور" autofocus>
<button type="submit">دخول</button>
</form></body></html>"""


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return LOGIN_HTML.replace("{error}", "")


@app.post("/login")
def login_submit(password: str = Form("")):
    if hmac.compare_digest(password, PASSWORD):
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie("webterm_auth", PASSWORD, httponly=True, samesite="lax", max_age=30 * 86400)
        return resp
    return HTMLResponse(LOGIN_HTML.replace("{error}", "كلمة المرور غير صحيحة"), status_code=401)


# --------------------------------------------------------------------------- #
# tmux session management
# --------------------------------------------------------------------------- #
def tmux(*args: str, timeout: float = 15) -> tuple[int, str, str]:
    return run([TMUX, "-L", SOCKET, *args], timeout=timeout)


def tmux_sessions() -> list[dict[str, Any]]:
    if not TMUX:
        return []
    rc, out, _ = tmux(
        "list-sessions", "-F",
        "#{session_name}|#{session_created}|#{session_windows}|#{session_attached}|#{session_activity}",
    )
    if rc != 0:
        return []
    sessions = []
    for line in out.splitlines():
        parts = line.rsplit("|", 4)
        if len(parts) < 5:
            continue
        sessions.append({
            "name": parts[0],
            "created": int(parts[1] or 0),
            "windows": int(parts[2] or 1),
            "attached": int(parts[3] or 0),
            "activity": int(parts[4] or 0),
        })
    sessions.sort(key=lambda s: s["created"])
    return sessions


def tmux_configure() -> None:
    if not TMUX:
        return
    settings = [
        ("history-limit", "100000"),
        ("window-size", "latest"),
        ("aggressive-resize", "on"),
        ("default-terminal", "screen-256color"),
        ("default-shell", SHELL),
        ("status", "off"),
        ("mouse", "on"),
        ("mode-keys", "vi"),
        ("escape-time", "10"),
        ("base-index", "0"),
    ]
    args: list[str] = []
    for key, value in settings:
        args += ["set-option", "-g", key, value, ";"]
    args += ["set-option", "-g", "default-command",
             shlex.join(shell_argv(DEFAULT_SHELL)), ";"]
    args = args[:-1]
    tmux(*args)


def tmux_create(
    name: str, cwd: str, cols: int = 120, rows: int = 32, shell: str | None = None
) -> None:
    shell = shell if shell in SHELLS else DEFAULT_SHELL
    extra = ["-e", "PROMPT_COMMAND=", "-e", "PS1=", "-e", "PS2="]
    if shell == "zsh":
        extra += ["-e", f"ZDOTDIR={ZSH_DIR}"]
    rc, out, err = tmux(
        "new-session", "-d", "-s", name, "-c", cwd, "-x", str(cols), "-y", str(rows),
        *extra, *shell_argv(shell),
    )
    if rc != 0:
        msg = (err or out).strip()
        if "duplicate session" not in msg:
            raise HTTPException(400, msg or "تعذّر إنشاء الجلسة")
    tmux_configure()


class TermSession:
    """A pty that hosts either a tmux client (persistent) or a plain shell."""

    def __init__(
        self, name: str, cols: int, rows: int, cwd: str, shell: str | None = None
    ) -> None:
        shell = shell if shell in SHELLS else DEFAULT_SHELL
        self.name = name
        self.closed = False
        self.master_fd, slave_fd = pty.openpty()

        env = os.environ.copy()
        for noisy in ("PROMPT_COMMAND", "PS1", "PS2"):
            env.pop(noisy, None)
        env.update({
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
            "TERM_PROGRAM": "webterm",
            "WEBTERM_TITLE": name,
            "LANG": env.get("LANG") or "C.UTF-8",
        })

        extra: dict[str, Any] = {}
        if TMUX:
            tmux_create(name, cwd, cols, rows, shell)
            cmd = [TMUX, "-L", SOCKET, "attach-session", "-t", name]
        else:
            cmd = shell_argv(shell)
            extra["cwd"] = cwd
            if shell == "zsh":
                env["ZDOTDIR"] = str(ZSH_DIR)

        self.proc = subprocess.Popen(
            cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            env=env,
            start_new_session=True,
            close_fds=True,
            **extra,
        )
        os.close(slave_fd)
        self.resize(cols, rows)

    def resize(self, cols: int, rows: int) -> None:
        cols = max(2, min(int(cols), 1000))
        rows = max(2, min(int(rows), 500))
        try:
            fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ,
                        struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def write(self, data: bytes) -> None:
        try:
            os.write(self.master_fd, data)
        except OSError:
            pass

    def read(self, size: int = 65536) -> bytes:
        try:
            return os.read(self.master_fd, size)
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                return b""
            raise

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        try:
            os.close(self.master_fd)
        except OSError:
            pass


def pump(term: TermSession, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue) -> None:
    while True:
        data = term.read()
        if not data:
            break
        loop.call_soon_threadsafe(queue.put_nowait, data)
    loop.call_soon_threadsafe(queue.put_nowait, None)


# --------------------------------------------------------------------------- #
# terminal websocket
# --------------------------------------------------------------------------- #
@app.websocket("/ws/term")
async def ws_term(ws: WebSocket) -> None:
    if not authed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()

    params = ws.query_params
    try:
        name = check_name(params.get("session") or "main")
    except HTTPException:
        await ws.send_json({"t": "error", "m": "اسم جلسة غير صالح"})
        await ws.close()
        return

    cols = int(params.get("cols") or 80)
    rows = int(params.get("rows") or 24)
    cwd = params.get("cwd") or DEFAULT_CWD
    shell = params.get("shell")

    term = TermSession(name, cols, rows, cwd, shell)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    threading.Thread(target=pump, args=(term, loop, queue), daemon=True).start()
    await ws.send_json({"t": "ready", "session": name, "tmux": bool(TMUX)})

    async def sender() -> None:
        while True:
            chunk = await queue.get()
            if chunk is None:
                break
            # coalesce bursts so a chatty command costs one frame, not dozens
            buf = bytearray(chunk)
            while len(buf) < 262144:
                try:
                    nxt = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if nxt is None:
                    queue.put_nowait(None)
                    break
                buf += nxt
            await ws.send_bytes(bytes(buf))
        try:
            await ws.send_json({"t": "exit"})
        except Exception:
            pass

    sender_task = asyncio.create_task(sender())
    try:
        while True:
            message = await ws.receive_text()
            try:
                payload = json.loads(message)
            except json.JSONDecodeError:
                continue
            kind = payload.get("t")
            if kind == "i":
                term.write(str(payload.get("d", "")).encode())
            elif kind == "r":
                term.resize(payload.get("c", 80), payload.get("r", 24))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        sender_task.cancel()
        term.close()


# --------------------------------------------------------------------------- #
# session API
# --------------------------------------------------------------------------- #
@app.get("/api/sessions")
def api_sessions() -> dict[str, Any]:
    sessions = tmux_sessions()
    if not TMUX:
        sessions = [{"name": "main", "created": int(time.time()), "windows": 1,
                     "attached": 0, "activity": int(time.time())}]
    return {"sessions": sessions, "tmux": bool(TMUX), "default_cwd": DEFAULT_CWD}


@app.post("/api/sessions")
async def api_session_create(request: Request) -> dict[str, Any]:
    body = await request.json()
    name = check_name((body.get("name") or "").strip())
    cwd = body.get("cwd") or DEFAULT_CWD
    if not Path(cwd).is_dir():
        cwd = DEFAULT_CWD
    if not TMUX:
        raise HTTPException(400, "tmux غير متوفّر")
    shell = body.get("shell")
    if shell not in SHELLS:
        shell = DEFAULT_SHELL
    tmux_create(name, cwd, shell=shell)
    return {"ok": True, "session": name, "shell": shell}


@app.delete("/api/sessions/{name}")
def api_session_kill(name: str) -> dict[str, Any]:
    check_name(name)
    if not TMUX:
        raise HTTPException(400, "tmux غير متوفّر")
    rc, out, err = tmux("kill-session", "-t", name)
    if rc != 0:
        raise HTTPException(400, (err or out).strip() or "تعذّر إغلاق الجلسة")
    return {"ok": True}


# --------------------------------------------------------------------------- #
# system API
# --------------------------------------------------------------------------- #
def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


_proc_cache: dict[str, Any] = {"value": None, "at": 0.0, "limit": 0}
_metrics_cache: dict[str, Any] = {"value": None, "at": 0.0}


@app.get("/api/metrics")
def api_metrics() -> dict[str, Any]:
    """Lightweight snapshot for the sidebar; avoids the disk scan."""
    now = time.time()
    if _metrics_cache["value"] is not None and now - _metrics_cache["at"] < 2:
        return _metrics_cache["value"]
    vm = psutil.virtual_memory()
    usage = psutil.disk_usage("/")
    data = {
        "cpu": psutil.cpu_percent(interval=None),
        "mem": vm.percent,
        "disk": usage.percent,
        "uptime": int(time.time() - psutil.boot_time()),
        "mem_used": vm.used,
        "mem_total": vm.total,
    }
    _metrics_cache.update(value=data, at=now)
    return data


@app.get("/api/system")
@cached(2.0)
def api_system() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    disks = []
    by_device: dict[str, dict[str, Any]] = {}
    skip_types = {
        "proc", "sysfs", "cgroup", "cgroup2", "tmpfs", "devtmpfs", "devpts",
        "mqueue", "fusectl", "securityfs", "debugfs", "tracefs", "pstore", "bpf",
        "configfs", "autofs", "binfmt_misc", "nsfs", "fuse.sysboxfs",
    }
    skip_prefix = (
        "/proc", "/sys", "/dev", "/run", "/var/lib/kubelet", "/var/lib/k0s",
        "/var/lib/buildkit", "/var/lib/containerd", "/var/lib/docker",
        "/var/lib/rancher", "/usr/src", "/usr/lib/modules", "/etc/hosts",
        "/etc/hostname", "/etc/resolv.conf",
    )
    for part in psutil.disk_partitions(all=True):
        if part.fstype in skip_types or part.mountpoint.startswith(skip_prefix):
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        if not usage.total:
            continue
        entry = {
            "mount": part.mountpoint,
            "fs": part.fstype,
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": usage.percent,
        }
        current = by_device.get(part.device)
        if current is None or part.mountpoint == "/" or len(part.mountpoint) < len(current["mount"]):
            by_device[part.device] = entry
    disks = sorted(by_device.values(), key=lambda d: (d["mount"] != "/", len(d["mount"])))
    net = psutil.net_io_counters()
    boot = psutil.boot_time()
    return {
        "host": {
            "hostname": os.uname().nodename,
            "platform": f"{os.uname().sysname} {os.uname().release}",
            "python": sys.version.split()[0],
            "user": getpass.getuser(),
        },
        "cpu": {
            "percent": psutil.cpu_percent(interval=None),
            "cores": psutil.cpu_percent(interval=None, percpu=True),
            "count": psutil.cpu_count(),
            "load": list(os.getloadavg()) if hasattr(os, "getloadavg") else [0, 0, 0],
            "freq": (psutil.cpu_freq().current if psutil.cpu_freq() else None),
        },
        "memory": {
            "total": vm.total, "used": vm.used, "available": vm.available,
            "percent": vm.percent,
        },
        "swap": {"total": sm.total, "used": sm.used, "percent": sm.percent},
        "disks": disks,
        "net": {"sent": net.bytes_sent, "recv": net.bytes_recv},
        "uptime": int(time.time() - boot),
        "boot_time": dt.datetime.fromtimestamp(boot).isoformat(timespec="seconds"),
        "processes": len(psutil.pids()),
    }


@app.get("/api/processes")
def api_processes(limit: int = 60) -> dict[str, Any]:
    now = time.time()
    if _proc_cache["value"] and now - _proc_cache["at"] < 2 and _proc_cache["limit"] == limit:
        return _proc_cache["value"]
    rc, out, err = run([
        "ps", "-eo", "pid=,ppid=,user=,pcpu=,pmem=,rss=,stat=,etime=,args=",
        "--sort=-pcpu",
    ])
    if rc != 0:
        raise HTTPException(500, err.strip() or "تعذّر قراءة العمليات")
    procs = []
    for line in out.splitlines()[:limit]:
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        pid, ppid, user, cpu, mem, rss, stat, etime, args = parts
        procs.append({
            "pid": int(pid), "ppid": int(ppid), "user": user,
            "cpu": float(cpu), "mem": float(mem),
            "rss": int(rss) * 1024, "stat": stat, "etime": etime,
            "args": args.strip(),
        })
    result = {"processes": procs}
    _proc_cache.update(value=result, at=time.time(), limit=limit)
    return result


@app.post("/api/processes/{pid}/signal")
async def api_process_signal(pid: int, request: Request) -> dict[str, Any]:
    body = await request.json() if await request.body() else {}
    sig_name = (body.get("signal") or "TERM").upper()
    mapping = {"TERM": signal.SIGTERM, "KILL": signal.SIGKILL, "INT": signal.SIGINT,
               "HUP": signal.SIGHUP, "STOP": signal.SIGSTOP, "CONT": signal.SIGCONT}
    if sig_name not in mapping:
        raise HTTPException(400, "إشارة غير مدعومة")
    if pid in (0, 1, os.getpid()):
        raise HTTPException(400, "PID محمي")
    try:
        os.kill(pid, mapping[sig_name])
    except ProcessLookupError:
        raise HTTPException(404, "العملية غير موجودة")
    except PermissionError:
        raise HTTPException(403, "لا توجد صلاحية")
    return {"ok": True}


# --------------------------------------------------------------------------- #
# filesystem API
# --------------------------------------------------------------------------- #
def safe_path(raw: str | None, must_exist: bool = True) -> Path:
    if not raw:
        raise HTTPException(400, "مسار مفقود")
    path = Path(os.path.expanduser(raw)).resolve()
    if must_exist and not path.exists():
        raise HTTPException(404, "المسار غير موجود")
    return path


@app.get("/api/fs/list")
def api_fs_list(path: str = Query(DEFAULT_CWD)) -> dict[str, Any]:
    root = safe_path(path)
    if not root.is_dir():
        raise HTTPException(400, "المسار ليس مجلدًا")
    entries = []
    try:
        with os.scandir(root) as it:
            for entry in it:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                is_link = entry.is_symlink()
                is_dir = entry.is_dir(follow_symlinks=False)
                if is_link:
                    try:
                        is_dir = Path(entry.path).is_dir()
                    except OSError:
                        pass
                entries.append({
                    "name": entry.name,
                    "path": entry.path,
                    "dir": is_dir,
                    "link": is_link,
                    "size": st.st_size,
                    "mtime": int(st.st_mtime),
                    "mode": oct(st.st_mode & 0o777)[2:].rjust(3, "0"),
                    "hidden": entry.name.startswith("."),
                })
    except PermissionError:
        raise HTTPException(403, "لا توجد صلاحية للقراءة")
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return {
        "path": str(root),
        "parent": str(root.parent) if root.parent != root else None,
        "entries": entries,
        "home": str(Path.home()),
    }


@app.get("/api/fs/read")
def api_fs_read(path: str, max_bytes: int = 400_000) -> dict[str, Any]:
    target = safe_path(path)
    if not target.is_file():
        raise HTTPException(400, "المسار ليس ملفًا")
    size = target.stat().st_size
    try:
        with open(target, "rb") as fh:
            data = fh.read(max_bytes)
    except PermissionError:
        raise HTTPException(403, "لا توجد صلاحية للقراءة")
    if b"\x00" in data[:8192]:
        return {"binary": True, "size": size, "content": ""}
    return {
        "binary": False,
        "size": size,
        "truncated": size > max_bytes,
        "content": data.decode("utf-8", "replace"),
    }


@app.post("/api/fs/write")
async def api_fs_write(request: Request) -> dict[str, Any]:
    body = await request.json()
    target = safe_path(body.get("path"), must_exist=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body.get("content", ""), encoding="utf-8")
    return {"ok": True, "path": str(target)}


@app.get("/api/fs/download")
def api_fs_download(path: str):
    target = safe_path(path)
    if not target.is_file():
        raise HTTPException(400, "المسار ليس ملفًا")
    # identity keeps the gzip middleware away from large binary downloads
    return FileResponse(
        target, filename=target.name, headers={"Content-Encoding": "identity"}
    )


@app.post("/api/fs/upload")
async def api_fs_upload(
    path: str = Query(...), files: list[UploadFile] = File(...)
) -> dict[str, Any]:
    folder = safe_path(path)
    if not folder.is_dir():
        raise HTTPException(400, "المسار ليس مجلدًا")
    saved = []
    for upload in files:
        name = os.path.basename(upload.filename or "file")
        dest = folder / name
        with open(dest, "wb") as fh:
            while chunk := await upload.read(1 << 20):
                fh.write(chunk)
        saved.append(str(dest))
    return {"ok": True, "saved": saved}


@app.post("/api/fs/mkdir")
async def api_fs_mkdir(request: Request) -> dict[str, Any]:
    body = await request.json()
    target = safe_path(body.get("path"), must_exist=False)
    target.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "path": str(target)}


@app.post("/api/fs/rename")
async def api_fs_rename(request: Request) -> dict[str, Any]:
    body = await request.json()
    src = safe_path(body.get("src"))
    dst = safe_path(body.get("dst"), must_exist=False)
    if dst.exists():
        raise HTTPException(400, "الهدف موجود مسبقًا")
    src.rename(dst)
    return {"ok": True, "path": str(dst)}


@app.post("/api/fs/delete")
async def api_fs_delete(request: Request) -> dict[str, Any]:
    body = await request.json()
    target = safe_path(body.get("path"))
    if str(target) in ("/", str(Path.home())):
        raise HTTPException(400, "مسار محمي")
    try:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
    except PermissionError:
        raise HTTPException(403, "لا توجد صلاحية")
    return {"ok": True}


# --------------------------------------------------------------------------- #
# docker (optional) + app info
# --------------------------------------------------------------------------- #
@app.get("/api/docker")
def api_docker() -> dict[str, Any]:
    docker = shutil.which("docker")
    if not docker:
        return {"available": False, "error": "docker غير مثبّت", "containers": []}
    rc, out, err = run(["docker", "ps", "-a", "--format", "{{json .}}"], timeout=10)
    if rc != 0:
        return {"available": False, "error": (err or out).strip(), "containers": []}
    containers = []
    for line in out.splitlines():
        try:
            containers.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"available": True, "error": None, "containers": containers}


@app.get("/api/info")
def api_info() -> dict[str, Any]:
    return {
        "hostname": os.uname().nodename,
        "cwd": DEFAULT_CWD,
        "tmux": bool(TMUX),
        "password": bool(PASSWORD),
        "shell": DEFAULT_SHELL,
        "shells": list(SHELLS),
        "version": "1.0.0",
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# --------------------------------------------------------------------------- #
# tcp tunnel (byte-transparent, for GUI clients that need a real socket)
# --------------------------------------------------------------------------- #
@app.websocket("/ws/tunnel")
async def ws_tunnel(ws: WebSocket) -> None:
    if not authed(ws):
        await ws.close(code=4401)
        return
    try:
        port = int(ws.query_params.get("port") or 0)
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        await ws.close(code=4400)
        return

    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
    except OSError as exc:
        await ws.accept()
        await ws.send_text(f"connect 127.0.0.1:{port} failed: {exc}")
        await ws.close()
        return
    await ws.accept()

    async def upstream() -> None:
        try:
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                data = msg.get("bytes")
                if data is None:
                    text = msg.get("text")
                    if not text:
                        continue
                    data = text.encode()
                writer.write(data)
                await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    task = asyncio.create_task(upstream())
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            await ws.send_bytes(data)
    except Exception:
        pass
    finally:
        task.cancel()
        writer.close()
        try:
            await ws.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# vnc bridge (noVNC assets are served from /static/novnc, bytes go to websockify)
# --------------------------------------------------------------------------- #
@app.websocket("/ws/vnc")
async def ws_vnc(ws: WebSocket) -> None:
    if not authed(ws):
        await ws.close(code=4401)
        return
    offered = ws.scope.get("subprotocols") or []
    subprotocol = "binary" if "binary" in offered else None
    await ws.accept(subprotocol=subprotocol)

    try:
        upstream = await websockets.connect(
            "ws://127.0.0.1:6080/websockify",
            subprotocols=[subprotocol] if subprotocol else None,
            max_size=None,
        )
    except OSError as exc:
        await ws.send_text(f"vnc unavailable: {exc}")
        await ws.close()
        return

    async def down() -> None:
        try:
            async for message in upstream:
                if isinstance(message, str):
                    await ws.send_text(message)
                else:
                    await ws.send_bytes(message)
        except Exception as exc:
            print(f"[vnc] upstream failed: {exc!r}", flush=True)

    async def up() -> None:
        try:
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                data = msg.get("bytes")
                if data is None:
                    text = msg.get("text")
                    if text is None:
                        continue
                    data = text.encode()
                await upstream.send(data)
        except Exception as exc:
            print(f"[vnc] client failed: {exc!r}", flush=True)

    down_task = asyncio.create_task(down())
    up_task = asyncio.create_task(up())
    try:
        await asyncio.wait({down_task, up_task}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (down_task, up_task):
            task.cancel()
        await upstream.close()
        try:
            await ws.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# virtual desktop: Xvfb + x11vnc + websockify, used to run GUI tools in-browser
# --------------------------------------------------------------------------- #
DISPLAY_NUM = os.environ.get("WEBTERM_DISPLAY", ":99")
VNC_PORT = int(os.environ.get("WEBTERM_VNC_PORT", "5900"))
WS_PORT = int(os.environ.get("WEBTERM_WS_PORT", "6080"))
CLIENT_BIN = Path(os.environ.get("ADAPTIX_CLIENT", "/workspace/AdaptixC2/dist/AdaptixClient"))
DESKTOP_LOG = Path("/tmp/webterm-desktop.log")


def _proc_running(pattern: str) -> bool:
    for proc in psutil.process_iter(["cmdline"]):
        if pattern in " ".join(proc.info["cmdline"] or []):
            return True
    return False


def _client_running() -> bool:
    target = str(CLIENT_BIN)
    for proc in psutil.process_iter(["cmdline"]):
        cmdline = proc.info["cmdline"] or []
        if cmdline and cmdline[0] == target:
            return True
    return False


def _spawn(cmd: list[str], env: dict[str, str] | None = None) -> None:
    with DESKTOP_LOG.open("ab") as log:
        subprocess.Popen(
            cmd,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=env,
        )


def ensure_desktop() -> list[str]:
    started: list[str] = []
    if not _proc_running(f"Xvfb {DISPLAY_NUM}"):
        _spawn(["Xvfb", DISPLAY_NUM, "-screen", "0", "1440x900x24", "-nolisten", "tcp"])
        started.append("xvfb")
        time.sleep(1.2)
    if not _proc_running(f"x11vnc -display {DISPLAY_NUM}"):
        _spawn(["x11vnc", "-display", DISPLAY_NUM, "-rfbport", str(VNC_PORT),
                "-localhost", "-forever", "-shared", "-nopw", "-quiet", "-repeat"])
        started.append("x11vnc")
    if not _proc_running(f"websockify --web"):
        _spawn(["websockify", "--web", "/usr/share/novnc", f"127.0.0.1:{WS_PORT}",
                f"localhost:{VNC_PORT}"])
        started.append("websockify")
    return started


@app.get("/api/desktop/status")
def api_desktop_status() -> dict[str, Any]:
    return {
        "display": DISPLAY_NUM,
        "xvfb": _proc_running(f"Xvfb {DISPLAY_NUM}"),
        "vnc": _proc_running(f"x11vnc -display {DISPLAY_NUM}"),
        "websockify": _proc_running("websockify --web"),
        "wm": _proc_running("matchbox-window-manager"),
        "client": _client_running(),
        "client_path": str(CLIENT_BIN),
        "client_exists": CLIENT_BIN.exists(),
    }


@app.post("/api/desktop/start")
def api_desktop_start() -> dict[str, Any]:
    started = ensure_desktop()
    client_started = False
    if CLIENT_BIN.exists() and not _client_running():
        env = dict(os.environ, DISPLAY=DISPLAY_NUM, QT_QPA_PLATFORM="xcb",
                   LIBGL_ALWAYS_SOFTWARE="1", QT_OPENGL="software")
        _spawn([str(CLIENT_BIN)], env)
        client_started = True
        time.sleep(0.8)
    return {"started": started, "client_started": client_started,
            "status": api_desktop_status()}


# --------------------------------------------------------------------------- #
# static app
# --------------------------------------------------------------------------- #
@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn

    psutil.cpu_percent(interval=None)
    if TMUX:
        tmux_configure()
    print(f"webterm on http://{HOST}:{PORT}", flush=True)
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", ws_ping_interval=25,
                ws_ping_timeout=60)
