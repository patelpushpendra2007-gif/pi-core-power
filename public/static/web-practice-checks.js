// Fixed browser checks shared by Web Studio and the offline Playwright context.
function webPracticeChecks([address, links, form, query, text, js, media, redirect, cache, utf]) {
  // Parse only the two inert HTML samples shipped with this quiz.
  if (form !== '<form method="get" action="/books">\n  <input name="q" value="Web Basics">\n</form>' ||
      text !== "<p>Tea &amp; toast</p>") {
    throw new Error("Unexpected practice markup");
  }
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
