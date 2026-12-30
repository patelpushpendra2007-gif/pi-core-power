"""A tiny scripted OpenAI-compatible server, for tests and for demos without a model.

It plays the agent honestly: look at the files, decode them, then submit the flag
it can see in the tool output. Run: uvicorn tests.fake_llm:app --port 11434
"""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()
DELAY = 0.0


def plan(messages: list[dict], has_tools: bool) -> tuple[str, dict | None]:
    last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
    tools = [m for m in messages[last_user:] if m["role"] == "tool"]
    if not has_tools:
        if "writeup" in messages[0]["content"]:
            return ("## Summary\nThe note was only encoded, not encrypted.\n"
                    "## Vulnerability\nBase64 is an encoding. It hides nothing."), None
        return "**Base64** turns bytes into text. Try:\n\n```bash\ndecode b64 'SGk='\n```", None
    if "slow" in messages[last_user]["content"]:
        return "Waiting.", {"name": "run_command", "arguments": {"command": "echo started; sleep 60", "approach": "wait"}}
    if not tools:
        return "Let me look at the files.", {"name": "run_command", "arguments": {
            "observation": "Nothing is known yet", "hypothesis": "The type of each file tells me where to start",
            "approach": "triage", "command": "ls -la; file *; head -c 300 *.txt"}}
    flags = re.findall(r"possible flag: (\S+)", " ".join(m["content"] for m in tools))
    if flags:
        return "The decoded text is the flag.", {"name": "submit_flag", "arguments": {
            "flag": flags[-1], "vulnerability": "The secret was only base64 encoded"}}
    if len(tools) == 1:
        return "This looks like base64.", {"name": "run_command", "arguments": {
            "observation": "The text uses only the base64 alphabet and ends in =",
            "hypothesis": "Decoding it gives readable text", "approach": "decode layers",
            "command": "for f in *.txt; do decode auto \"@$f\"; done"}}
    return "I could not find a flag in these files.", None


@app.get("/v1/models")
async def models() -> dict:
    return {"data": [{"id": "qwen2.5-coder:7b"}]}


@app.post("/v1/chat/completions")
async def chat(request: Request) -> StreamingResponse:
    body = await request.json()
    text, call = plan(body["messages"], bool(body.get("tools")))

    async def stream() -> AsyncIterator[str]:
        def event(delta: dict) -> str:
            return f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta}]})}\n\n"

        for piece in re.findall(r"\S+\s*|\s+", text):
            await asyncio.sleep(DELAY)
            yield event({"content": piece})
        if call:
            arguments = json.dumps(call["arguments"])
            yield event({"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": call["name"], "arguments": ""}}]})
            for i in range(0, len(arguments), 20):
                yield event({"tool_calls": [{"index": 0, "function": {"arguments": arguments[i:i + 20]}}]})
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
