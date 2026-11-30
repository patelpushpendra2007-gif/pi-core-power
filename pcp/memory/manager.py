"""Unified Memory Manager coordinating Short-Term + Consent-Gated Long-Term Memory."""

from __future__ import annotations

import re

from pcp.config.loader import PCPConfig
from pcp.core.types import MemoryItem, MemoryProposal, Message
from pcp.memory.long_term import LongTermMemory
from pcp.memory.short_term import ShortTermMemory


_EXPLICIT_REMEMBER = re.compile(
    r"^\s*(?:please\s+)?(?:remember(?:\s+that)?|note(?:\s+that)?|save\s+this|"
    r"yaad\s+rakhna(?:\s+ki)?|yaad\s+rakho(?:\s+ki)?)\s+(.+)$",
    re.I,
)

_IMPLICIT_PREFERENCE_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"\b(?:i prefer|always reply in|please always|mujhe\s+.*\s+pasand hai|hamesha\s+.*\s+mein\s+bolo)\b(.{3,120})", re.I),
        "preference",
        "Detected communication or workflow preference",
    ),
    (
        re.compile(r"\b(?:my name is|i am a|i work as|i live in|main\s+.*\s+hoon|mera naam)\b(.{2,100})", re.I),
        "profile",
        "Detected personal profile detail",
    ),
    (
        re.compile(r"\b(?:my favorite|i usually use|our stack is|we use)\b(.{3,100})", re.I),
        "preference",
        "Detected tooling or stack preference",
    ),
)


class MemoryManager:
    """High-level coordinator for conversation history and consent-gated long-term memory."""

    def __init__(self, config: PCPConfig) -> None:
        mem_cfg = config.settings.memory
        self.require_permission = mem_cfg.require_permission_for_long_term
        self.short_term = ShortTermMemory(
            db_path=config.resolve_path(mem_cfg.sqlite_path),
            max_turns=mem_cfg.short_term_max_turns,
            token_budget=mem_cfg.short_term_token_budget,
        )
        self.long_term = LongTermMemory(
            chroma_dir=config.resolve_path(mem_cfg.chroma_dir),
            state_db_path=config.resolve_path(mem_cfg.sqlite_path),
            collection_name=mem_cfg.chroma_collection,
        )
        self.top_k = mem_cfg.long_term_top_k

    def record_turn(self, session_id: str, role: str, content: str, language: str = "en", user_id: str = "default", metadata: dict | None = None) -> None:
        self.short_term.add_message(
            session_id=session_id,
            user_id=user_id,
            message=Message(
                role=role,  # type: ignore[arg-type]
                content=content,
                language=language,
                metadata=metadata or {},
            ),
        )

    def get_context(
        self,
        session_id: str,
        query: str,
        user_id: str = "default",
        project_user_id: str | None = None,
    ) -> tuple[list[Message], list[MemoryItem]]:
        recent = self.short_term.get_recent_messages(session_id)
        memories = self.long_term.search(query=query, user_id=user_id, top_k=self.top_k)
        if project_user_id and project_user_id != user_id:
            memories.extend(
                self.long_term.search(
                    query=query,
                    user_id=project_user_id,
                    top_k=self.top_k,
                )
            )
        return recent, memories

    def process_memory_signals(
        self,
        user_text: str,
        user_id: str = "default",
        lang_code: str = "en",
    ) -> tuple[list[MemoryItem], list[MemoryProposal]]:
        """Detect explicit save commands or propose permission-gated preference saves."""
        saved: list[MemoryItem] = []
        proposals: list[MemoryProposal] = []
        cleaned = (user_text or "").strip()
        if not cleaned:
            return saved, proposals

        # 1. Explicit instruction ("remember that...", "yaad rakhna...")
        explicit_match = _EXPLICIT_REMEMBER.match(cleaned)
        if explicit_match:
            fact = explicit_match.group(1).strip().rstrip(".")
            if len(fact) >= 3:
                existing = {m.content.lower() for m in self.long_term.list_memories(user_id)}
                if fact.lower() not in existing:
                    item = self.long_term.save_memory(
                        user_id=user_id,
                        content=fact,
                        category="user_note",
                        consent_type="explicit",
                    )
                    saved.append(item)
            return saved, proposals

        # 2. Implicit preference/profile statement -> propose with permission
        existing_texts = {m.content.lower() for m in self.long_term.list_memories(user_id)}
        pending_texts = {p.content.lower() for p in self.long_term.list_pending_proposals(user_id)}

        for pattern, category, reason in _IMPLICIT_PREFERENCE_PATTERNS:
            if pattern.search(cleaned):
                candidate = cleaned.strip()
                if len(candidate) > 180:
                    candidate = candidate[:180].rsplit(" ", 1)[0] + "..."
                lowered = candidate.lower()
                if lowered in existing_texts or lowered in pending_texts:
                    break
                if self.require_permission:
                    prompt_text = self._localized_consent_prompt(candidate, lang_code)
                    proposals.append(
                        self.long_term.create_proposal(
                            user_id=user_id,
                            content=candidate,
                            category=category,
                            reason=reason,
                            prompt_text=prompt_text,
                        )
                    )
                else:
                    saved.append(
                        self.long_term.save_memory(
                            user_id=user_id,
                            content=candidate,
                            category=category,
                            consent_type="explicit",
                        )
                    )
                break

        return saved, proposals

    @staticmethod
    def _localized_consent_prompt(candidate: str, lang_code: str) -> str:
        if lang_code == "hi":
            return f"क्या मैं भविष्य की बातचीत के लिए यह जानकारी याद रखूँ? \"{candidate}\""
        if lang_code == "hinglish":
            return f"Kya main future chats ke liye yeh preference yaad rakh loon? \"{candidate}\""
        return f"Would you like me to remember this preference for future chats? \"{candidate}\""
