function browserPracticeResult({kind,values}) {
  if (!Array.isArray(values) || !values.length || values.length > 120 ||
      values.some(v => !Number.isFinite(v) || v < 0 || v > 0x10ffff)) {
    throw new Error("Invalid practice dimensions");
  }
  const [a,b,c] = values;
  if (kind === "http") return [String(new Response(null, {status:a}).ok), "Response.ok"];
  if (["utf8", "length", "form", "json", "cache"].includes(kind)) {
    const text = String.fromCodePoint(...values);
    if (kind === "json") {
      const data = JSON.parse(text);
      return [String(Object.keys(data).length), Array.isArray(data) ? "Array items" : "Object keys"];
    }
    if (kind === "cache") {
      const [stored, current] = text.split(" ");
      const headers = new Headers({"If-None-Match":stored, ETag:current});
      return [headers.get("If-None-Match") === headers.get("ETag") ? "304" : "200", "Simulated GET"];
    }
    if (kind === "utf8") return [String(new TextEncoder().encode(text).byteLength), "TextEncoder"];
    if (kind === "length") return [String(text.length), "String.length"];
    return [new URLSearchParams({q:text}).toString(), "URLSearchParams"];
  }
  if (kind === "hex" || kind === "rgb") {
    const color = document.createElement("input");
    if (kind === "hex") {
      color.style.color = "#" + values.map(v => v.toString(16).padStart(2, "0")).join("");
      return [color.style.color, "CSS color"];
    }
    color.style.color = `rgb(${a}, ${b}, ${c})`;
    const rgb = color.style.color.match(/\d+/g);
    return ["#" + rgb.map(v => Number(v).toString(16).padStart(2, "0")).join("").toUpperCase(), "CSS RGB"];
  }

  // A blank, script-free document lets the exercise set its own root size and viewport.
  if (values.some(v => v > 16000)) throw new Error("Invalid size");
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", "allow-same-origin");
  frame.setAttribute("aria-hidden", "true");
  frame.tabIndex = -1;
  frame.style.cssText = "position:fixed;inset:0;visibility:hidden;pointer-events:none;border:0;height:1px;";
  frame.style.width = `${a}px`;
  document.body.append(frame);
  try {
    const doc = frame.contentDocument;
    const host = doc.body;
    host.style.cssText = `width:${a}px;margin:0;overflow:hidden;font-size:${a}px`;
    const item = doc.createElement("div");
    host.append(item);
    switch (kind) {
      case "box":
        item.style.cssText = `box-sizing:content-box;width:${a}px;padding:${b}px;border:${c}px solid`;
        break;
      case "grid":
        host.style.display = "grid";
        host.style.gridTemplateColumns = `repeat(${b}, 1fr)`;
        host.style.columnGap = `${c}px`;
        break;
      case "percent":
      case "vw":
        item.style.width = `${b}${kind === "vw" ? "vw" : "%"}`;
        break;
      case "rem":
      case "em":
        doc.documentElement.style.fontSize = `${a}px`;
        item.style.fontSize = `${b}${kind}`;
        return [doc.defaultView.getComputedStyle(item).fontSize, "Computed font size"];
      case "resize":
        item.style.width = `${c}px`;
        item.style.aspectRatio = `${a} / ${b}`;
        break;
      default:
        throw new Error("Unknown practice calculation");
    }
    const rect = item.getBoundingClientRect();
    return [`${Number((kind === "resize" ? rect.height : rect.width).toFixed(2))}px`, "CSS layout"];
  } finally {
    frame.remove();
  }
}

function verifyPracticeExample(response) {
  const english = response.language?.code === "en";
  try {
    const [measured, method] = browserPracticeResult(response.practice_example);
    const result = response.practice_example.result;
    // Layout engines may quantize fractional CSS pixels to 1/64 px.
    const same = measured === result || (measured.endsWith("px") && result.endsWith("px") &&
      Math.abs(parseFloat(measured) - parseFloat(result)) < 0.026);
    if (!same) {
      return (english ? "The checks disagree. Review the values and units." :
        "Dono checks ke alag answers aaye. Values aur units dobara dekho.") +
        `\n\n**Browser** \`${measured}\` · **Python** \`${result}\``;
    }
    const [title, ...body] = response.answer.split("\n\n");
    const agreement = english ? "Both checks agree" : "Dono checks match hue";
    return `${title}\n\n**${agreement}** · \`${result}\`\n\n**Browser** ${method} → \`${measured}\`\n\n${body.join("\n\n")}`;
  } catch {
    return (english ? "The browser could not verify this result. Only Python ran." :
      "Browser result verify nahi kar paaya. Sirf Python ka result mila.") + "\n\n" + response.answer;
  }
}
