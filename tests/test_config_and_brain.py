"""Tests for configuration loading, live model switching, and Brain provider fallback."""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from pcp.brain.base import BrainNotConfiguredError, extract_thinking_and_answer
from pcp.brain.claude_provider import ClaudeProvider
from pcp.brain.gemini_provider import GeminiProvider
from pcp.brain.manager import BrainManager
from pcp.config.loader import ProviderConfig, load_config
from tests.conftest import FakeLLMProvider


def test_project_dotenv_overrides_existing_environment_variable(tmp_path, monkeypatch) -> None:
    (tmp_path / ".env").write_text("GEMINI_API_KEY=from-project-env\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "stale-process-value")

    load_config(tmp_path)

    assert os.environ["GEMINI_API_KEY"] == "from-project-env"


def test_model_status_reflects_environment_key(isolated_config, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    status = BrainManager(isolated_config).list_status()

    assert status["providers"]["gemini"]["configured"] is True


def test_default_model_and_output_token_configuration(isolated_config) -> None:
    assert isolated_config.models.active.provider == "gemini"
    assert isolated_config.models.active.model == "gemini-3.8-flash"
    gemini_config = isolated_config.models.providers["gemini"]
    assert gemini_config.default_model == "gemini-3.8-flash"
    assert gemini_config.temperature == 0.3
    assert gemini_config.max_output_tokens == 32768
    assert gemini_config.max_tokens == 32768


def test_vercel_runtime_paths_use_tmp_without_redirecting_project_config(
    isolated_config, monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("TMPDIR", str(tmp_path))

    isolated_config.ensure_runtime_dirs()

    assert isolated_config.resolve_path("data/pcp_state.db") == (
        tmp_path / "pi-core-power" / "data" / "pcp_state.db"
    )
    assert isolated_config.resolve_path("uploads/request.txt") == (
        tmp_path / "pi-core-power" / "uploads" / "request.txt"
    )
    assert isolated_config.resolve_path("outputs/result.txt") == (
        tmp_path / "pi-core-power" / "outputs" / "result.txt"
    )
    assert isolated_config.resolve_path("config/models.yaml") == (
        isolated_config.root_dir / "config" / "models.yaml"
    )
    assert (tmp_path / "pi-core-power" / "data").is_dir()


@pytest.mark.parametrize(
    "api_key",
    [
        "AQ.example",
        "AIza.example",
    ],
)
def test_gemini_provider_starts_with_standard_client(api_key, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", api_key)
    client_factory = Mock(return_value=object())
    monkeypatch.setattr("pcp.brain.gemini_provider.genai.Client", client_factory)
    provider = GeminiProvider(ProviderConfig(api_key_env="GEMINI_API_KEY"))

    provider._get_client()

    client_factory.assert_called_once_with(api_key=api_key)


async def test_gemini_retries_aq_key_in_vertex_mode_after_standard_403(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    standard_client = object()
    vertex_client = object()
    client_factory = Mock(side_effect=[standard_client, vertex_client])
    monkeypatch.setattr("pcp.brain.gemini_provider.genai.Client", client_factory)
    provider = GeminiProvider(ProviderConfig(api_key_env="GEMINI_API_KEY"))
    forbidden = RuntimeError("forbidden")
    forbidden.status_code = 403
    active_clients = []

    async def operation(client):
        active_clients.append(client)
        if client is standard_client:
            raise forbidden
        return "ok"

    assert await provider._call_with_client_fallback(operation) == "ok"
    assert active_clients == [standard_client, vertex_client]
    assert client_factory.call_args_list[0].kwargs == {"api_key": "AQ.example"}
    assert client_factory.call_args_list[1].kwargs == {"vertexai": True, "api_key": "AQ.example"}


async def test_gemini_retries_temporary_error_then_falls_back_to_flash(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    temporary_error = RuntimeError("service unavailable")
    temporary_error.status_code = 503
    response = SimpleNamespace(text="Recovered", usage_metadata=None)
    generate_content = AsyncMock(side_effect=[temporary_error, temporary_error, response])
    provider = GeminiProvider(
        ProviderConfig(
            api_key_env="GEMINI_API_KEY",
            default_model="gemini-3.6-flash",
            available_models=["gemini-3.6-flash", "gemini-3.8-flash"],
        )
    )
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr("pcp.brain.gemini_provider.asyncio.sleep", AsyncMock())

    result = await provider.generate([{"role": "user", "content": "test"}])

    assert result.content == "Recovered"
    assert result.model == "gemini-3.8-flash"
    assert [call.kwargs["model"] for call in generate_content.await_args_list] == [
        "gemini-3.6-flash",
        "gemini-3.6-flash",
        "gemini-3.8-flash",
    ]


async def test_gemini_rate_limit_falls_back_from_pro_to_flash(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    rate_limit = RuntimeError("rate limited")
    rate_limit.status_code = 429
    response = SimpleNamespace(text="Recovered with flash", usage_metadata=None)
    generate_content = AsyncMock(side_effect=[rate_limit, rate_limit, response])
    provider = GeminiProvider(
        ProviderConfig(
            api_key_env="GEMINI_API_KEY",
            default_model="gemini-4-argon",
            available_models=["gemini-4-argon", "gemini-3.8-flash", "gemini-3.6-flash"],
        )
    )
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr("pcp.brain.gemini_provider.asyncio.sleep", AsyncMock())

    result = await provider.generate([{"role": "user", "content": "test"}])

    assert result.model == "gemini-3.8-flash"
    assert [call.kwargs["model"] for call in generate_content.await_args_list] == [
        "gemini-4-argon",
        "gemini-4-argon",
        "gemini-3.8-flash",
    ]


async def test_gemini_404_falls_back_to_gemini_3_flash(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    not_found = RuntimeError("404 NOT_FOUND")
    not_found.status_code = 404
    flash_not_found = RuntimeError("404 NOT_FOUND")
    flash_not_found.status_code = 404
    response = SimpleNamespace(text="Recovered with flash lite", usage_metadata=None)
    generate_content = AsyncMock(side_effect=[not_found, flash_not_found, flash_not_found, response])
    provider = GeminiProvider(
        ProviderConfig(
            api_key_env="GEMINI_API_KEY",
            default_model="gemini-4-argon",
            available_models=["gemini-3.8-flash", "gemini-3.6-flash", "gemini-4-argon"],
        )
    )
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))

    result = await provider.generate([{"role": "user", "content": "test"}])

    assert result.content == "Recovered with flash lite"
    assert result.model == "gemini-3.1-flash-lite"
    assert [call.kwargs["model"] for call in generate_content.await_args_list] == [
        "gemini-4-argon",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.1-flash-lite",
    ]


async def test_gemini_3_flash_404_falls_back_to_verified_flash_lite(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    not_found = RuntimeError("404 NOT_FOUND")
    not_found.status_code = 404
    flash_not_found = RuntimeError("404 NOT_FOUND")
    flash_not_found.status_code = 404
    response = SimpleNamespace(text="Recovered", usage_metadata=None)
    generate_content = AsyncMock(side_effect=[not_found, flash_not_found, response])
    provider = GeminiProvider(
        ProviderConfig(
            api_key_env="GEMINI_API_KEY",
            default_model="gemini-3.6-flash",
            available_models=["gemini-3.6-flash", "gemini-4-argon", "gemini-3.1-flash-lite"],
        )
    )
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))

    result = await provider.generate([{"role": "user", "content": "test"}])

    assert result.content == "Recovered"
    assert result.model == "gemini-3.1-flash-lite"
    assert [call.kwargs["model"] for call in generate_content.await_args_list] == [
        "gemini-3.6-flash",
        "gemini-3.8-flash",
        "gemini-3.1-flash-lite",
    ]


async def test_gemini_stream_404_falls_back_before_emitting_tokens(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    not_found = RuntimeError("404 NOT_FOUND")
    not_found.status_code = 404

    async def stream_for_model(**kwargs):
        if kwargs["model"] == "gemini-4-argon":
            raise not_found
        yield SimpleNamespace(text="Recovered ")
        yield SimpleNamespace(text="with flash.")

    generate_content_stream = Mock(side_effect=stream_for_model)
    provider = GeminiProvider(
        ProviderConfig(
            api_key_env="GEMINI_API_KEY",
            default_model="gemini-4-argon",
            available_models=["gemini-3.6-flash", "gemini-4-argon"],
        )
    )
    provider._client = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate_content_stream))
    )
    tokens = []

    async def collect(token: str) -> None:
        tokens.append(token)

    response = await provider.generate_stream(
        [{"role": "user", "content": "test"}],
        on_token=collect,
    )

    assert response.content == "Recovered with flash."
    assert response.model == "gemini-3.8-flash"
    assert tokens == ["Recovered ", "with flash."]


async def test_gemini_stream_emits_incremental_chunks(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")

    async def stream_chunks(**_kwargs):
        yield SimpleNamespace(text="Hello ")
        yield SimpleNamespace(text="there.")

    generate_content_stream = Mock(side_effect=stream_chunks)
    provider = GeminiProvider(ProviderConfig(api_key_env="GEMINI_API_KEY"))
    provider._client = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate_content_stream))
    )
    tokens = []

    async def collect(token: str) -> None:
        tokens.append(token)

    response = await provider.generate_stream(
        [{"role": "user", "content": "Say hello"}],
        on_token=collect,
    )

    assert tokens == ["Hello ", "there."]
    assert response.content == "Hello there."


async def test_gemini_stream_awaits_coroutine_returning_async_iterator(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")

    async def stream_chunks():
        yield SimpleNamespace(text="Chunk ")
        yield SimpleNamespace(text="streamed.")

    async def generate_content_stream(**kwargs):
        assert kwargs["model"] == "gemini-3.8-flash"
        return stream_chunks()

    provider = GeminiProvider(ProviderConfig(api_key_env="GEMINI_API_KEY"))
    provider._client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content_stream=generate_content_stream)
        )
    )
    tokens = []

    async def collect(token: str) -> None:
        tokens.append(token)

    response = await provider.generate_stream(
        [{"role": "user", "content": "Test async SDK wrapper"}],
        on_token=collect,
    )

    assert tokens == ["Chunk ", "streamed."]
    assert response.content == "Chunk streamed."


def test_model_switching_persists_to_yaml(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    assert brain.active_provider_name == "gemini"

    switched = brain.switch_model("claude", "claude-sonnet-5-6", persist=True)
    assert switched == {"provider": "claude", "model": "claude-sonnet-5-6"}

    reloaded = load_config(isolated_config.root_dir)
    assert reloaded.models.active.provider == "claude"
    assert reloaded.models.active.model == "claude-sonnet-5-6"


def test_switch_invalid_provider_raises(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    with pytest.raises(ValueError, match="not found"):
        brain.switch_model("unknown_provider", "m1")


async def test_brain_fallback_when_primary_fails(isolated_config) -> None:
    brain = BrainManager(isolated_config)
    brain.register_provider("gemini", FakeLLMProvider("gemini", configured=True, should_fail=True))
    brain.register_provider(
        "openai",
        FakeLLMProvider(
            "openai",
            configured=True,
            text_responder=lambda _m, _s: "<thinking>Fallback reasoning</thinking><answer>Recovered via OpenAI</answer>",
        ),
    )

    resp = await brain.generate([{"role": "user", "content": "Hello"}])
    assert resp.provider == "openai"
    assert resp.content == "Recovered via OpenAI"
    assert resp.thinking == "Fallback reasoning"


async def test_brain_raises_when_no_provider_configured(isolated_config, monkeypatch) -> None:
    for var in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    brain = BrainManager(isolated_config)
    with pytest.raises(BrainNotConfiguredError):
        await brain.generate([{"role": "user", "content": "Hi"}])


async def test_brain_preserves_configured_provider_request_error(isolated_config, caplog) -> None:
    brain = BrainManager(isolated_config)
    brain.register_provider("gemini", FakeLLMProvider("gemini", configured=True, should_fail=True))

    with pytest.raises(RuntimeError, match="gemini simulated failure"):
        await brain.generate([{"role": "user", "content": "Hi"}])

    assert "LLM provider gemini failed" in caplog.text
    assert "gemini simulated failure" in caplog.text


def test_extract_thinking_and_answer_cleanly() -> None:
    raw = "<thinking>Step 1: 2+2=4\nStep 2: verify</thinking>\n<answer>The answer is 4.</answer>"
    thinking, answer = extract_thinking_and_answer(raw)
    assert "Step 1: 2+2=4" in thinking
    assert answer == "The answer is 4."


async def test_claude_extended_thinking_uses_native_mode_without_exposing_private_blocks(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    provider = ClaudeProvider(ProviderConfig(api_key_env="ANTHROPIC_API_KEY", default_model="claude-opus-5-6"))
    final = SimpleNamespace(
        content=[
            SimpleNamespace(type="thinking", thinking="private provider reasoning"),
            SimpleNamespace(
                type="text",
                text="<thinking>1. Check the request.\\n2. Verify the result.</thinking>"
                "<answer>Verified answer.</answer>",
            ),
        ],
        usage=SimpleNamespace(input_tokens=12, output_tokens=8),
        stop_reason="end_turn",
        model="claude-opus-5-6",
    )
    stream = MagicMock()
    stream.__aenter__.return_value.get_final_message = AsyncMock(return_value=final)
    start = Mock(return_value=stream)
    provider._client = SimpleNamespace(
        messages=SimpleNamespace(stream=start), beta=SimpleNamespace(messages=SimpleNamespace(stream=start))
    )

    response = await provider.generate(
        [{"role": "user", "content": "Answer carefully."}],
        system_prompt="Use a concise reasoning outline.",
        extended_thinking=True,
    )

    assert response.content == "Verified answer."
    assert response.thinking.startswith("1. Check")
    assert "private provider reasoning" not in response.thinking
    assert start.call_args.kwargs["thinking"] == {"type": "adaptive"}
    assert start.call_args.kwargs["output_config"] == {"effort": "high"}
    assert start.call_args.kwargs["fallbacks"] == "default"
    assert "temperature" not in start.call_args.kwargs


def _gemini(monkeypatch, generate_content, **config) -> GeminiProvider:
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.example")
    models = ["gemini-4-argon", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    provider = GeminiProvider(
        ProviderConfig(
            api_key_env="GEMINI_API_KEY", default_model=models[0], available_models=models, **config
        )
    )
    provider._client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content, generate_content_stream=generate_content)
        )
    )
    return provider


async def test_gemini_asks_for_a_missing_model_only_once(monkeypatch) -> None:
    asked = []

    async def answer(**kwargs):
        asked.append(kwargs["model"])
        if kwargs["model"] == "gemini-4-argon":
            error = RuntimeError("404 NOT_FOUND")
            error.status_code = 404
            raise error
        return SimpleNamespace(text="ok", usage_metadata=None)

    provider = _gemini(monkeypatch, answer)
    for _ in range(2):
        await provider.generate([{"role": "user", "content": "test"}])

    assert asked == ["gemini-4-argon", "gemini-3.8-flash", "gemini-3.8-flash"]


async def test_gemini_leaves_a_slow_model_and_tries_it_last_next_time(monkeypatch) -> None:
    asked = []

    async def answer(**kwargs):
        asked.append(kwargs["model"])
        if kwargs["model"] != "gemini-3.5-flash-lite":
            await asyncio.sleep(30)
        return SimpleNamespace(text="ok", usage_metadata=None)

    provider = _gemini(monkeypatch, answer, fallback_after_seconds=0)
    first = await provider.generate([{"role": "user", "content": "test"}])
    second = await provider.generate([{"role": "user", "content": "test"}])

    assert first.model == second.model == "gemini-3.5-flash-lite"
    assert asked[-1] == "gemini-3.5-flash-lite"
    assert provider._candidates("gemini-4-argon")[0] == "gemini-3.5-flash-lite"


async def test_gemini_stream_leaves_a_model_that_sends_nothing(monkeypatch) -> None:
    async def stream(**kwargs):
        if kwargs["model"] != "gemini-3.5-flash-lite":
            await asyncio.sleep(30)
        yield SimpleNamespace(text="ok")

    provider = _gemini(monkeypatch, Mock(side_effect=stream), fallback_after_seconds=0)
    response = await provider.generate_stream([{"role": "user", "content": "test"}], on_token=AsyncMock())

    assert (response.content, response.model) == ("ok", "gemini-3.5-flash-lite")


async def test_gemini_thinks_less_unless_asked(monkeypatch) -> None:
    provider = _gemini(monkeypatch, AsyncMock())
    quick = provider._generation_config("gemini-3.8-flash", "", None, None, False)
    deep = provider._generation_config("gemini-3.8-flash", "", None, None, True)

    assert quick.thinking_config.thinking_level.value == "LOW"
    assert deep.thinking_config is None


async def test_gemini_resends_without_a_refused_thinking_setting(monkeypatch) -> None:
    refused = RuntimeError("400 INVALID_ARGUMENT: thinking_level is not supported")
    refused.code = 400
    generate_content = AsyncMock(side_effect=[refused, SimpleNamespace(text="ok", usage_metadata=None)])
    provider = _gemini(monkeypatch, generate_content)

    result = await provider.generate([{"role": "user", "content": "test"}], model="gemini-3.8-flash")

    assert result.content == "ok"
    assert [bool(call.kwargs["config"].thinking_config) for call in generate_content.await_args_list] == [True, False]
