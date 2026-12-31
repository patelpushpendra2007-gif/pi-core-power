"""The raw HTTP scalpel for the Web CTF agent.

``http_probe`` is the agent's primary tool for authorized web-CTF labs: it sends one
fully-specified HTTP request to an *in-scope* target and returns the complete raw
response (status line, every header, the body). Most web exploitation is precise
request crafting, so this gives the model full control of method, path, headers,
cookies, body, and redirect handling.

Two safety properties are enforced here in code, not left to the model:

* **Scope.** Every request, and every redirect hop, is checked against the owner's
  authorized host list (:mod:`pcp.core.ctf_scope`). An out-of-scope host is refused
  before any packet leaves. With no scope configured, every call is refused.
* **Owner only.** The tool's category is ``webctf``, which is not in the guest set,
  so a visitor to a hosted deployment can never use the app to send request traffic.

Flag-shaped strings in the raw response are recorded on the active scope so the
harness itself has *seen* any flag before the agent is allowed to report it.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from pcp.core.ctf_scope import current_scope, host_in_scope
from pcp.tools.base import BaseTool, ToolResult

_MAX_BODY_CHARS = 16_000
_MAX_REQUEST_BODY = 64_000
_TIMEOUT_SECONDS = 15.0
_MAX_REDIRECT_HOPS = 5
_ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}


def _render_response(resp: httpx.Response, max_chars: int) -> str:
    status = f"HTTP {resp.status_code} {resp.reason_phrase}".rstrip()
    header_lines = "\n".join(f"{name}: {value}" for name, value in resp.headers.items())
    body = resp.text or ""
    if len(body) > max_chars:
        body = body[:max_chars] + f"\n[... {len(resp.text) - max_chars} more bytes truncated ...]"
    return f"{status}\nURL: {resp.url}\n\n--- Response headers ---\n{header_lines}\n\n--- Response body ---\n{body}"


class HttpProbeTool(BaseTool):
    """Send one raw HTTP request to the authorized in-scope target and return the raw response."""

    name = "http_probe"
    category = "webctf"
    description = (
        "Send a raw HTTP request (any method, custom headers, cookies, body) to the authorized "
        "in-scope CTF lab target and return the full raw response: status, all headers, and body. "
        "Primary tool for web exploitation. Refuses any host outside the owner's authorized scope."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Full URL under the authorized in-scope target."},
            "method": {"type": "string", "default": "GET", "description": "GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS."},
            "headers": {"type": "object", "description": "Request headers as a name/value map.", "default": {}},
            "cookies": {"type": "object", "description": "Cookies as a name/value map.", "default": {}},
            "body": {"type": "string", "description": "Raw request body (for POST/PUT/PATCH).", "default": ""},
            "json_body": {"type": "object", "description": "JSON body; sets Content-Type automatically.", "default": None},
            "follow_redirects": {"type": "boolean", "default": False, "description": "Follow redirects (each hop is scope-checked)."},
            "max_chars": {"type": "integer", "default": _MAX_BODY_CHARS, "description": "Truncate the body to this many characters."},
        },
        "required": ["url"],
    }

    async def execute(
        self,
        url: str = "",
        method: str = "GET",
        headers: dict[str, Any] | None = None,
        cookies: dict[str, Any] | None = None,
        body: str = "",
        json_body: Any = None,
        follow_redirects: bool = False,
        max_chars: int | None = None,
        **_: Any,
    ) -> ToolResult:
        scope = current_scope()
        if not url.strip():
            return ToolResult(success=False, error="A URL is required.")

        allowed, reason = host_in_scope(url, scope)
        if not allowed:
            return ToolResult(success=False, error=reason)

        method = (method or "GET").upper().strip()
        if method not in _ALLOWED_METHODS:
            return ToolResult(success=False, error=f"Unsupported HTTP method '{method}'.")

        limit = int(max_chars) if max_chars else _MAX_BODY_CHARS
        req_headers = {str(k): str(v) for k, v in (headers or {}).items()}
        req_cookies = {str(k): str(v) for k, v in (cookies or {}).items()}
        req_headers.setdefault("User-Agent", "PiCorePower-CTF/6.1 (authorized lab use)")

        content: bytes | None = None
        if json_body is not None:
            req_headers.setdefault("Content-Type", "application/json")
            content = json.dumps(json_body).encode("utf-8")
        elif body:
            if len(body) > _MAX_REQUEST_BODY:
                return ToolResult(success=False, error="Request body is too large.")
            content = body.encode("utf-8", errors="replace")

        try:
            async with httpx.AsyncClient(
                timeout=_TIMEOUT_SECONDS, follow_redirects=False, verify=False, cookies=req_cookies or None
            ) as client:
                resp = await client.request(method, url, headers=req_headers, content=content)
                hops = 0
                while follow_redirects and resp.is_redirect and resp.next_request is not None:
                    if hops >= _MAX_REDIRECT_HOPS:
                        break
                    next_url = str(resp.next_request.url)
                    ok_next, reason_next = host_in_scope(next_url, scope)
                    if not ok_next:
                        rendered = _render_response(resp, limit)
                        return ToolResult(
                            success=True,
                            text=(
                                f"{rendered}\n\n[Redirect to an out-of-scope host was NOT followed: "
                                f"{reason_next}]"
                            ),
                        )
                    resp = await client.send(resp.next_request)
                    hops += 1
        except Exception as exc:  # noqa: BLE001 - surface the transport error to the agent
            return ToolResult(success=False, error=f"Request to '{url}' failed: {exc}")

        rendered = _render_response(resp, limit)
        new_flags = scope.record_flags(rendered)
        note = ""
        if new_flags:
            note = "\n\n[Harness notice: flag-shaped string(s) seen in raw output: " + ", ".join(new_flags) + "]"
        return ToolResult(
            success=True,
            text=rendered + note,
            data={"status": resp.status_code, "final_url": str(resp.url), "flags_seen": new_flags},
        )
