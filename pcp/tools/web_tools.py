"""Web Search (DuckDuckGo / Tavily / Serper) and SSRF-safe Page Reading tools."""

from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

from pcp.config.loader import PCPConfig
from pcp.core.types import SourceCitation
from pcp.tools.base import BaseTool, ToolResult


def is_safe_public_url(url: str) -> tuple[bool, str]:
    """Validate URL scheme and block private/loopback/link-local hosts to prevent SSRF."""
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False, "Invalid URL format."

    if parsed.scheme not in ("http", "https"):
        return False, f"Blocked non-HTTP(S) scheme: '{parsed.scheme}'."

    hostname = parsed.hostname
    if not hostname:
        return False, "URL is missing a hostname."

    lowered = hostname.lower()
    if lowered in ("localhost", "localhost.localdomain") or lowered.endswith(".local"):
        return False, f"Blocked local hostname '{hostname}'."

    # Check if hostname is directly an IP literal
    try:
        ip_obj = ipaddress.ip_address(hostname)
        if _is_restricted_ip(ip_obj):
            return False, f"Blocked restricted IP address '{hostname}'."
        return True, ""
    except ValueError:
        pass

    # Resolve DNS and check every returned IP address
    try:
        infos = socket.getaddrinfo(hostname, None)
        for info in infos:
            addr_str = info[4][0].split("%")[0]
            ip_obj = ipaddress.ip_address(addr_str)
            if _is_restricted_ip(ip_obj):
                return False, f"Blocked DNS resolution to restricted IP '{addr_str}' for '{hostname}'."
    except socket.gaierror:
        # Let httpx report connection error if offline or unresolvable
        return True, ""

    return True, ""


def _is_restricted_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


class WebSearchTool(BaseTool):
    """Search the web using DuckDuckGo (ddgs) or optional Tavily/Serper keys."""

    name = "web_search"
    category = "web"
    description = "Search the live web for factual verification, recent news, and documentation."
    parameters_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search query string"},
            "max_results": {"type": "integer", "default": 5},
        },
        "required": ["query"],
    }

    def __init__(self, config: PCPConfig) -> None:
        self.config = config

    async def execute(self, query: str = "", max_results: int | None = None, **_: Any) -> ToolResult:
        if not query.strip():
            return ToolResult(success=False, error="Search query cannot be empty.")

        limit = max_results or self.config.settings.web.search_max_results
        tavily_key = os.getenv("TAVILY_API_KEY", "").strip()
        if tavily_key:
            res = await self._search_tavily(query, limit, tavily_key)
            if res.success:
                return res

        return await self._search_ddgs(query, limit)

    async def _search_tavily(self, query: str, limit: int, api_key: str) -> ToolResult:
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(
                    "https://api.tavily.com/search",
                    json={"api_key": api_key, "query": query, "max_results": limit},
                )
                resp.raise_for_status()
                payload = resp.json()
            sources: list[SourceCitation] = []
            for item in payload.get("results", [])[:limit]:
                url = str(item.get("url", ""))
                sources.append(
                    SourceCitation(
                        title=str(item.get("title", "Result")),
                        url=url,
                        snippet=str(item.get("content", ""))[:400],
                        domain=urlparse(url).netloc,
                    )
                )
            formatted = _format_sources(sources)
            return ToolResult(success=True, text=formatted, data=[s.model_dump() for s in sources], sources=sources)
        except Exception as exc:
            return ToolResult(success=False, error=f"Tavily search error: {exc}")

    async def _search_ddgs(self, query: str, limit: int) -> ToolResult:
        try:
            from ddgs import DDGS
        except ImportError:
            return ToolResult(
                success=False,
                error="Web search requires the optional 'ddgs' package or a configured Tavily API key.",
            )

        def _run() -> list[dict[str, Any]]:
            with DDGS() as ddgs:
                return list(ddgs.text(query, max_results=limit))

        try:
            rows = await asyncio.to_thread(_run)
            sources: list[SourceCitation] = []
            for row in rows[:limit]:
                url = str(row.get("href") or row.get("link") or "")
                title = str(row.get("title") or url or "Result")
                snippet = str(row.get("body") or row.get("snippet") or "")
                sources.append(
                    SourceCitation(
                        title=title,
                        url=url,
                        snippet=snippet[:400],
                        domain=urlparse(url).netloc if url else "",
                    )
                )
            formatted = _format_sources(sources)
            return ToolResult(
                success=True,
                text=formatted or "No search results found.",
                data=[s.model_dump() for s in sources],
                sources=sources,
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Web search failed: {exc}")


class WebReadTool(BaseTool):
    """Fetch and extract readable clean text from a public HTTP/HTTPS webpage."""

    name = "web_read"
    category = "web"
    description = "Fetch a public webpage URL and extract clean main text and title."
    parameters_schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Public HTTP/HTTPS URL to read"},
            "max_chars": {"type": "integer", "default": 10000},
        },
        "required": ["url"],
    }

    def __init__(self, config: PCPConfig) -> None:
        self.config = config

    async def execute(self, url: str = "", max_chars: int | None = None, **_: Any) -> ToolResult:
        if not url.strip():
            return ToolResult(success=False, error="URL is required.")

        allowed, reason = is_safe_public_url(url)
        if not allowed:
            return ToolResult(success=False, error=reason)

        timeout = float(self.config.settings.web.page_read_timeout_seconds)
        limit = max_chars or self.config.settings.web.page_read_max_chars

        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                headers={"User-Agent": "PiCorePower/6.1 (+https://localhost/pcp)"},
            ) as client:
                resp = await client.get(url)
                for _hop in range(5):
                    if not resp.is_redirect or resp.next_request is None:
                        break
                    # Check each hop before it is requested, not after.
                    ok_next, reason_next = is_safe_public_url(str(resp.next_request.url))
                    if not ok_next:
                        return ToolResult(success=False, error=f"Redirect blocked: {reason_next}")
                    resp = await client.send(resp.next_request)
                resp.raise_for_status()
                final_url = str(resp.url)
                content_type = resp.headers.get("content-type", "")
                raw_html = resp.text

            if "html" in content_type.lower() or "<html" in raw_html[:500].lower():
                try:
                    from bs4 import BeautifulSoup
                except ImportError:
                    return ToolResult(
                        success=False,
                        error="Reading HTML pages requires the optional 'beautifulsoup4' package.",
                    )
                soup = BeautifulSoup(raw_html, "html.parser")
                title = (soup.title.string or "").strip() if soup.title and soup.title.string else final_url
                for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "aside"]):
                    tag.decompose()
                text = soup.get_text(separator="\n")
                lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
                cleaned = "\n".join(ln for ln in lines if ln)
            else:
                title = final_url
                cleaned = raw_html.strip()

            truncated = cleaned[:limit]
            citation = SourceCitation(
                title=title,
                url=final_url,
                snippet=truncated[:350],
                domain=urlparse(final_url).netloc,
            )
            return ToolResult(
                success=True,
                text=f"Title: {title}\nURL: {final_url}\n\n{truncated}",
                data={"title": title, "url": final_url, "content": truncated},
                sources=[citation],
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed to read URL '{url}': {exc}")


def _format_sources(sources: list[SourceCitation]) -> str:
    if not sources:
        return ""
    lines = []
    for idx, src in enumerate(sources, start=1):
        lines.append(f"[{idx}] {src.title} ({src.url})\n    {src.snippet}")
    return "\n".join(lines)
