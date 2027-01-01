"""Tests for upgraded CTF tools, ctf-solver skill, and instant CTF pre-triage."""

from __future__ import annotations

import base64
import json

from pcp.agents.code_agent import CodeAgent
from pcp.core.access import Access, reset_access, set_access
from pcp.tools.ctf_tools import (
    analyze_web_snippet,
    auto_decode,
    identify_hash,
    index_of_coincidence,
    inspect_jwt,
    keyed_decrypt,
    scan_patterns,
    solve_rsa,
    triage,
)
from tests.conftest import FakeLLMProvider


def test_ctf_solver_skill_loads_and_matches_ctf_queries(orchestrator) -> None:
    skill = orchestrator.skills.get("ctf-solver")
    assert skill is not None
    assert "Verified Result / Flag" in skill.body
    matches = orchestrator.skills.select("Help me decode this CTF base64 flag")
    assert any(s.name == "ctf-solver" for s in matches)


def test_auto_decode_handles_new_encodings_and_prioritizes_real_flags() -> None:
    # Nested Base64 -> Hex -> flag{hello}
    res = auto_decode(b"NjY2YzYxNjc3YjY4NjU2YzZjNmY3ZA==")
    assert res and "flag{hello}" in res[0]["text"]

    # HTML entities
    ent_res = auto_decode(b"&#102;&#108;&#97;&#103;&#123;&#101;&#110;&#116;&#125;")
    assert any("flag{ent}" in r["text"] for r in ent_res)

    # Rail fence keyed decrypt & Affine keyed decrypt
    assert keyed_decrypt(b"WECRLTEERDSOEEFEAOCAIVDEN", "3", "railfence").decode() == "WEAREDISCOVEREDFLEEATONCE"
    assert keyed_decrypt(b"IHHWVC SWFRCP", "5,8", "affine").decode() == "AFFINE CIPHER"

    # Hex-keyed XOR
    ct = bytes(b ^ 0x42 for b in b"flag{xor_hex_key}")
    assert keyed_decrypt(ct, "42", "xor", key_is_hex=True).decode() == "flag{xor_hex_key}"

    # IoC distinguishes English-like text from random characters
    english = "the quick brown fox jumps over the lazy dog and repeats the letters of english text"
    assert index_of_coincidence(english) >= 0.045


def test_jwt_inspect_flags_security_issues_and_extracts_flags() -> None:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "kid": "../../etc/passwd"}).encode()).rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps({"sub": "user", "note": "flag{jwt_ok}"}).encode()).rstrip(b"=").decode()
    report = inspect_jwt(f"{header}.{payload}.")
    assert report["header"]["alg"] == "none"
    assert report["signature_present"] is False
    assert "flag{jwt_ok}" in report["flags"]
    assert any("none" in w.lower() for w in report["warnings"])
    assert any("kid" in w.lower() for w in report["warnings"])
    assert any("exp" in w.lower() for w in report["warnings"])


def test_hash_identify_and_pattern_scan_and_web_analyze() -> None:
    assert "MD5" in identify_hash("d41d8cd98f00b204e9800998ecf8427e")
    assert "Apache APR1" in identify_hash("$apr1$salt$hashvalue")

    blob = "token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.sig hash=d41d8cd98f00b204e9800998ecf8427e b64=ZmxhZ3t0ZXN0fQ=="
    scanned = scan_patterns(blob)
    assert len(scanned["jwts"]) == 1
    assert any(h["types"][0] == "MD5" for h in scanned["hashes"])
    assert any(d["decoded"] == "flag{test}" for d in scanned["base64_decoded"])

    web_res = analyze_web_snippet("<script>document.body.innerHTML = x; eval(y);</script><!-- flag{html} -->")
    assert "flag{html}" in web_res["flags"]
    cats = {f["category"] for f in web_res["findings"]}
    assert "HTML comment" in cats
    assert "JS dynamic exec" in cats
    assert "DOM XSS sink" in cats


def test_triage_detects_extension_mismatch_and_pollard_rho_rsa() -> None:
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16 + b"IEND\xaeB`\x82extra"
    report = triage(png_bytes, filename="photo.jpg")
    assert any("mismatch" in n.lower() for n in report["notes"])
    assert any("follow the PNG end marker" in n for n in report["notes"])

    # RSA with medium primes (beyond small trial division of 100k -> caught by Fermat/Pollard rho)
    p, q, e = 1000003, 1000033, 65537
    m = 13371337
    how, solved = solve_rsa(p * q, e, pow(m, e, p * q))
    assert solved == m
    assert "p=" in how


async def test_new_ctf_tools_are_allowed_for_guests(orchestrator) -> None:
    reset = set_access(Access(owner=False, guest_id="b" * 32))
    try:
        names = {tool["name"] for tool in orchestrator.tools.available_tools()}
        for tool_name in ("ctf_decode", "ctf_cipher", "jwt_inspect", "ctf_pattern_scan", "ctf_web_analyze", "hash_identify"):
            assert tool_name in names
        r_hash, _ = await orchestrator.tools.invoke("hash_identify", value="d41d8cd98f00b204e9800998ecf8427e")
        assert r_hash.success and "hashcat -m 0" in r_hash.text
        r_cipher, _ = await orchestrator.tools.invoke("ctf_cipher", text="hello", op="base64")
        assert r_cipher.success and r_cipher.text == "aGVsbG8="
    finally:
        reset_access(reset)


async def test_code_agent_ctf_pre_triage_injects_verified_findings(orchestrator) -> None:
    provider = FakeLLMProvider(
        "gemini",
        json_responder=lambda _m, _s: {"note": "Done", "calls": [], "done": True, "answer": "Verified: flag{test}"},
    )
    orchestrator.brain.register_provider("gemini", provider)
    agent = CodeAgent(orchestrator.brain, orchestrator.tools)
    res = await agent.run("Decode this base64: ZmxhZ3t0ZXN0fQ==", mode="ctf")
    assert "flag{test}" in res.answer
    assert any(t.tool_name == "ctf_decode" and t.success for t in res.traces)
    assert any(s.agent_name == "CTF solver" and "pre-triage" in s.action.lower() for s in res.steps)
    assert any("CTF Pre-Triage Findings" in m["content"] for call in provider.calls for m in call["messages"])


def test_ctf_master_playbook_skill_loads_and_routes(orchestrator) -> None:
    skill = orchestrator.skills.get("ctf-master-playbook")
    assert skill is not None
    assert skill.category == "CTF"
    for repo in (
        "Ignitetechnologies/Privilege-Escalation",
        "Ignitetechnologies/Vulnhub-CTF-Writeups",
        "Adamkadaban/CTFs",
        "susers/Writeups",
        "perfectblue/ctf-writeups",
        "Dvd848/CTFs",
        "mito753/Kernel-Exploit-Dojo",
        "The-Viper-One/Pentest-Everything",
    ):
        assert repo in skill.body

    for prompt in (
        "Explain Linux privilege escalation auditing in my VulnHub lab",
        "How do KASLR and SMEP kernel mitigation checks work?",
        "Give me an AWD attack defense writeup template",
        "OSCP Active Directory lab checklist please",
    ):
        selected = orchestrator.skills.select(prompt)
        assert any(s.name == "ctf-master-playbook" for s in selected), prompt

    # Must not hijack unrelated general prompts
    assert orchestrator.skills.select("Hello") == []
    assert orchestrator.skills.select("Resume the last task") == []


def test_ppp_pwning_ctf_skills_load_and_route(orchestrator) -> None:
    expected = {
        "ppp-ctf-crypto": "Analyze this xorshift PRNG and ZKP cryptosystem",
        "ppp-ctf-reversing": "Build a disassembler for this clemency custom vm bytecode",
        "ppp-ctf-web": "Check urlcheck parser differential and ssrf in this snippet",
        "ppp-ctf-forensics-aerospace": "Decode this hackasat telemetry bit flip packet framing",
        "ppp-ctf-pwn-architecture": "Audit relro stack canary compile protections on hardenedredis",
        "ppp-ctf-organizer": "How do I run a ctf with xinetd challenge isolation?",
    }
    for name, prompt in expected.items():
        skill = orchestrator.skills.get(name)
        assert skill is not None, f"Missing skill {name}"
        assert skill.category == "CTF"
        selected = orchestrator.skills.select(prompt)
        assert any(s.name == name for s in selected), f"{name} did not match: {prompt}"


def test_ctf_wiki_skills_load_and_route(orchestrator) -> None:
    expected = {
        "ctf-wiki-android": "Analyze this androidmanifest apk smali using jadx",
        "ctf-wiki-blockchain": "Audit this solidity smart contract for reentrancy and delegatecall",
        "ctf-wiki-ai-security": "Explain adversarial example and prompt injection defense in ai security",
        "ctf-wiki-ics-scada": "Analyze modbus and s7comm traffic in this ics scada pcap",
        "ctf-wiki-asm-executable": "Compare arm64 and risc-v calling convention and elf header plt got",
        "ctf-wiki-crypto-fundamentals": "Check ctr nonce reuse and ecb cbc padding oracle in this block cipher",
        "ctf-wiki-reverse-patterns": "I found tea xtea and aes sbox constants inside this dotnet reverse binary",
        "ctf-wiki-misc-forensics": "Check png ihdr zip crc32 and audio spectrogram with volatility",
        "ctf-wiki-web-pwn-overview": "Explain php type juggling csrf ssrf and iot firmware hardening",
    }
    for name, prompt in expected.items():
        skill = orchestrator.skills.get(name)
        assert skill is not None, f"Missing skill {name}"
        assert skill.category == "CTF"
        selected = orchestrator.skills.select(prompt)
        assert any(s.name == name for s in selected), f"{name} did not match: {prompt}"

    assert orchestrator.skills.select("Hello") == []
    assert orchestrator.skills.select("Resume the last task") == []


def test_ctf_web_coach_skill_loads_and_routes(orchestrator) -> None:
    skill = orchestrator.skills.get("ctf-web-coach")
    assert skill is not None
    assert skill.category == "CTF"
    for marker in (
        "Scope & Authorization Gate",
        "Attack Surface Table",
        "[OBSERVED]",
        "Hard Refusals",
    ):
        assert marker in skill.body

    for prompt in (
        "Start web ctf coach in hint mode for my picoCTF web challenge",
        "Help me build an attack surface table for this PortSwigger lab",
        "Walk me through this DVWA source to sink review in guided mode",
    ):
        selected = orchestrator.skills.select(prompt)
        assert any(s.name == "ctf-web-coach" for s in selected), prompt

    assert orchestrator.skills.select("Hello") == []
    assert orchestrator.skills.select("Resume the last task") == []

