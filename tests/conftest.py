"""Shared pytest fixtures and deterministic FakeLLMProvider for PCP 6.1 tests."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from pcp.brain.base import ImageGenerationResult, LLMProvider, LLMResponse, extract_thinking_and_answer, parse_json_object
from pcp.config.loader import PCPConfig, load_config
from pcp.core.orchestrator import PCPOrchestrator


class FakeLLMProvider(LLMProvider):
    """Deterministic programmable LLM provider for offline unit & integration tests."""

    def __init__(
        self,
        provider_name: str = "fake",
        configured: bool = True,
        text_responder: Callable[[list[dict[str, str]], str], str] | None = None,
        json_responder: Callable[[list[dict[str, str]], str], dict[str, Any]] | None = None,
        should_fail: bool = False,
    ) -> None:
        self.provider_name = provider_name
        self._configured = configured
        self.text_responder = text_responder
        self.json_responder = json_responder
        self.should_fail = should_fail
        self.calls: list[dict[str, Any]] = []

    def is_configured(self) -> bool:
        return self._configured

    async def generate(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        model: str | None = None,
        extended_thinking: bool = False,
    ) -> LLMResponse:
        self.calls.append({
            "type": "text",
            "messages": messages,
            "system_prompt": system_prompt,
            "model": model,
            "extended_thinking": extended_thinking,
        })
        if self.should_fail:
            raise RuntimeError(f"{self.provider_name} simulated failure")
        raw = (
            self.text_responder(messages, system_prompt)
            if self.text_responder
            else "<thinking>Checked step by step.</thinking><answer>Deterministic test response.</answer>"
        )
        thinking, answer = extract_thinking_and_answer(raw)
        return LLMResponse(
            content=answer or raw,
            thinking=thinking,
            provider=self.provider_name,
            model=model or f"{self.provider_name}-model",
            usage={"input_tokens": 10, "output_tokens": 10},
        )

    async def generate_json(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        schema_hint: str = "",
        model: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append({"type": "json", "messages": messages, "system_prompt": system_prompt, "model": model})
        if self.should_fail:
            raise RuntimeError(f"{self.provider_name} simulated json failure")
        if self.json_responder:
            return self.json_responder(messages, system_prompt)
        return parse_json_object("{}")

    async def analyze_image(self, image_path: str | Path, prompt: str, model: str | None = None) -> str:
        return f"Analyzed image {Path(image_path).name}: synthetic test summary."

    async def generate_image(self, prompt: str, output_path: str | Path, model: str | None = None) -> ImageGenerationResult:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x89PNG\r\n\x1a\n")
        return ImageGenerationResult(path=str(out), provider=self.provider_name, model="fake-img", prompt=prompt)


@pytest.fixture()
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PCPConfig:
    """Create a fresh isolated PCP 6.1 workspace in tmp_path."""
    repo_root = Path(__file__).resolve().parents[1]
    for env_var in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "KILO_API_KEY", "PCP_ACCESS_TOKEN", "VERCEL"):
        monkeypatch.delenv(env_var, raising=False)
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    for fname in ("models.yaml", "settings.yaml", "connectors.yaml"):
        shutil.copy2(repo_root / "config" / fname, tmp_path / "config" / fname)
    (tmp_path / "plugins").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "plugins" / "example_plugin.py", tmp_path / "plugins" / "example_plugin.py")
    (tmp_path / "web").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "web" / "index.html", tmp_path / "web" / "index.html")
    return load_config(root_dir=tmp_path)


@pytest.fixture()
def orchestrator(isolated_config: PCPConfig) -> PCPOrchestrator:
    """Build a PCPOrchestrator pointing exclusively to tmp_path."""
    return PCPOrchestrator(config=isolated_config)


def owner_client(app) -> TestClient:
    """A client that looks like the owner's own browser on this computer."""
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
