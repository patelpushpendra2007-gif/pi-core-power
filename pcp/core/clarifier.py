"""Ambiguity detector and targeted clarifying-question generator."""

from __future__ import annotations

import re

from pcp.core.types import Attachment, Message


_VAGUE_DEICTIC_ONLY = re.compile(
    r"^\s*(fix|solve|explain|check|convert|analyze|summarize|compare|translate|deploy|run|build|make|do)\s+"
    r"(this|that|it|them|these|those|this one|isey|isko|usko)\s*[.?!]*$",
    re.I,
)

_MISSING_FILE_REF = re.compile(
    r"\b(this|the|attached|my)\s+(file|pdf|document|doc|docx|excel|xlsx|sheet|spreadsheet|csv|image|photo|screenshot|audio)\b",
    re.I,
)

_UNDERSPECIFIED_CONVERSION = re.compile(
    r"^\s*convert\s+\d+(?:\.\d+)?\s*[.?!]*$",
    re.I,
)

_UNDERSPECIFIED_BROAD = re.compile(
    r"^\s*(build an app|make a website|write code|help me with my project|analyze data|compare them)\s*[.?!]*$",
    re.I,
)


class AmbiguityClarifier:
    """Detects underspecified or ambiguous user requests and asks concise clarifications."""

    def inspect(
        self,
        text: str,
        attachments: list[Attachment] | None = None,
        recent_history: list[Message] | None = None,
    ) -> tuple[bool, list[str]]:
        """Return (is_ambiguous, list_of_clarifying_questions)."""
        attachments = attachments or []
        recent_history = recent_history or []
        cleaned = (text or "").strip()

        if not cleaned:
            return True, ["Could you tell me what you'd like help with?"]

        # 1. Mentions an attached file/image/audio when none was provided and none in recent turns
        if _MISSING_FILE_REF.search(cleaned) and not attachments and not self._has_recent_context(recent_history):
            return True, [
                "It looks like you're referring to a file, image, or audio clip, but none is attached yet. "
                "Could you attach/upload it or share the file path?"
            ]

        # 2. Pure deictic phrase ("fix it", "summarize this") with no prior conversation context
        if _VAGUE_DEICTIC_ONLY.match(cleaned) and not attachments and len(recent_history) == 0:
            return True, [
                "Could you share what specifically you want me to work on (for example, the text, code snippet, or file)?"
            ]

        # 3. Bare numeric conversion ("convert 100")
        if _UNDERSPECIFIED_CONVERSION.match(cleaned):
            return True, [
                "Which source and target units or currencies would you like to convert between (e.g., 100 USD to INR, or 100 km to miles)?"
            ]

        # 4. Very broad project prompt with zero requirements
        if _UNDERSPECIFIED_BROAD.match(cleaned):
            return True, [
                "Happy to help! Could you share a bit more detail — what goal, tech stack or format, and key features do you want?"
            ]

        return False, []

    def localize_questions(self, questions: list[str], lang_code: str) -> str:
        """Format clarifying questions cleanly in the user's language."""
        if not questions:
            return ""
        if lang_code == "hi":
            header = "सटीक उत्तर देने के लिए कृपया थोड़ा स्पष्ट करें:"
            if "file" in questions[0].lower():
                return f"{header}\n- कृपया संबंधित फ़ाइल/इमेज अटैच करें या उसका पाथ साझा करें।"
            return f"{header}\n" + "\n".join(f"- {q}" for q in questions)
        if lang_code == "hinglish":
            header = "Sahi aur accurate madad ke liye ek chhota sa clarification chahiye:"
            if "file" in questions[0].lower():
                return f"{header}\n- Aapne file/image mention ki hai par abhi attach nahi hai — please upload karein ya file path batayein."
            return f"{header}\n" + "\n".join(f"- {q}" for q in questions)
        if len(questions) == 1:
            return questions[0]
        return "To make sure I give you the most accurate answer, could you clarify:\n" + "\n".join(
            f"- {q}" for q in questions
        )

    @staticmethod
    def _has_recent_context(history: list[Message]) -> bool:
        return any(
            len(msg.content) > 40 or bool(msg.metadata.get("attachments"))
            for msg in history[-4:]
        )
