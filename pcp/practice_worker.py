"""Private fixed calculations for Web Practice. Receives only the ten sample strings."""

from __future__ import annotations

import html
import json
import re
import sys
from email.parser import Parser
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit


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
    jobs = {"chromium": chromium_results, "python": python_results}
    if len(sys.argv) != 2 or sys.argv[1] not in jobs:
        sys.exit("Expected chromium or python")
    print(json.dumps(jobs[sys.argv[1]](json.load(sys.stdin))))
