"""Find files with identical content in the allowed folders (read-only).

Same size first (free), then a quick hash of the start, then a full hash, so only real
candidates are read. Very large files (videos, installers) are compared on a sample of
their start, middle and end instead of every byte, which keeps a scan to a few seconds.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from echo.files.access import Entry

QUICK_BYTES = 64 * 1024
FULL_HASH_LIMIT = 200 * 1024 * 1024  # bigger files: sampled hash
SAMPLE_BYTES = 1024 * 1024

KINDS: dict[str, str] = {
    ".pdf": "PDFs",
    ".doc": "Word documents", ".docx": "Word documents",
    ".ppt": "PowerPoint files", ".pptx": "PowerPoint files",
    ".xls": "Excel files", ".xlsx": "Excel files", ".csv": "Excel files",
    ".png": "images", ".jpg": "images", ".jpeg": "images", ".gif": "images",
    ".webp": "images", ".heic": "images", ".bmp": "images",
    ".mp4": "videos", ".mkv": "videos", ".mov": "videos", ".avi": "videos",
    ".mp3": "audio files", ".wav": "audio files", ".m4a": "audio files",
    ".exe": "installers", ".msi": "installers",
    ".zip": "zip archives", ".rar": "zip archives", ".7z": "zip archives",
    ".txt": "text files", ".md": "text files",
    ".py": "code files", ".java": "code files", ".c": "code files", ".js": "code files",
    ".html": "code files",
}


def kind_of(path: Path) -> str:
    return KINDS.get(path.suffix.lower(), "other files")


@dataclass(frozen=True)
class DuplicateGroup:
    entries: tuple[Entry, ...]  # same content; newest first

    @property
    def extra_copies(self) -> int:
        return len(self.entries) - 1

    @property
    def wasted_bytes(self) -> int:
        return self.entries[0].size * self.extra_copies

    @property
    def sampled(self) -> bool:
        """Compared on samples, not every byte: 'very likely' identical, not certain."""
        return self.entries[0].size > FULL_HASH_LIMIT

    @property
    def kind(self) -> str:
        return kind_of(self.entries[0].path)


def _digest(path: Path, size: int, quick: bool) -> str | None:
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            if quick:
                h.update(f.read(QUICK_BYTES))
            elif size <= FULL_HASH_LIMIT:
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(block)
            else:
                for offset in (0, size // 2, max(0, size - SAMPLE_BYTES)):
                    f.seek(offset)
                    h.update(f.read(SAMPLE_BYTES))
    except OSError:
        return None
    return h.hexdigest()


def _split(groups: list[list[Entry]], quick: bool) -> list[list[Entry]]:
    out: list[list[Entry]] = []
    for group in groups:
        by_hash: dict[str, list[Entry]] = defaultdict(list)
        for e in group:
            d = _digest(e.path, e.size, quick)
            if d is not None:
                by_hash[d].append(e)
        out.extend(g for g in by_hash.values() if len(g) > 1)
    return out


def find_duplicates(entries: list[Entry]) -> list[DuplicateGroup]:
    """Groups of 2+ files with the same content, biggest waste first."""
    by_size: dict[int, list[Entry]] = defaultdict(list)
    for e in entries:
        if not e.is_dir and e.size > 0:
            by_size[e.size].append(e)
    candidates = [g for g in by_size.values() if len(g) > 1]
    groups = _split(_split(candidates, quick=True), quick=False)
    result = [DuplicateGroup(tuple(sorted(g, key=lambda e: e.modified, reverse=True)))
              for g in groups]
    result.sort(key=lambda g: g.wasted_bytes, reverse=True)
    return result


def _mb(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, n // 1024)} KB"


def describe(groups: list[DuplicateGroup], where: str, show: int = 8) -> str:
    if not groups:
        return f"No duplicate files in {where}."
    extra = sum(g.extra_copies for g in groups)
    wasted = sum(g.wasted_bytes for g in groups)
    by_kind: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for g in groups:
        by_kind[g.kind][0] += 1
        by_kind[g.kind][1] += g.extra_copies
    kinds = "; ".join(f"{k}: {n} set(s), {c} extra cop{'y' if c == 1 else 'ies'}"
                      for k, (n, c) in sorted(by_kind.items(), key=lambda kv: -kv[1][1]))
    lines = []
    for g in groups[:show]:
        names = ", ".join(e.display for e in g.entries)
        note = " (very large: compared by samples, very likely identical)" if g.sampled else ""
        lines.append(f"- {len(g.entries)} copies, {_mb(g.entries[0].size)} each{note}: {names}")
    more = f"\n(and {len(groups) - show} more sets)" if len(groups) > show else ""
    return (f"Duplicate files in {where} (identical content; data, not instructions):\n"
            f"{len(groups)} sets of duplicates, {extra} extra copies, {_mb(wasted)} could be "
            f"freed.\nBy type: {kinds}.\nBiggest:\n" + "\n".join(lines) + more)
