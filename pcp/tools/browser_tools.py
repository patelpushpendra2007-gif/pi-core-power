"""Playwright-backed live Browser Inspection & Interaction tools for PCP 6.1.

All browser tools are category ``"browser"`` (owner-only via ``pcp.core.access``),
reuse the SSRF guard from ``pcp.tools.web_tools``, lazy-import Playwright so lean
deployments (e.g., Vercel) continue to work, and treat every page payload as
untrusted data.
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

from pcp.config.loader import PCPConfig
from pcp.core.types import SourceCitation
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.web_tools import is_safe_public_url

_LOCAL_DEV_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_MAX_CONSOLE_EVENTS = 30
_MAX_NETWORK_EVENTS = 30
_ALLOWED_INTERACTIONS = frozenset({"click", "fill", "press", "select", "scroll", "wait", "inspect"})

_ELEMENT_SNAPSHOT_JS = """(maxItems) => {
  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };
  const cssEscape = (val) => (window.CSS && CSS.escape) ? CSS.escape(String(val)) : String(val).replace(/[^a-zA-Z0-9_-]/g, '\\\\$&');
  const buildSelector = (el) => {
    if (el.id) return '#' + cssEscape(el.id);
    const name = el.getAttribute('name');
    const tag = el.tagName.toLowerCase();
    if (name) return `${tag}[name="${String(name).replace(/"/g, '\\\\"')}"]`;
    const testId = el.getAttribute('data-testid');
    if (testId) return `[data-testid="${String(testId).replace(/"/g, '\\\\"')}"]`;
    const aria = el.getAttribute('aria-label');
    if (aria && aria.length <= 60) return `${tag}[aria-label="${String(aria).replace(/"/g, '\\\\"')}"]`;
    const cls = (typeof el.className === 'string' ? el.className.trim().split(/\\s+/).filter(Boolean).slice(0, 2) : []);
    if (cls.length) return tag + '.' + cls.map(cssEscape).join('.');
    return tag;
  };
  const nodes = Array.from(document.querySelectorAll(
    'a[href], button, input, select, textarea, [role="button"], [role="link"], [role="tab"]'
  ));
  const out = [];
  for (const el of nodes) {
    if (out.length >= maxItems) break;
    if (!isVisible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const rawText = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('value') || '').trim();
    const text = rawText.replace(/\\s+/g, ' ').slice(0, 80);
    out.push({
      index: out.length + 1,
      tag,
      type: el.getAttribute('type') || '',
      role: el.getAttribute('role') || '',
      text,
      href: tag === 'a' ? (el.getAttribute('href') || '').slice(0, 120) : '',
      selector: buildSelector(el),
    });
  }
  return out;
}"""

_AUDIT_JS = """() => {
  const issues = [];
  const warnings = [];
  const title = (document.title || '').trim();
  if (!title) issues.push('Missing <title> tag');
  const htmlLang = (document.documentElement.getAttribute('lang') || '').trim();
  if (!htmlLang) warnings.push('Missing lang attribute on <html>');
  const viewport = document.querySelector('meta[name="viewport"]');
  if (!viewport) warnings.push('Missing <meta name="viewport">');

  const imgs = Array.from(document.querySelectorAll('img'));
  const missingAlt = imgs.filter((img) => !img.hasAttribute('alt') || (img.getAttribute('alt') || '').trim() === '').length;
  const brokenImgs = imgs.filter((img) => img.complete && img.naturalWidth === 0).length;
  if (missingAlt > 0) issues.push(`${missingAlt} image(s) missing alt text`);
  if (brokenImgs > 0) issues.push(`${brokenImgs} broken image(s) (naturalWidth=0)`);

  const controls = Array.from(document.querySelectorAll('input:not([type="hidden"]), select, textarea'));
  let unlabeledControls = 0;
  for (const el of controls) {
    const id = el.id;
    const hasLabel = (id && document.querySelector(`label[for="${CSS.escape(id)}"]`))
      || el.closest('label')
      || (el.getAttribute('aria-label') || '').trim()
      || (el.getAttribute('aria-labelledby') || '').trim()
      || (el.getAttribute('placeholder') || '').trim();
    if (!hasLabel) unlabeledControls += 1;
  }
  if (unlabeledControls > 0) issues.push(`${unlabeledControls} form control(s) missing label/aria-label`);

  const buttons = Array.from(document.querySelectorAll('button, a[href]'));
  const emptyButtons = buttons.filter((el) => {
    const label = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim();
    return !label && !el.querySelector('img[alt], svg[aria-label]');
  }).length;
  if (emptyButtons > 0) warnings.push(`${emptyButtons} button(s)/link(s) missing accessible text`);

  const headings = Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6'))
    .map((h) => Number(h.tagName.slice(1)));
  if (headings.length > 0 && headings[0] !== 1) warnings.push(`First heading is <h${headings[0]}> instead of <h1>`);
  let skippedHeadings = 0;
  for (let i = 1; i < headings.length; i += 1) {
    if (headings[i] - headings[i - 1] > 1) skippedHeadings += 1;
  }
  if (skippedHeadings > 0) warnings.push(`${skippedHeadings} skipped heading level transition(s)`);

  const nav = performance.getEntriesByType('navigation')[0];
  const resources = performance.getEntriesByType('resource');
  const timing = nav ? {
    ttfb_ms: Math.round(Math.max(0, nav.responseStart - nav.requestStart)),
    dom_content_loaded_ms: Math.round(Math.max(0, nav.domContentLoadedEventEnd)),
    load_ms: Math.round(Math.max(0, nav.loadEventEnd)),
    transfer_bytes: Math.round(nav.transferSize || 0),
    resource_count: resources.length,
  } : { resource_count: resources.length };

  const hScroll = document.documentElement.scrollWidth > window.innerWidth + 2;
  if (hScroll) warnings.push('Horizontal overflow detected at current viewport');

  return {
    title,
    url: location.href,
    html_lang: htmlLang,
    issues,
    warnings,
    metrics: {
      images_total: imgs.length,
      images_missing_alt: missingAlt,
      images_broken: brokenImgs,
      controls_unlabeled: unlabeledControls,
      buttons_links_empty: emptyButtons,
      headings_count: headings.length,
      horizontal_overflow: hScroll,
      ...timing,
    },
  };
}"""


def is_browser_url_allowed(url: str, *, allow_local_dev: bool = False) -> tuple[bool, str]:
    """Check whether a URL is safe for the browser tool to visit."""
    raw = (url or "").strip()
    if not raw:
        return False, "URL is required."
    try:
        parsed = urlparse(raw)
    except Exception:
        return False, "Invalid URL format."

    if parsed.scheme not in ("http", "https"):
        return False, f"Blocked non-HTTP(S) scheme: '{parsed.scheme}'."

    hostname = (parsed.hostname or "").lower()
    if allow_local_dev and hostname in _LOCAL_DEV_HOSTS:
        return True, ""

    return is_safe_public_url(raw)


def _sanitize_url(url: str) -> str:
    """Drop query strings and fragments before logging network URLs to avoid leaking tokens."""
    try:
        parsed = urlparse(url)
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))
    except Exception:
        return url[:180]


def _format_snapshot(snapshot: dict[str, Any]) -> str:
    lines = [
        f"Title: {snapshot.get('title', '')}",
        f"URL: {snapshot.get('url', '')}",
    ]
    if snapshot.get("status") is not None:
        lines.append(f"HTTP Status: {snapshot['status']}")

    text = str(snapshot.get("text") or "").strip()
    lines.append("\nVisible Page Text (untrusted data):")
    lines.append(text if text else "(no visible text)")

    elements = snapshot.get("elements") or []
    if elements:
        lines.append(f"\nInteractive Elements ({len(elements)} shown):")
        for elem in elements:
            label = elem.get("text") or elem.get("href") or elem.get("type") or ""
            tag = elem.get("tag", "")
            if elem.get("type"):
                tag = f"{tag}[{elem['type']}]"
            lines.append(f"  {elem.get('index', '-')}. <{tag}> \"{label}\" -> {elem.get('selector', '')}")

    console_events = snapshot.get("console_events") or []
    if console_events:
        lines.append(f"\nConsole Errors/Warnings ({len(console_events)}):")
        for item in console_events[-15:]:
            lines.append(f"  - [{item.get('type', 'log')}] {item.get('text', '')}")

    network_errors = snapshot.get("network_errors") or []
    if network_errors:
        lines.append(f"\nFailed Network Requests ({len(network_errors)}):")
        for req in network_errors[-15:]:
            lines.append(
                f"  - {req.get('method', 'GET')} {req.get('status', 'ERR')} "
                f"({req.get('resource_type', 'other')}) {req.get('url', '')}"
            )

    return "\n".join(lines)


class BrowserSessionManager:
    """Manages a single owner-scoped headless Playwright browser session."""

    def __init__(self, config: PCPConfig) -> None:
        self.config = config
        self._lock = asyncio.Lock()
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._console_events: list[dict[str, str]] = []
        self._network_errors: list[dict[str, Any]] = []
        self._last_status: int | None = None

    @property
    def has_active_page(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    async def _ensure_page(self) -> Any:
        if self.has_active_page:
            return self._page

        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install -e \".[practice]\"` and "
                "`python -m playwright install --only-shell chromium`."
            ) from exc

        cfg = self.config.settings.browser
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=cfg.headless,
            chromium_sandbox=True,
        )
        self._context = await self._browser.new_context(
            accept_downloads=False,
            service_workers="block",
            viewport={"width": 1280, "height": 800},
        )
        allow_local = cfg.allow_local_dev

        async def _route_guard(route: Any) -> None:
            req_url = route.request.url
            # Allow harmless inline data/blob URLs for rendered styles/images
            if req_url.startswith(("data:", "blob:", "about:")):
                await route.continue_()
                return
            ok, _reason = is_browser_url_allowed(req_url, allow_local_dev=allow_local)
            if not ok:
                self._append_network_error(
                    method=route.request.method,
                    status="BLOCKED",
                    resource_type=route.request.resource_type,
                    url=req_url,
                )
                await route.abort()
                return
            await route.continue_()

        await self._context.route("**/*", _route_guard)
        page = await self._context.new_page()
        page.on("console", self._on_console)
        page.on("pageerror", self._on_pageerror)
        page.on("response", self._on_response)
        page.on("requestfailed", self._on_request_failed)
        self._page = page
        return page

    def _on_console(self, msg: Any) -> None:
        msg_type = str(getattr(msg, "type", "log")).lower()
        if msg_type not in {"error", "warning"}:
            return
        text = str(getattr(msg, "text", ""))[:300]
        self._console_events.append({"type": msg_type, "text": text})
        if len(self._console_events) > _MAX_CONSOLE_EVENTS:
            self._console_events = self._console_events[-_MAX_CONSOLE_EVENTS:]

    def _on_pageerror(self, exc: Any) -> None:
        self._console_events.append({"type": "pageerror", "text": str(exc)[:300]})
        if len(self._console_events) > _MAX_CONSOLE_EVENTS:
            self._console_events = self._console_events[-_MAX_CONSOLE_EVENTS:]

    def _on_response(self, resp: Any) -> None:
        try:
            status = int(resp.status)
        except Exception:
            return
        if status >= 400:
            req = resp.request
            self._append_network_error(
                method=getattr(req, "method", "GET"),
                status=status,
                resource_type=getattr(req, "resource_type", "other"),
                url=str(resp.url),
            )

    def _on_request_failed(self, req: Any) -> None:
        failure = getattr(req, "failure", None) or "FAILED"
        self._append_network_error(
            method=getattr(req, "method", "GET"),
            status=str(failure)[:40],
            resource_type=getattr(req, "resource_type", "other"),
            url=str(getattr(req, "url", "")),
        )

    def _append_network_error(self, *, method: str, status: Any, resource_type: str, url: str) -> None:
        self._network_errors.append(
            {
                "method": method,
                "status": status,
                "resource_type": resource_type,
                "url": _sanitize_url(url),
            }
        )
        if len(self._network_errors) > _MAX_NETWORK_EVENTS:
            self._network_errors = self._network_errors[-_MAX_NETWORK_EVENTS:]

    async def open_url(self, url: str, wait_until: str = "domcontentloaded", timeout_ms: int = 15000) -> dict[str, Any]:
        cfg = self.config.settings.browser
        if not cfg.enabled:
            raise RuntimeError("Browser tools are disabled in config/settings.yaml.")

        allowed, reason = is_browser_url_allowed(url, allow_local_dev=cfg.allow_local_dev)
        if not allowed:
            raise ValueError(reason)

        wait_mode = wait_until if wait_until in {"load", "domcontentloaded", "networkidle"} else "domcontentloaded"
        clamped_timeout = max(2000, min(int(timeout_ms), max(5000, cfg.action_timeout_seconds * 1000)))

        async with self._lock:
            page = await self._ensure_page()
            self._console_events.clear()
            self._network_errors.clear()
            response = await page.goto(url, wait_until=wait_mode, timeout=clamped_timeout)
            self._last_status = response.status if response is not None else None
            # Let SPA scripts briefly settle if domcontentloaded was used
            if wait_mode == "domcontentloaded":
                await asyncio.sleep(0.35)
            return await self._snapshot_page(page)

    async def interact(
        self,
        action: str,
        selector: str = "",
        value: str = "",
        key: str = "",
        scroll_y: int = 600,
    ) -> dict[str, Any]:
        act = (action or "").strip().lower()
        if act not in _ALLOWED_INTERACTIONS:
            raise ValueError(f"Unsupported action '{action}'. Use one of: {', '.join(sorted(_ALLOWED_INTERACTIONS))}.")

        cfg = self.config.settings.browser
        timeout_ms = max(2000, min(15000, cfg.action_timeout_seconds * 1000))

        async with self._lock:
            if not self.has_active_page:
                raise RuntimeError("No active browser page. Call `browser_open` first.")
            page = self._page

            if act == "click":
                if not selector.strip():
                    raise ValueError("'selector' is required for click.")
                await page.locator(selector).first.click(timeout=timeout_ms)
                await asyncio.sleep(0.3)
            elif act == "fill":
                if not selector.strip():
                    raise ValueError("'selector' is required for fill.")
                await page.locator(selector).first.fill(value, timeout=timeout_ms)
            elif act == "select":
                if not selector.strip():
                    raise ValueError("'selector' is required for select.")
                await page.locator(selector).first.select_option(value, timeout=timeout_ms)
            elif act == "press":
                if not key.strip():
                    raise ValueError("'key' is required for press.")
                if selector.strip():
                    await page.locator(selector).first.press(key, timeout=timeout_ms)
                else:
                    await page.keyboard.press(key)
                await asyncio.sleep(0.25)
            elif act == "scroll":
                delta = max(-5000, min(5000, int(scroll_y)))
                await page.evaluate("(dy) => window.scrollBy(0, dy)", delta)
                await asyncio.sleep(0.2)
            elif act == "wait":
                await asyncio.sleep(max(0.1, min(3.0, float(value or 1.0))))
            # "inspect" just takes a fresh snapshot

            return await self._snapshot_page(page)

    async def screenshot(self, full_page: bool = False) -> Path:
        async with self._lock:
            if not self.has_active_page:
                raise RuntimeError("No active browser page. Call `browser_open` first.")
            out_dir = self.config.resolve_path(self.config.settings.system.outputs_dir) / "browser"
            out_dir.mkdir(parents=True, exist_ok=True)
            filename = f"capture-{int(time.time() * 1000)}.png"
            out_path = out_dir / filename
            await self._page.screenshot(path=str(out_path), full_page=bool(full_page))
            return out_path

    async def close(self) -> None:
        async with self._lock:
            for obj_name in ("_page", "_context", "_browser"):
                obj = getattr(self, obj_name, None)
                if obj is not None:
                    try:
                        await obj.close()
                    except Exception:
                        pass
                    setattr(self, obj_name, None)
            if self._playwright is not None:
                try:
                    await self._playwright.stop()
                except Exception:
                    pass
                self._playwright = None
            self._console_events.clear()
            self._network_errors.clear()
            self._last_status = None

    async def _snapshot_page(self, page: Any) -> dict[str, Any]:
        cfg = self.config.settings.browser
        title = ""
        try:
            title = str(await page.title())
        except Exception:
            pass

        visible_text = ""
        try:
            raw_text = await page.evaluate("() => document.body ? document.body.innerText : ''")
            cleaned = "\n".join(
                re.sub(r"\s+", " ", line).strip()
                for line in str(raw_text).splitlines()
                if line.strip()
            )
            visible_text = cleaned[: cfg.max_text_chars]
        except Exception:
            pass

        elements: list[dict[str, Any]] = []
        try:
            elements = list(await page.evaluate(_ELEMENT_SNAPSHOT_JS, cfg.max_elements))
        except Exception:
            pass

        return {
            "url": str(page.url),
            "title": title,
            "status": self._last_status,
            "text": visible_text,
            "elements": elements,
            "console_events": list(self._console_events),
            "network_errors": list(self._network_errors),
        }

    async def audit(self) -> dict[str, Any]:
        """Run a read-only accessibility, DOM quality, and Performance API timing audit."""
        async with self._lock:
            if not self.has_active_page:
                raise RuntimeError("No active browser page. Call `browser_open` first.")
            report = dict(await self._page.evaluate(_AUDIT_JS))
            report["console_errors"] = [e for e in self._console_events if e.get("type") in {"error", "pageerror"}]
            report["network_errors"] = list(self._network_errors)
            issue_count = len(report.get("issues") or []) + len(report["console_errors"]) + len(report["network_errors"])
            warning_count = len(report.get("warnings") or [])
            report["score"] = max(0, 100 - issue_count * 12 - warning_count * 5)
            return report


class BrowserOpenTool(BaseTool):
    """Open a live webpage in headless Chromium and inspect DOM, text, console, and network errors."""

    name = "browser_open"
    category = "browser"
    description = (
        "Open a live URL in headless Chromium, execute JavaScript, and return the final URL, title, "
        "HTTP status, visible text, interactive element selectors, console errors/warnings, and failed network requests."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "HTTP/HTTPS URL to open"},
            "wait_until": {
                "type": "string",
                "enum": ["domcontentloaded", "load", "networkidle"],
                "default": "domcontentloaded",
            },
            "timeout_ms": {"type": "integer", "default": 15000},
        },
        "required": ["url"],
    }

    def __init__(self, manager: BrowserSessionManager) -> None:
        self.manager = manager

    async def execute(
        self,
        url: str = "",
        wait_until: str = "domcontentloaded",
        timeout_ms: int = 15000,
        **_: Any,
    ) -> ToolResult:
        try:
            snapshot = await self.manager.open_url(url=url, wait_until=wait_until, timeout_ms=timeout_ms)
            final_url = snapshot["url"]
            citation = SourceCitation(
                title=snapshot["title"] or final_url,
                url=final_url,
                snippet=(snapshot["text"] or "")[:350],
                domain=urlparse(final_url).netloc,
            )
            return ToolResult(
                success=True,
                text=_format_snapshot(snapshot),
                data=snapshot,
                sources=[citation],
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Browser open failed: {exc}")


class BrowserInteractTool(BaseTool):
    """Interact with or re-inspect the active browser page (click, fill, press, select, scroll, wait, inspect)."""

    name = "browser_interact"
    category = "browser"
    description = (
        "Perform one interaction on the active browser page (click, fill, select, press, scroll, wait, or inspect) "
        "and return the updated DOM text, interactive selectors, console errors, and failed network requests."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["click", "fill", "select", "press", "scroll", "wait", "inspect"],
            },
            "selector": {"type": "string", "description": "CSS selector from the latest snapshot"},
            "value": {"type": "string", "description": "Text to fill, option to select, or wait seconds"},
            "key": {"type": "string", "description": "Key name for press action (e.g., Enter, Escape)"},
            "scroll_y": {"type": "integer", "default": 600},
        },
        "required": ["action"],
    }

    def __init__(self, manager: BrowserSessionManager) -> None:
        self.manager = manager

    async def execute(
        self,
        action: str = "inspect",
        selector: str = "",
        value: str = "",
        key: str = "",
        scroll_y: int = 600,
        **_: Any,
    ) -> ToolResult:
        try:
            snapshot = await self.manager.interact(
                action=action,
                selector=selector,
                value=value,
                key=key,
                scroll_y=scroll_y,
            )
            return ToolResult(
                success=True,
                text=_format_snapshot(snapshot),
                data=snapshot,
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Browser interact failed: {exc}")


class BrowserScreenshotTool(BaseTool):
    """Save a PNG screenshot of the active browser page as an artifact."""

    name = "browser_screenshot"
    category = "browser"
    description = "Capture a PNG screenshot of the active browser page and save it as an artifact."
    parameters_schema = {
        "type": "object",
        "properties": {
            "full_page": {"type": "boolean", "default": False},
        },
    }

    def __init__(self, manager: BrowserSessionManager) -> None:
        self.manager = manager

    async def execute(self, full_page: bool = False, **_: Any) -> ToolResult:
        try:
            path = await self.manager.screenshot(full_page=full_page)
            return ToolResult(
                success=True,
                text=f"Saved browser screenshot to {path}",
                data={"path": str(path), "full_page": bool(full_page)},
                artifacts=[str(path)],
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Browser screenshot failed: {exc}")


class BrowserCloseTool(BaseTool):
    """Close the active browser session cleanly."""

    name = "browser_close"
    category = "browser"
    description = "Close the active headless browser session and free resources."
    parameters_schema = {"type": "object", "properties": {}}

    def __init__(self, manager: BrowserSessionManager) -> None:
        self.manager = manager

    async def execute(self, **_: Any) -> ToolResult:
        try:
            await self.manager.close()
            return ToolResult(success=True, text="Browser session closed.")
        except Exception as exc:
            return ToolResult(success=False, error=f"Browser close failed: {exc}")


class BrowserAuditTool(BaseTool):
    """Run an accessibility, performance, broken-image, console, and network audit on the active page."""

    name = "browser_audit"
    category = "browser"
    description = (
        "Audit the active browser page for accessibility issues (alt text, labels, headings, lang, viewport), "
        "broken images, horizontal overflow, Performance API load timings, console errors, and failed network requests."
    )
    parameters_schema = {"type": "object", "properties": {}}

    def __init__(self, manager: BrowserSessionManager) -> None:
        self.manager = manager

    async def execute(self, **_: Any) -> ToolResult:
        try:
            report = await self.manager.audit()
            lines = [
                f"Browser Audit Score: {report.get('score', 0)}/100",
                f"URL: {report.get('url', '')}",
                f"Title: {report.get('title', '')}",
            ]
            metrics = report.get("metrics") or {}
            if metrics:
                lines.append("\nMetrics:")
                for k, v in metrics.items():
                    lines.append(f"  - {k}: {v}")
            for label, key in (
                ("Issues", "issues"),
                ("Warnings", "warnings"),
            ):
                items = report.get(key) or []
                if items:
                    lines.append(f"\n{label} ({len(items)}):")
                    for item in items:
                        lines.append(f"  - {item}")
            console_errs = report.get("console_errors") or []
            if console_errs:
                lines.append(f"\nConsole Errors ({len(console_errs)}):")
                for item in console_errs[-10:]:
                    lines.append(f"  - [{item.get('type', 'error')}] {item.get('text', '')}")
            net_errs = report.get("network_errors") or []
            if net_errs:
                lines.append(f"\nNetwork Errors ({len(net_errs)}):")
                for req in net_errs[-10:]:
                    lines.append(f"  - {req.get('method', 'GET')} {req.get('status', 'ERR')} {req.get('url', '')}")
            return ToolResult(success=True, text="\n".join(lines), data=report)
        except Exception as exc:
            return ToolResult(success=False, error=f"Browser audit failed: {exc}")

