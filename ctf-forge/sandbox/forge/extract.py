"""Archive extraction with a zip-bomb guard. Runs INSIDE the sandbox.

Sizes in archive headers are attacker-controlled, so the limits are enforced on
the bytes actually written, not only on the declared sizes.
"""
from __future__ import annotations

import bz2
import gzip
import lzma
import os
import re
import shutil
import subprocess
import tarfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO

MB = 1024 * 1024


class Refused(Exception):
    """The archive broke a safety limit; nothing more is extracted."""


@dataclass
class Limits:
    total_bytes: int = 1024 * MB
    entries: int = 5000
    ratio: int = 200  # written bytes / archive bytes ...
    ratio_floor: int = 50 * MB  # ... only checked above this much output


@dataclass
class Result:
    dest: str
    files: list[str] = field(default_factory=list)
    bytes: int = 0
    skipped: list[str] = field(default_factory=list)
    error: str | None = None
    encrypted: bool = False


def kind_of(path: Path) -> str | None:
    """Detect by magic bytes; the extension can lie."""
    with path.open("rb") as fh:
        head = fh.read(8)
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        # Office files, jars and APKs are zips too; extracting them helps in CTFs.
        return "zip"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    if head.startswith((b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00")):
        return "tar" if tarfile.is_tarfile(path) else "single"
    return "tar" if tarfile.is_tarfile(path) else None


def safe_name(name: str) -> Path | None:
    """Relative path inside the destination, or None if it tries to escape."""
    pure = PurePosixPath(name.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts or "\x00" in name:
        return None
    parts = [p for p in pure.parts if p not in ("", ".")]
    return Path(*parts) if parts else None


class Extractor:
    def __init__(self, archive: Path, dest: Path, limits: Limits) -> None:
        self.archive, self.dest, self.limits = archive, dest, limits
        self.archive_size = max(1, archive.stat().st_size)
        self.result = Result(dest=str(dest))

    def _check(self) -> None:
        written, lim = self.result.bytes, self.limits
        if written > lim.total_bytes:
            raise Refused(f"zip-bomb guard: more than {lim.total_bytes // MB} MB of output")
        if written > lim.ratio_floor and written / self.archive_size > lim.ratio:
            raise Refused(f"zip-bomb guard: compression ratio above {lim.ratio}:1")
        if len(self.result.files) > lim.entries:
            raise Refused(f"zip-bomb guard: more than {lim.entries} files")

    def _write(self, name: str, src: IO[bytes]) -> None:
        rel = safe_name(name)
        if rel is None:
            self.result.skipped.append(f"{name} (unsafe path)")
            return
        target = self.dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        self.result.files.append(str(target))
        with target.open("wb") as out:
            while chunk := src.read(MB):
                self.result.bytes += len(chunk)
                self._check()
                out.write(chunk)

    def run(self) -> Result:
        kind = kind_of(self.archive)
        self.dest.mkdir(parents=True, exist_ok=True)
        try:
            {"zip": self._zip, "tar": self._tar, "7z": self._7z, "single": self._single}[kind or "zip"]()
        except Refused as exc:
            shutil.rmtree(self.dest, ignore_errors=True)
            self.result.files, self.result.error = [], str(exc)
        except (OSError, EOFError, ValueError, RuntimeError, zipfile.BadZipFile,
                tarfile.TarError, lzma.LZMAError, NotImplementedError) as exc:
            self.result.error = f"{type(exc).__name__}: {exc}"
        return self.result

    def _zip(self) -> None:
        with zipfile.ZipFile(self.archive) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > self.limits.entries:
                raise Refused(f"zip-bomb guard: {len(infos)} files")
            if sum(i.file_size for i in infos) > self.limits.total_bytes:
                raise Refused("zip-bomb guard: declared size is over the limit")
            for info in infos:
                if info.flag_bits & 1:
                    self.result.encrypted = True
                    self.result.skipped.append(f"{info.filename} (password needed)")
                elif (info.external_attr >> 16) & 0o170000 == 0o120000:
                    self.result.skipped.append(f"{info.filename} (symlink)")
                else:
                    with zf.open(info) as src:
                        self._write(info.filename, src)

    def _tar(self) -> None:
        with tarfile.open(self.archive, "r|*") as tf:  # streaming: nothing is pre-read
            for member in tf:
                if member.isfile() and (src := tf.extractfile(member)):
                    self._write(member.name, src)
                elif not member.isdir():
                    self.result.skipped.append(f"{member.name} (link or device)")

    def _single(self) -> None:
        with self.archive.open("rb") as fh:
            opener = {b"\x1f\x8b": gzip.open, b"BZ": bz2.open}.get(fh.read(2), lzma.open)
        with opener(self.archive, "rb") as src:
            self._write(self.archive.stem or "data", src)

    def _7z(self) -> None:
        listing = subprocess.run(["7z", "l", "-slt", "-p", str(self.archive)], capture_output=True,
                                 text=True, errors="replace", timeout=60, stdin=subprocess.DEVNULL)
        if "Encrypted = +" in listing.stdout or "Wrong password" in listing.stdout + listing.stderr:
            self.result.encrypted = True
            self.result.skipped.append("archive needs a password")
            return
        body = listing.stdout.split("----------", 1)[-1]
        for name in re.findall(r"^Path = (.+)$", body, re.M):
            if safe_name(name) is None:
                raise Refused(f"unsafe path in archive: {name}")
        if sum(map(int, re.findall(r"^Size = (\d+)$", body, re.M))) > self.limits.total_bytes:
            raise Refused("zip-bomb guard: declared size is over the limit")
        proc = subprocess.Popen(["7z", "x", "-y", "-p", "-snl-", f"-o{self.dest}", str(self.archive)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while proc.poll() is None:  # watch the real output, headers can lie
                self._measure()
                time.sleep(0.2)
            self._measure()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def _measure(self) -> None:
        files, total = [], 0
        for root, _dirs, names in os.walk(self.dest):
            for name in names:
                path = Path(root, name)
                if path.is_symlink():
                    path.unlink(missing_ok=True)
                    continue
                files.append(str(path))
                total += path.stat().st_size if path.exists() else 0
        self.result.files, self.result.bytes = files, total
        self._check()


def extract(archive: Path, dest: Path, limits: Limits | None = None) -> Result:
    return Extractor(archive, dest, limits or Limits()).run()
