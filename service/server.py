"""HTTP around service.calls. It listens on this computer only and answers only the window that has the key.

POST /api/<name>   JSON in, JSON out: one function of service.calls
POST /upload       a file for import, read and previewed (nothing is saved)
POST /database     an existing ANVAYA database, copied into this app
GET  /file/<name>  a download
GET  /             the interface (desktop/dist)
"""
from __future__ import annotations

import hmac
import json
import logging
import logging.handlers
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from database import db
from service import calls

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "desktop" / "dist"
log = logging.getLogger("anvaya")
KNOWN = (ValueError, db.OffsetValidationError, db.DuplicateDocumentError, sqlite3.IntegrityError)


def set_up_log() -> None:
    handler = logging.handlers.RotatingFileHandler(Path(db.DB_PATH).parent / "anvaya.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


# ---------------------------------------------------------------- the pages not rebuilt yet
class OldPages:
    """Streamlit with the remaining pages, started when the first of them is opened."""

    def __init__(self):
        self.lock, self.process, self.port = threading.Lock(), None, None

    def address(self) -> str:
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self._start()
            return f"http://127.0.0.1:{self.port}"

    def _start(self) -> None:
        from service.ports import free_port
        self.port = free_port()
        env = os.environ | {"ANVAYA_HOME": str(Path(db.DB_PATH).parent), "ANVAYA_DESKTOP": "1", "PYTHONUTF8": "1"}
        flags = {"creationflags": 0x08000000} if sys.platform == "win32" else {}          # no console window
        out = open(Path(db.DB_PATH).parent / "anvaya_pages.log", "w", encoding="utf-8")
        # stdin stays open as long as this program lives; the child stops when it closes
        self.process = subprocess.Popen([sys.executable, "-m", "service.old_pages", str(self.port)], cwd=ROOT, env=env,
                                        stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT, **flags)
        for _ in range(240):
            if self.process.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/_stcore/health", timeout=1) as r:
                    if r.status == 200:
                        return
            except OSError:
                time.sleep(0.25)
        self.stop()
        raise ValueError("This page could not be started. The file anvaya_pages.log in the data folder says why.")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None


old_pages = OldPages()


# ---------------------------------------------------------------- requests
def _error(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


async def _guarded(fn, *args, **kwargs) -> Response:
    try:
        return JSONResponse({"data": await run_in_threadpool(fn, *args, **kwargs)})
    except KNOWN as exc:
        return _error(str(exc))
    except TypeError as exc:
        log.exception("bad call")
        return _error(f"Bad request: {exc}")
    except Exception as exc:
        log.exception("failed: %s", getattr(fn, "__name__", fn))
        return _error(f"Something went wrong ({type(exc).__name__}). Details are in anvaya.log in the data folder.", 500)


async def api(request: Request) -> Response:
    fn = calls.REGISTRY.get(request.path_params["name"])
    if fn is None:
        return _error("Unknown call.", 404)
    try:
        args = json.loads(await request.body() or b"{}")
        if not isinstance(args, dict):
            raise ValueError
    except ValueError:
        return _error("Bad request.")
    return await _guarded(fn, **args)


async def upload(request: Request) -> Response:
    from modules import doc_import
    limit, data = doc_import.MAX_BYTES, bytearray()
    async for part in request.stream():
        data += part
        if len(data) > limit:
            return _error(f"The file is larger than {limit // (1024 * 1024)} MB.")
    q = request.query_params
    return await _guarded(calls.preview_import, bytes(data), q.get("name", ""), q.get("pages") == "1")


async def bring_database(request: Request) -> Response:
    folder = Path(db.DB_PATH).parent
    handle, name = tempfile.mkstemp(dir=folder, suffix=".incoming")
    try:
        with os.fdopen(handle, "wb") as f:
            async for part in request.stream():
                f.write(part)
        await run_in_threadpool(old_pages.stop)
        return await _guarded(calls.replace_database, Path(name))
    finally:
        for p in (name, name + "-wal", name + "-shm"):
            Path(p).unlink(missing_ok=True)


async def download(request: Request) -> Response:
    fn = calls.DOWNLOADS.get(request.path_params["name"])
    if fn is None:
        return _error("Unknown file.", 404)
    try:
        data, filename, mime = await run_in_threadpool(fn, json.loads(request.query_params.get("q") or "{}"))
    except KNOWN as exc:
        return _error(str(exc))
    return Response(data, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


async def page_address(request: Request) -> Response:
    return await _guarded(old_pages.address)


async def index(request: Request) -> Response:
    if not (DIST / "index.html").is_file():
        return Response("The interface has not been built. Run: npm ci && npm run build, in the folder desktop.", 503)
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-store"})


class Gate:
    """Only this computer, only by this name, only with the key. A web page open in a browser on the same
    computer has neither the key nor a way to send the header that every change needs."""

    def __init__(self, app, key: str, port: int):
        self.app, self.key, self.hosts = app, key, {f"127.0.0.1:{port}", f"localhost:{port}"}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        response = None
        given = request.query_params.get("key") if request.url.path == "/" else None
        if request.headers.get("host") not in self.hosts:
            response = _error("Not allowed.", 403)
        elif given and hmac.compare_digest(given.encode(), self.key.encode()):
            response = RedirectResponse("/", status_code=303)
            response.set_cookie("anvaya", self.key, httponly=True, samesite="strict")
        elif not hmac.compare_digest(request.cookies.get("anvaya", "").encode(), self.key.encode()):
            response = _error("Open ANVAYA from its own window.", 403)
        elif request.method == "POST" and request.headers.get("x-anvaya") != "1":
            response = _error("Not allowed.", 403)
        await (response or self.app)(scope, receive, send)


def create(port: int, key: str | None = None):
    key = key or secrets.token_urlsafe(32)
    routes = [Route("/", index), Route("/api/{name}", api, methods=["POST"]), Route("/upload", upload, methods=["POST"]), Route("/database", bring_database, methods=["POST"]),
              Route("/file/{name}", download), Route("/pages", page_address, methods=["POST"]), Mount("/static", StaticFiles(directory=ROOT / "static"))]
    if (DIST / "assets").is_dir():
        routes.append(Mount("/assets", StaticFiles(directory=DIST / "assets")))
    return Gate(Starlette(routes=routes), key, port), key
