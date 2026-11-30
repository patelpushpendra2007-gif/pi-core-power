"""Vercel Python Serverless Function entrypoint."""

from pcp.api.server import create_app

app = create_app()


# --- VERCEL_STATIC_AND_PATH_FIX ---
from pathlib import Path as _VercelPath
from starlette.responses import FileResponse as _VercelFileResponse
from starlette.types import ASGIApp as _ASGIApp, Receive as _Receive, Scope as _Scope, Send as _Send

_VERCEL_WEB_DIR = _VercelPath(__file__).resolve().parent.parent / "web"
_vercel_orig_app = app

class _VercelPathFixMiddleware:
    def __init__(self, inner: _ASGIApp) -> None:
        self.inner = inner

    async def __call__(self, scope: _Scope, receive: _Receive, send: _Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path == "/api/index.py":
                scope = dict(scope, path="/", raw_path=b"/")
            elif path.startswith("/api/index.py/"):
                new_path = path[len("/api/index.py"):]
                scope = dict(scope, path=new_path, raw_path=new_path.encode())
            path = scope.get("path", "")
            if path in ("/", "/index.html") and (_VERCEL_WEB_DIR / "index.html").is_file():
                await _VercelFileResponse(_VERCEL_WEB_DIR / "index.html")(scope, receive, send)
                return
            if path.startswith("/static/"):
                rel = path[len("/static/"):]
                target = (_VERCEL_WEB_DIR / rel).resolve()
                if str(target).startswith(str(_VERCEL_WEB_DIR.resolve())) and target.is_file():
                    await _VercelFileResponse(target)(scope, receive, send)
                    return
        await self.inner(scope, receive, send)

app = _VercelPathFixMiddleware(_vercel_orig_app)
