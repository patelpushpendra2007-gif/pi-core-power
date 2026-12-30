"""API Connector Tool: Weather, Maps/Geocoding, News RSS, Currency FX, Wikipedia & Custom REST."""

from __future__ import annotations

import math
import os
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

import httpx

from pcp.core.access import current_access
from pcp.config.loader import PCPConfig
from pcp.core.types import SourceCitation
from pcp.tools.base import BaseTool, ToolResult
from pcp.tools.web_tools import is_safe_public_url


class APIConnectorTool(BaseTool):
    """Plugin connector for live external APIs (weather, maps, news, fx, wikipedia, custom)."""

    name = "api_connector"
    category = "api"
    description = (
        "Connect to live APIs: weather (Open-Meteo), maps/geocoding & distance (Nominatim), "
        "news headlines (RSS), currency exchange rates (Frankfurter), Wikipedia summaries, or custom connectors."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "service": {
                "type": "string",
                "enum": ["weather", "maps", "distance", "news", "fx", "wikipedia", "custom"],
            },
            "query": {"type": "string", "description": "City, place, topic, or connector name"},
            "to_query": {"type": "string", "description": "Second location (for distance) or target currency (for fx)"},
            "amount": {"type": "number", "default": 1.0},
        },
        "required": ["service"],
    }

    def __init__(self, config: PCPConfig) -> None:
        self.config = config

    async def execute(
        self,
        service: str = "weather",
        query: str = "",
        to_query: str = "",
        amount: float = 1.0,
        **kwargs: Any,
    ) -> ToolResult:
        svc = service.strip().lower()
        if svc == "weather":
            return await self._weather(query)
        if svc == "maps":
            return await self._geocode(query)
        if svc == "distance":
            return await self._distance(query, to_query)
        if svc == "news":
            return await self._news(query or "world")
        if svc == "fx":
            return await self._fx(amount=amount, base=query or "USD", target=to_query or "INR")
        if svc == "wikipedia":
            return await self._wikipedia(query)
        if svc == "custom" and not current_access().owner:
            return ToolResult(success=False, error="Custom connectors are only available to the signed-in owner.")
        if svc == "custom":
            return await self._custom(connector_name=query, params=kwargs)
        return ToolResult(success=False, error=f"Unsupported API service '{service}'.")

    async def _weather(self, city: str) -> ToolResult:
        if not city.strip():
            return ToolResult(success=False, error="Provide a city/location name for weather.")
        cfg = self.config.settings
        geo_url = self.config.connectors.builtin.get("weather", {}).get(
            "geocoding_url", "https://geocoding-api.open-meteo.com/v1/search"
        )
        fc_url = self.config.connectors.builtin.get("weather", {}).get(
            "forecast_url", "https://api.open-meteo.com/v1/forecast"
        )
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                geo_resp = await client.get(geo_url, params={"name": city, "count": 1, "format": "json"})
                geo_resp.raise_for_status()
                results = geo_resp.json().get("results") or []
                if not results:
                    return ToolResult(success=False, error=f"Location '{city}' not found.")
                loc = results[0]
                lat, lon = loc["latitude"], loc["longitude"]
                fc_resp = await client.get(
                    fc_url,
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
                        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                        "forecast_days": 3,
                        "timezone": "auto",
                    },
                )
                fc_resp.raise_for_status()
                fc = fc_resp.json()

            cur = fc.get("current", {})
            place_label = ", ".join(p for p in (loc.get("name"), loc.get("admin1"), loc.get("country")) if p)
            text = (
                f"Weather for {place_label} ({lat:.2f}, {lon:.2f}):\n"
                f"- Temperature: {cur.get('temperature_2m')}°C (feels like {cur.get('apparent_temperature')}°C)\n"
                f"- Humidity: {cur.get('relative_humidity_2m')}%\n"
                f"- Wind: {cur.get('wind_speed_10m')} km/h"
            )
            src = SourceCitation(
                title=f"Open-Meteo Weather: {place_label}",
                url=f"https://open-meteo.com/en/docs#latitude={lat}&longitude={lon}",
                snippet=text,
                domain="open-meteo.com",
            )
            return ToolResult(success=True, text=text, data={"location": loc, "forecast": fc}, sources=[src])
        except Exception as exc:
            return ToolResult(success=False, error=f"Weather API error: {exc}")

    async def _geocode(self, place: str) -> ToolResult:
        if not place.strip():
            return ToolResult(success=False, error="Provide a place/address query for maps lookup.")
        maps_cfg = self.config.connectors.builtin.get("maps", {})
        url = maps_cfg.get("search_url", "https://nominatim.openstreetmap.org/search")
        ua = maps_cfg.get("user_agent", "PiCorePower/6.1")
        try:
            async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": ua}) as client:
                resp = await client.get(url, params={"q": place, "format": "json", "limit": 3})
                resp.raise_for_status()
                items = resp.json()
            if not items:
                return ToolResult(success=False, error=f"No map results found for '{place}'.")
            top = items[0]
            text = (
                f"Location: {top.get('display_name')}\n"
                f"Coordinates: lat={top.get('lat')}, lon={top.get('lon')}"
            )
            src = SourceCitation(
                title=f"OpenStreetMap: {place}",
                url=f"https://www.openstreetmap.org/?mlat={top.get('lat')}&mlon={top.get('lon')}",
                snippet=text,
                domain="openstreetmap.org",
            )
            return ToolResult(success=True, text=text, data=items, sources=[src])
        except Exception as exc:
            return ToolResult(success=False, error=f"Maps API error: {exc}")

    async def _distance(self, origin: str, destination: str) -> ToolResult:
        r1 = await self._geocode(origin)
        if not r1.success:
            return r1
        r2 = await self._geocode(destination)
        if not r2.success:
            return r2
        lat1, lon1 = float(r1.data[0]["lat"]), float(r1.data[0]["lon"])
        lat2, lon2 = float(r2.data[0]["lat"]), float(r2.data[0]["lon"])
        km = _haversine_km(lat1, lon1, lat2, lon2)
        miles = km * 0.621371
        text = f"Straight-line distance between {origin} and {destination}: {km:.2f} km ({miles:.2f} miles)"
        return ToolResult(success=True, text=text, data={"km": round(km, 2), "miles": round(miles, 2)})

    async def _news(self, topic: str) -> ToolResult:
        feeds: dict[str, str] = self.config.connectors.builtin.get("news", {}).get("default_feeds", {})
        feed_url = feeds.get(topic.lower().strip(), feeds.get("world", "https://feeds.bbci.co.uk/news/world/rss.xml"))
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(feed_url)
                resp.raise_for_status()
            root = ET.fromstring(resp.text)
            items = root.findall(".//item")[:5]
            sources: list[SourceCitation] = []
            lines: list[str] = [f"Latest {topic} headlines:"]
            for idx, item in enumerate(items, start=1):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                lines.append(f"{idx}. {title}" + (f" ({pub})" if pub else ""))
                if link:
                    sources.append(SourceCitation(title=title, url=link, snippet=pub, domain="rss"))
            return ToolResult(success=True, text="\n".join(lines), data=[s.model_dump() for s in sources], sources=sources)
        except Exception as exc:
            return ToolResult(success=False, error=f"News feed error: {exc}")

    async def _fx(self, amount: float, base: str, target: str) -> ToolResult:
        base_u = base.strip().upper()
        target_u = target.strip().upper()
        url = self.config.connectors.builtin.get("fx", {}).get("base_url", "https://api.frankfurter.app/latest")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, params={"amount": amount, "from": base_u, "to": target_u})
                resp.raise_for_status()
                payload = resp.json()
            converted = payload.get("rates", {}).get(target_u)
            if converted is None:
                return ToolResult(success=False, error=f"Currency rate {base_u}->{target_u} unavailable.")
            date_str = payload.get("date", "")
            text = f"{amount} {base_u} = {converted} {target_u} (rate date: {date_str})"
            src = SourceCitation(title="Frankfurter FX", url=url, snippet=text, domain="frankfurter.app")
            return ToolResult(success=True, text=text, data=payload, sources=[src])
        except Exception as exc:
            return ToolResult(success=False, error=f"FX API error: {exc}")

    async def _wikipedia(self, topic: str) -> ToolResult:
        if not topic.strip():
            return ToolResult(success=False, error="Provide a topic for Wikipedia lookup.")
        base = self.config.connectors.builtin.get("wikipedia", {}).get(
            "summary_url", "https://en.wikipedia.org/api/rest_v1/page/summary"
        )
        url = f"{base}/{quote(topic.strip().replace(' ', '_'))}"
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": "PiCorePower/6.1"})
                resp.raise_for_status()
                data = resp.json()
            title = data.get("title", topic)
            extract = data.get("extract", "")
            page_url = data.get("content_urls", {}).get("desktop", {}).get("page", url)
            src = SourceCitation(title=f"Wikipedia: {title}", url=page_url, snippet=extract[:300], domain="en.wikipedia.org")
            return ToolResult(success=True, text=f"{title}\n\n{extract}", data=data, sources=[src])
        except Exception as exc:
            return ToolResult(success=False, error=f"Wikipedia API error: {exc}")

    async def _custom(self, connector_name: str, params: dict[str, Any]) -> ToolResult:
        cfg = self.config.connectors.custom_connectors.get(connector_name)
        if not cfg:
            return ToolResult(
                success=False,
                error=f"Custom connector '{connector_name}' not found in config/connectors.yaml.",
            )
        url = str(cfg.get("base_url", ""))
        ok, reason = is_safe_public_url(url)
        if not ok:
            return ToolResult(success=False, error=reason)
        headers: dict[str, str] = {}
        auth_env = cfg.get("auth_header_env")
        if auth_env and os.getenv(auth_env):
            headers["Authorization"] = f"Bearer {os.getenv(auth_env)}"
        method = str(cfg.get("method", "GET")).upper()
        try:
            async with httpx.AsyncClient(timeout=12.0, headers=headers) as client:
                resp = await client.request(method, url, params=params or None)
                resp.raise_for_status()
                body = resp.text[:8000]
            return ToolResult(success=True, text=body, data={"url": url, "status": resp.status_code})
        except Exception as exc:
            return ToolResult(success=False, error=f"Custom connector '{connector_name}' failed: {exc}")


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
