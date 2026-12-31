"""Fixed Web Practice calculations. Input is JSON data, never executable text."""

from __future__ import annotations

import html
import json
import re
import sys
from email.parser import Parser
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit


def example_results(payload: dict) -> list[list[str]]:
    """A single validated exercise. Return its result and the intermediate calculation."""
    kind, values = payload["kind"], payload["values"]
    if kind in {"utf8", "length", "form", "json", "cache"}:
        text = "".join(chr(n) for n in values)
        if kind == "json":
            collection = json.loads(text)
            return [[str(len(collection)), "Array length" if isinstance(collection, list) else "Object key count"]]
        if kind == "cache":
            stored, current = text.split()
            return [["304" if stored == current else "200", "ETags match" if stored == current else "ETags differ"]]
        if kind == "form":
            result = urlencode({"q": text}).replace("~", "%7E").replace("%2A", "*")
            return [[result, "application/x-www-form-urlencoded"]]
        if kind == "utf8":
            octets = text.encode("utf-8")
            return [[str(len(octets)), f"{len(text)} Unicode code points, {len(octets)} UTF-8 bytes"]]
        units = len(text.encode("utf-16-le")) // 2
        return [[str(units), f"{len(text)} Unicode code points, {units} UTF-16 code units"]]
    if kind == "http":
        status = HTTPStatus(values[0])
        return [["true" if 200 <= status < 300 else "false", f"HTTP {status.value} {status.phrase}"]]
    if kind in {"hex", "rgb"}:
        rgb = "rgb({}, {}, {})".format(*values)
        code = "#" + bytes(values).hex().upper()
        return [[rgb, code] if kind == "hex" else [code, rgb]]
    if kind == "box":
        width, pad, border = values
        pixels, formula = width + 2 * (pad + border), f"{width} + 2 x ({pad} + {border})"
    elif kind == "grid":
        width, columns, gap = values
        available = width - (columns - 1) * gap
        pixels = available / columns
        formula = f"({width} - {columns - 1} x {gap}) / {columns}"
    elif kind == "resize":
        width, height, target = values
        pixels, formula = target * height / width, f"{target} x {height} / {width}"
    elif kind in {"rem", "em"}:
        base, factor = values
        pixels, formula = base * factor, f"{base} x {factor}"
    elif kind in {"percent", "vw"}:
        width, percent = values
        pixels, formula = width * percent / 100, f"{width} x {percent} / 100"
    else:
        raise ValueError("Unsupported example")
    return [[f"{pixels:.2f}".rstrip("0").rstrip(".") + "px", formula]]


def python_results(samples: list[str]) -> list[list[str]]:
    """Use the standard library to work through the particular examples in the quiz."""
    address, links, form, query, text, js, media, redirect, cache, utf = samples
    url = urlsplit(address)
    _, base, _, link = links.split()
    action, key, value = re.findall(r'(?:action|name|value)="([^"]*)"', form)
    encoded, name = re.findall(r'"([^"]+)"', query)
    paragraph = text.removeprefix("<p>").removesuffix("</p>")
    qty = json.loads(js.split("'")[1])["qty"]
    total = qty + "1" if isinstance(qty, str) else qty + 1
    headers = Parser().parsestr(media.split("\n", 1)[1])
    media_header = next(k for k, v in headers.items() if v == headers.get_content_type())
    location = redirect.split("Location: ")[1]
    method = "GET" if "303 See Other" in redirect else redirect.split()[0]
    sent, received = re.findall(r'(?:If-None-Match|ETag): (.+)', cache)
    reuse = sent == received and "304 Not Modified" in cache
    octets = json.loads(utf.split("encode(")[1].split(")")[0]).encode("utf-8")
    return [
        [url.path + "?" + url.query, f"urlsplit: fragment #{url.fragment}"],
        [urlsplit(urljoin(base, link)).path, f"urljoin: {link}"],
        [action + "?" + urlencode({key: value}), f"urlencode: {key} = {value}"],
        [parse_qs(encoded)[name][0], f"parse_qs: {encoded}"],
        [html.unescape(paragraph), f"html.unescape: {paragraph}"],
        [json.dumps(total), f"JSON qty = {json.dumps(qty)}, JS addition rule"],
        [media_header, f"Parsed media type: {headers.get_content_type()}"],
        [f"{method} {location}", f"303 simulation: Location = {location}"],
        ["Cached copy" if reuse else "New response body", f"304 simulation: {sent} == {received}"],
        [str(len(octets)), "UTF-8: " + octets.hex(" ")],
    ]


def chromium_results(samples: list[str]) -> list[list[str]]:
    from playwright.sync_api import sync_playwright

    checks = Path(__file__).resolve().parents[1] / "web" / "web-practice-checks.js"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True, timeout=25000)
        try:
            context = browser.new_context(offline=True, service_workers="block", accept_downloads=False,
                                          java_script_enabled=False)
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_content("""<meta http-equiv="Content-Security-Policy"
                                      content="default-src 'none'; form-action 'none'">""")
            return page.evaluate("(" + checks.read_text(encoding="utf-8") + ")", samples)
        finally:
            browser.close()


if __name__ == "__main__":
    jobs = {"chromium": chromium_results, "python": python_results, "example": example_results}
    if len(sys.argv) != 2 or sys.argv[1] not in jobs:
        sys.exit("Unknown practice check")
    print(json.dumps(jobs[sys.argv[1]](json.load(sys.stdin))))
