"""The chosen mode sets how deeply Gemini 3+ and Claude think; Gemini 3+ keeps its default temperature."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from pcp.brain.base import reasoning_effort, reset_reasoning_effort, set_reasoning_effort
from pcp.brain.gemini_provider import GeminiProvider
from pcp.config.loader import ProviderConfig


def _provider(monkeypatch, model: str, reply) -> tuple[GeminiProvider, AsyncMock]:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    generate = AsyncMock(return_value=reply)
    provider = GeminiProvider(ProviderConfig(api_key_env="GEMINI_API_KEY", default_model=model,
                                             available_models=[model], temperature=0.3))
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate)))
    return provider, generate


async def test_mode_sets_thinking_level_and_leaves_temperature_default(monkeypatch) -> None:
    provider, generate = _provider(monkeypatch, "gemini-3.5-flash-lite", SimpleNamespace(text="ok", usage_metadata=None))
    token = set_reasoning_effort("medium")
    try:
        await provider.generate([{"role": "user", "content": "hi"}], temperature=0.1)
    finally:
        reset_reasoning_effort(token)

    config = generate.await_args.kwargs["config"]
    assert config.thinking_config.thinking_level.value == "MEDIUM"
    assert not config.thinking_config.include_thoughts
    assert config.temperature is None


async def test_extended_thinking_asks_for_high_and_returns_thought_summary(monkeypatch) -> None:
    parts = [SimpleNamespace(text="Compare both options first.", thought=True),
             SimpleNamespace(text="Use Grid here.", thought=None)]
    reply = SimpleNamespace(text="Use Grid here.", usage_metadata=None,
                            candidates=[SimpleNamespace(content=SimpleNamespace(parts=parts))])
    provider, generate = _provider(monkeypatch, "gemini-3.8-flash", reply)

    response = await provider.generate([{"role": "user", "content": "Grid or Flexbox?"}], extended_thinking=True)

    config = generate.await_args.kwargs["config"]
    assert config.thinking_config.thinking_level.value == "HIGH"
    assert config.thinking_config.include_thoughts
    assert response.content == "Use Grid here."
    assert response.thinking == "Compare both options first."


async def test_no_mode_keeps_model_default_and_old_models_keep_temperature(monkeypatch) -> None:
    provider, generate = _provider(monkeypatch, "gemini-3.5-flash-lite", SimpleNamespace(text="ok", usage_metadata=None))
    await provider.generate([{"role": "user", "content": "hi"}])
    assert generate.await_args.kwargs["config"].thinking_config is None

    old, generate_old = _provider(monkeypatch, "gemini-2.5-flash", SimpleNamespace(text="ok", usage_metadata=None))
    await old.generate([{"role": "user", "content": "hi"}], temperature=0.2)
    config = generate_old.await_args.kwargs["config"]
    assert config.temperature == 0.2 and config.thinking_config is None


async def test_orchestrator_sets_effort_per_mode(isolated_config) -> None:
    from pcp.core.orchestrator import PCPOrchestrator

    engine = PCPOrchestrator(isolated_config)
    seen = []

    async def fake(*_args, **kwargs):
        seen.append((kwargs["mode"], reasoning_effort(), reasoning_effort(True)))

    engine._handle_message = fake
    for mode in ("critical", "balanced", "deep", "code", "ctf"):
        await engine.handle_message(text="x", mode=mode)

    assert seen == [("critical", "low", "high"), ("balanced", "low", "high"), ("deep", "medium", "high"),
                    ("code", "medium", "high"), ("ctf", "medium", "high")]
    assert reasoning_effort() == ""


def test_reasoning_model_uses_tier_unless_owner_picked_a_model(isolated_config, monkeypatch) -> None:
    from pcp.brain.manager import BrainManager

    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    brain = BrainManager(isolated_config)
    assert brain.reasoning_model_name == "gemini-3.8-flash"
    brain.switch_model("gemini", "gemini-3.6-flash", persist=False)
    assert brain.reasoning_model_name == "gemini-3.6-flash"


async def test_code_question_gets_reasoning_model_and_more_thinking(orchestrator) -> None:
    from tests.conftest import FakeLLMProvider

    seen = []

    class Recorder(FakeLLMProvider):
        async def generate(self, messages, system_prompt="", temperature=None, max_tokens=None, model=None,
                           extended_thinking=False):
            seen.append((model, reasoning_effort()))
            return await super().generate(messages, system_prompt, temperature, max_tokens, model, extended_thinking)

    fake = Recorder(provider_name="gemini", text_responder=lambda *_: "Fixed code.")
    orchestrator.brain.register_provider("gemini", fake)
    orchestrator.brain.config.models.providers["gemini"].default_model = "gemini-3.5-flash-lite"
    orchestrator.brain.switch_model("gemini", "gemini-3.5-flash-lite", persist=False)
    orchestrator.config.settings.verification.enabled = False

    reply = await orchestrator.handle_message(text="Fix this python function bug: def f(x): return x/0",
                                              mode="balanced", force_multi_agent=False, skip_clarification=True)
    assert ("gemini-3.8-flash", "medium") in seen
    assert reply.model_requested == "gemini-3.8-flash"

    seen.clear()
    await orchestrator.handle_message(text="Tell me a short story about a cat", mode="balanced",
                                      force_multi_agent=False, skip_clarification=True)
    assert seen and all(model == "gemini-3.5-flash-lite" and effort == "low" for model, effort in seen)
