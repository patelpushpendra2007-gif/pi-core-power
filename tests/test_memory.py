"""Tests for Short-Term SQLite Memory and Permission-Gated ChromaDB Long-Term Memory."""

from __future__ import annotations

from pcp.memory.manager import MemoryManager
from pcp.memory.short_term import ShortTermMemory


def test_short_term_memory_persists_across_restarts(isolated_config) -> None:
    mgr = MemoryManager(isolated_config)
    mgr.record_turn("s1", "user", "Namaste PCP", language="hinglish")
    mgr.record_turn("s1", "assistant", "Namaste! Kaise madad kar sakta hoon?", language="hinglish")

    reopened = ShortTermMemory(isolated_config.resolve_path(isolated_config.settings.memory.sqlite_path))
    turns = reopened.get_recent_messages("s1")
    assert len(turns) == 2
    assert turns[0].content == "Namaste PCP"
    assert reopened.get_session_language("s1") == "hinglish"


def test_long_term_chromadb_requires_permission_and_supports_search(isolated_config) -> None:
    mgr = MemoryManager(isolated_config)

    # Implicit preference creates proposal, does NOT write to ChromaDB yet
    saved, proposals = mgr.process_memory_signals("I prefer concise Hinglish bullet points", user_id="u1", lang_code="hinglish")
    assert saved == []
    assert len(proposals) == 1
    assert mgr.long_term.list_memories("u1") == []

    # Approving writes to ChromaDB vector database
    approved_item = mgr.long_term.approve_proposal(proposals[0].proposal_id)
    assert approved_item is not None
    assert approved_item.consent_type == "approved_prompt"

    # Rejecting a second proposal ensures it is never saved
    _, prop2 = mgr.process_memory_signals("I live in Pune", user_id="u1", lang_code="en")
    assert len(prop2) == 1
    assert mgr.long_term.reject_proposal(prop2[0].proposal_id) is True

    # Semantic search returns approved preference, NOT rejected one
    results = mgr.long_term.search("Hinglish bullet style", user_id="u1", top_k=5)
    assert any("Hinglish bullet points" in r.content for r in results)
    assert all("Pune" not in r.content for r in results)

    # Explicit "remember that..." saves immediately with explicit consent
    exp_saved, exp_props = mgr.process_memory_signals("Remember that my target Python version is 3.12", user_id="u1")
    assert len(exp_saved) == 1 and exp_props == []
    assert exp_saved[0].consent_type == "explicit"

    # Delete works
    assert mgr.long_term.delete_memory(approved_item.id) is True
    remaining = mgr.long_term.list_memories("u1")
    assert len(remaining) == 1
