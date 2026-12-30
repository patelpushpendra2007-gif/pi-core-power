from __future__ import annotations

import ipaddress
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent import writeup
from app.api.ws import AuditFilter
from app.llm.config import load
from app.models import now
from app.rag.chunk import chunk_markdown, front_matter
from app.rag.embed import HashingEmbedder
from app.rag.store import KnowledgeStore
from app.sandbox.base import SandboxError
from app.sandbox.targets import parse, refusal, resolve
from app.storage import safe_filename

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sandbox" / "forge"))


# --- egress allowlist ----------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("chal.example.com:1337", ("chal.example.com", 1337)), ("nc chal.example.com 9001", ("chal.example.com", 9001)),
    ("https://a.example.com/x?y=1", ("a.example.com", 443)), ("http://10.10.10.5:8080/", ("10.10.10.5", 8080))])
def test_parse_target(text, expected):
    assert parse(text) == expected


@pytest.mark.parametrize("text", ["example.com", "10.0.0.0/24:80", "*.example.com:80", "a.com:1-1000", "a.com:0",
                                  "a.com:70000", "a b:c:80", "-x.com:80", "a.com;id:80", "$(id):80"])
def test_parse_target_rejects(text):
    with pytest.raises(SandboxError):
        parse(text)


def test_refused_addresses():
    docker = [ipaddress.ip_network("172.17.0.0/16")]
    for ip in ("127.0.0.1", "0.0.0.0", "169.254.169.254", "224.0.0.1", "172.17.0.1", "::1"):
        assert refusal(ip, docker), ip
    for ip in ("10.10.11.5", "192.168.56.101", "93.184.216.34"):
        assert refusal(ip, docker) is None


async def test_localhost_by_name_is_refused():
    with pytest.raises(SandboxError, match="CTF-Forge machine"):
        await resolve("localhost", 80, [], "localhost")


# --- storage and archives ----------------------------------------------------------
@pytest.mark.parametrize("name,expected", [
    ("../../etc/passwd", "passwd"), ("C:\\x\\evil.exe", "evil.exe"), ("-rf", "rf"), (".bashrc", "bashrc"),
    ("a\nb.txt", "ab.txt"), ("", "file"), ("work", "work_"), ("ok name.zip", "ok name.zip")])
def test_safe_filename(name, expected):
    assert safe_filename(name) == expected


def test_long_filename():
    assert len(safe_filename("é" * 400 + ".tar.gz").encode()) <= 180


def test_extract_normal_and_traversal(tmp_path):
    from extract import extract
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.writestr("dir/a.txt", "hello")
        z.writestr("../evil.txt", "no")
        z.writestr("/abs.txt", "no")
    result = extract(tmp_path / "a.zip", tmp_path / "out")
    assert [Path(f).name for f in result.files] == ["a.txt"] and len(result.skipped) == 2
    assert not (tmp_path / "evil.txt").exists() and result.error is None


def test_zip_bomb_guard(tmp_path):
    from extract import MB, Limits, extract
    with zipfile.ZipFile(tmp_path / "bomb.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("zeros", b"\0" * (30 * MB))
    result = extract(tmp_path / "bomb.zip", tmp_path / "out", Limits(ratio_floor=5 * MB))
    assert "ratio" in result.error and not (tmp_path / "out").exists()
    result = extract(tmp_path / "bomb.zip", tmp_path / "out", Limits(total_bytes=10 * MB))
    assert "over the limit" in result.error
    with zipfile.ZipFile(tmp_path / "many.zip", "w") as z:
        for i in range(60):
            z.writestr(str(i), "x")
    assert "60 files" in extract(tmp_path / "many.zip", tmp_path / "out", Limits(entries=50)).error


def test_tar_links_are_skipped(tmp_path):
    import io
    import tarfile

    from extract import extract
    with tarfile.open(tmp_path / "a.tgz", "w:gz") as t:
        link = tarfile.TarInfo("link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
        info = tarfile.TarInfo("ok")
        info.size = 2
        t.addfile(info, io.BytesIO(b"hi"))
    result = extract(tmp_path / "a.tgz", tmp_path / "out")
    assert [Path(f).name for f in result.files] == ["ok"] and "link" in result.skipped[0]


# --- terminal audit ------------------------------------------------------------
def test_audit_filter_handles_split_sequences():
    f, seq = AuditFilter(), b"\x1b]777;forge;1;bHMgLWxh\x07"
    out, commands = b"", []
    for byte in b"\x1b[1mhi" + seq + b"$ ":
        data, found = f.feed(bytes([byte]))
        out += data
        commands += found
    assert out == b"\x1b[1mhi$ " and commands == [(1, "ls -la")]


# --- knowledge base -------------------------------------------------------------
def test_chunks_follow_headings_and_keep_fences():
    chunks = chunk_markdown("# A\nintro\n## B\n```py\n# not a heading\n\nx = 1\n```\ntext\n## C\nend")
    assert [(c.heading, c.text.splitlines()[0]) for c in chunks] == [("A", "intro"), ("A > B", "```py"), ("A > C", "end")]
    assert "# not a heading\n\nx = 1" in chunks[1].text
    assert front_matter("---\ncategory: pwn\n---\nbody") == ({"category": "pwn"}, "body")


async def test_store_search_update_and_delete(tmp_path):
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "rsa.md").write_text("---\ntitle: RSA\ncategory: crypto\n---\n# Wiener\nSmall private exponent d: continued fractions.")
    (kb / "png.md").write_text("---\ntitle: PNG\ncategory: stego\n---\n# LSB\nUse zsteg on the image.")
    store = KnowledgeStore(tmp_path / "db", HashingEmbedder())
    assert await store.ingest(kb) == 2 and await store.ingest(kb) == 0
    assert (await store.search("rsa small private exponent"))[0].title == "RSA"
    assert "source: kb/png.md" in store.format(await store.search("zsteg image", 1))
    (kb / "png.md").unlink()
    (kb / "rsa.md").write_text("---\ntitle: RSA\n---\n# Fermat\nClose primes.")
    await store.ingest(kb)
    assert store.count() == 1 and (await store.search("close primes"))[0].heading == "Fermat"


async def test_shipped_knowledge_base(tmp_path):
    store = KnowledgeStore(tmp_path / "db", HashingEmbedder())
    await store.ingest(ROOT / "knowledge_base")
    for query, category in [("RSA same modulus two exponents", "crypto"), ("ret2win buffer overflow offset", "pwn"),
                            ("follow tcp stream pcap", "forensics"), ("zsteg lsb png", "stego"),
                            ("sql injection union select", "web"), ("z3 crackme serial check", "reversing")]:
        assert (await store.search(query, 1))[0].category == category, query


# --- model config and writeups ---------------------------------------------------
def test_llm_config(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://ollama:11434")
    monkeypatch.delenv("API_KEY", raising=False)
    config = load(ROOT / "backend/config/llm.yaml")
    assert config.get("").base_url == "http://ollama:11434/v1"
    assert config.get("does-not-exist") is config.profiles["ollama"]
    assert not config.profiles["api"].available


def test_writeup_markdown_and_pdf():
    step = SimpleNamespace(index=1, tool="run_command", args={"command": "strings a | grep '```'"}, observation="obs",
                           hypothesis="idea", approach="look", output="flag{x1}\x07 नमस्ते", ok=True)
    script = SimpleNamespace(index=2, tool="write_file", args={"path": "/challenge/work/s.py", "content": "print(1)"},
                             observation="", hypothesis="", approach="", output="", ok=True)
    text = writeup.build(title="T", category="misc", flag="flag{x1}", vulnerability="weak", files=[], targets=[],
                         steps=[step, script], sections=None, when=now())
    assert "## Vulnerability\n\nweak" in text and "```python\nprint(1)" in text and "````bash" in text
    assert writeup.to_pdf(text).startswith(b"%PDF")
