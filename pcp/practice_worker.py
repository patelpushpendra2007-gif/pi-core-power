"""Private fixed calculations for Web Practice. Receives only the ten sample strings."""

from __future__ import annotations

import html
import json
import re
import sys
from email.parser import Parser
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


# One constant program. Samples are data arguments, never executable source.
_BROWSER_CHECKS = r"""
([address, links, form, query, text, js, media, redirect, cache, utf]) => {
  const url = new URL(address);
  const [, base, , link] = links.split(/\s+/);
  const parse = source => new DOMParser().parseFromString(source, "text/html");
  const search = parse(form).querySelector("form");
  const fields = new URLSearchParams(new FormData(search));
  const [, encoded, key] = query.match(/URLSearchParams\("([^"]+)"\).get\("([^"]+)"\)/);
  const qty = JSON.parse(js.split("'")[1]).qty;
  const headerPairs = media.split("\n\n")[0].split("\n").slice(1).map(line => line.split(": "));
  const headers = new Headers(headerPairs);
  const content = [...headers.keys()].find(name => headers.get(name).includes("/"));
  const canonical = content.split("-").map(s => s[0].toUpperCase() + s.slice(1)).join("-");
  const status = Number(redirect.split("\n\n")[1].split(" ")[1]);
  const seeOther = new Response(null, {status, headers: {Location: redirect.split("Location: ")[1]}});
  const tag = cache.split("ETag: ")[1];
  const stored = cache.split("If-None-Match: ")[1].split("\n")[0];
  const reply = new Response(null, {
    status: Number(cache.split("\n\n")[1].split(" ")[1]), headers: {ETag: tag}
  });
  const reused = reply.status === 304 && reply.headers.get("etag") === stored;
  const bytes = new TextEncoder().encode(JSON.parse(utf.split("encode(")[1].split(")")[0]));
  return [
    [url.pathname + url.search, "URL.pathname + URL.search"],
    [new URL(link, base).pathname, "URL relative to " + base],
    [search.getAttribute("action") + "?" + fields, "FormData: " + fields],
    [new URLSearchParams(encoded).get(key), "URLSearchParams.get(" + key + ")"],
    [parse(text).querySelector("p").textContent, "DOM paragraph textContent"],
    [JSON.stringify(qty + 1), "typeof qty = " + typeof qty],
    [canonical, "Headers.get: " + headers.get(content)],
    [(seeOther.status === 303 ? "GET" : "POST") + " " + seeOther.headers.get("location"),
     "Simulation: POST to " + seeOther.status],
    [reused ? "Cached copy" : "New response body", "Simulation: " + reply.status + ", body = " + reply.body],
    [String(bytes.length), "TextEncoder bytes: " + Array.from(bytes).join(", ")]
  ];
}
"""


def chromium_results(samples: list[str]) -> list[list[str]]:
    from playwright.sync_api import sync_playwright

    # Only these two fixed, inert HTML examples are parsed as markup.
    if samples[2] != '<form method="get" action="/books">\n  <input name="q" value="Web Basics">\n</form>' \
            or samples[4] != "<p>Tea &amp; toast</p>":
        raise ValueError("Unexpected markup")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, chromium_sandbox=True, timeout=25000)
        try:
            context = browser.new_context(offline=True, service_workers="block", accept_downloads=False,
                                          java_script_enabled=False)
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_content("""<meta http-equiv="Content-Security-Policy"
                                      content="default-src 'none'; form-action 'none'">""")
            return page.evaluate(_BROWSER_CHECKS, samples)
        finally:
            browser.close()


if __name__ == "__main__":
    jobs = {"chromium": chromium_results, "python": python_results}
    if len(sys.argv) != 2 or sys.argv[1] not in jobs:
        sys.exit("Expected chromium or python")
    print(json.dumps(jobs[sys.argv[1]](json.load(sys.stdin))))
