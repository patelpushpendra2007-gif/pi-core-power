"""Voice Input (STT) and Voice Output (TTS) tools supporting Hindi, Hinglish, English + 25 languages."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import edge_tts

from pcp.brain.manager import BrainManager
from pcp.config.loader import PCPConfig
from pcp.core.language import SUPPORTED_LANGUAGES
from pcp.tools.base import BaseTool, ToolResult


class VoiceSTTTool(BaseTool):
    """Speech-to-Text transcription via OpenAI Whisper or Gemini multimodal audio."""

    name = "voice_stt"
    category = "voice"
    description = "Transcribe an audio file (.wav, .mp3, .webm, .ogg, .m4a) into text."
    parameters_schema = {
        "type": "object",
        "properties": {
            "audio_path": {"type": "string", "description": "Path to audio file"},
            "language": {"type": "string", "description": "Optional language code hint (en, hi, es, etc.)"},
        },
        "required": ["audio_path"],
    }

    def __init__(self, brain: BrainManager) -> None:
        self.brain = brain

    async def execute(self, audio_path: str = "", language: str | None = None, **_: Any) -> ToolResult:
        path = Path(audio_path)
        if not audio_path.strip() or not path.exists():
            return ToolResult(success=False, error=f"Audio file not found: '{audio_path}'.")

        errors: list[str] = []
        for prov_name in ("openai", "gemini"):
            prov = self.brain.providers.get(prov_name)
            if prov and prov.is_configured():
                try:
                    transcript = await prov.transcribe_audio(path, language=language)
                    return ToolResult(
                        success=True,
                        text=transcript,
                        data={"transcript": transcript, "provider": prov_name, "language": language or "auto"},
                    )
                except Exception as exc:
                    errors.append(f"{prov_name}: {exc}")

        return ToolResult(
            success=False,
            error=(
                "Speech-to-text requires OPENAI_API_KEY (Whisper) or GEMINI_API_KEY, "
                "or you can use the Web UI browser microphone. Details: " + "; ".join(errors or ["no key configured"])
            ),
        )


class VoiceTTSTool(BaseTool):
    """Multilingual Neural Text-to-Speech via edge-tts (works free) or OpenAI TTS."""

    name = "voice_tts"
    category = "voice"
    description = "Convert text into spoken audio (.mp3) using multilingual neural voices (Hindi, English, etc.)."
    parameters_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Text to synthesize as speech"},
            "language": {"type": "string", "default": "en"},
            "voice": {"type": "string", "description": "Optional voice ID override (e.g. hi-IN-SwaraNeural)"},
            "filename": {"type": "string", "description": "Optional output MP3 filename"},
        },
        "required": ["text"],
    }

    def __init__(self, config: PCPConfig, brain: BrainManager | None = None) -> None:
        self.config = config
        self.brain = brain

    async def execute(
        self,
        text: str = "",
        language: str = "en",
        voice: str = "",
        filename: str = "",
        **_: Any,
    ) -> ToolResult:
        cleaned = (text or "").strip()
        if not cleaned:
            return ToolResult(success=False, error="Text for speech synthesis cannot be empty.")

        safe_name = Path(filename).name if filename else f"pcp_tts_{str(uuid4())[:8]}.mp3"
        if not safe_name.lower().endswith(".mp3"):
            safe_name += ".mp3"
        out_path = self.config.resolve_path(self.config.settings.system.outputs_dir) / "audio" / safe_name
        out_path.parent.mkdir(parents=True, exist_ok=True)

        chosen_voice = voice or self._resolve_voice(language)
        backend = self.config.settings.voice.default_tts_backend

        if backend == "openai" and self.brain and "openai" in self.brain.providers and self.brain.providers["openai"].is_configured():
            try:
                openai_prov = self.brain.providers["openai"]
                await openai_prov.synthesize_speech(cleaned, out_path)  # type: ignore[attr-defined]
                return ToolResult(
                    success=True,
                    text=f"Speech synthesized via OpenAI TTS to {out_path}",
                    data={"path": str(out_path), "backend": "openai"},
                    artifacts=[str(out_path)],
                )
            except Exception:
                pass

        try:
            communicate = edge_tts.Communicate(cleaned, chosen_voice)
            await communicate.save(str(out_path))
            return ToolResult(
                success=True,
                text=f"Speech synthesized ({chosen_voice}) to {out_path}",
                data={"path": str(out_path), "voice": chosen_voice, "backend": "edge-tts"},
                artifacts=[str(out_path)],
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"TTS synthesis failed: {exc}")

    def _resolve_voice(self, language: str) -> str:
        lang = (language or "en").lower()
        configured = self.config.settings.voice.default_voices.get(lang)
        if configured:
            return configured
        if lang in SUPPORTED_LANGUAGES:
            return SUPPORTED_LANGUAGES[lang].tts_voice
        return "en-IN-NeerjaNeural"
