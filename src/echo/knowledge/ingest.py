"""Incremental folder sync: new/changed files indexed, unchanged skipped, deleted removed."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from echo.knowledge.chunker import chunk_sections
from echo.knowledge.embedder import Embedder
from echo.knowledge.loaders import SUPPORTED, load_file
from echo.knowledge.store import KnowledgeStore

log = logging.getLogger(__name__)


@dataclass
class IngestReport:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: int = 0
    removed: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)   # (file, reason)
    chunks: int = 0

    def summary(self) -> str:
        return (f"{len(self.added)} added, {len(self.updated)} updated, "
                f"{self.unchanged} unchanged, "
                f"{len(self.removed)} removed, {len(self.skipped)} skipped, "
                f"{self.chunks} chunks written")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _excluded(path: Path, root: Path, patterns: tuple[str, ...]) -> bool:
    rel = path.relative_to(root).as_posix()
    return any(fnmatch.fnmatch(path.name, p) or fnmatch.fnmatch(rel, p) for p in patterns)


def embedding_text(title: str, location: str, text: str) -> str:
    """What gets embedded: the chunk plus where it's from, so 'my lease' finds lease.pdf."""
    where = f"{title} ({location})" if location else title
    return f"{where}\n{text}"


PathRule = Callable[[Path], "str | None"]   # returns a reason to skip, or None
RECHECK = {"looks personal"}  # skip reasons that depend on rules, not on the file itself
# Before text recognition existed, scans were skipped as "no text found"; re-check those once.
NO_TEXT = "no text found"
NO_TEXT_AFTER_OCR = "no readable text, even with OCR"


def _ocr_available() -> bool:
    from echo.knowledge import ocr

    return ocr.available()


def _skip_reason(store: KnowledgeStore, uri: str) -> str:
    row = store.db.execute("SELECT extra FROM sources WHERE uri = ?", (uri,)).fetchone()
    try:
        return json.loads(row[0]).get("reason", "") if row else ""
    except ValueError:
        return ""


TextRule = Callable[[str], "str | None"]


def ingest_folder(
    store: KnowledgeStore,
    embedder: Embedder,
    folder: Path,
    exclude: tuple[str, ...] = (),
    max_file_mb: float = 25.0,
    chunk_words: int = 300,
    overlap_words: int = 45,
    progress: Callable[[str], None] | None = None,
    skip_path: PathRule | None = None,
    skip_text: TextRule | None = None,
    prune_dir: Callable[[Path], bool] | None = None,
) -> IngestReport:
    """Index one folder in place. Skipped files are remembered (kind='skipped') so they are
    not re-read every time; private files (skip_path) are never opened at all."""
    report = IngestReport()
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f"Knowledge folder not found: {folder}")
    say = progress or (lambda msg: None)
    empty = np.zeros((0, embedder.dim), dtype=np.float32)

    def remember_skip(path: Path, uri: str, reason: str, digest: str, stat) -> None:
        store.upsert_source(uri, "skipped", path.stem, [], empty, sha256=digest,
                            size=stat.st_size, mtime=stat.st_mtime, extra={"reason": reason})
        report.skipped.append((path.name, reason))

    seen: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(folder):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not (prune_dir and prune_dir(here / d)))
        for name in sorted(filenames):
            path = here / name
            uri = str(path)
            if path.suffix.lower() not in SUPPORTED or _excluded(path, folder, exclude):
                continue
            if skip_path is not None and skip_path(path):
                continue  # private by name: never opened, never recorded
            seen.add(uri)
            try:
                stat = path.stat()
            except OSError:
                continue

            existing = store.get_source(uri)
            was_skipped = existing is not None and existing.kind == "skipped"
            reason_before = _skip_reason(store, uri) if was_skipped else ""
            if reason_before in RECHECK or (reason_before == NO_TEXT and _ocr_available()):
                existing = None  # privacy rules can change: re-check instead of trusting the skip
            if existing and existing.size == stat.st_size and existing.mtime == stat.st_mtime:
                report.unchanged += 1
                continue
            if stat.st_size > max_file_mb * 1024 * 1024:
                remember_skip(path, uri, f"larger than {max_file_mb:g} MB", "", stat)
                continue
            digest = _sha256(path)
            if existing and existing.sha256 == digest:  # touched but not changed
                store.touch_source(uri, stat.st_mtime, stat.st_size)
                report.unchanged += 1
                continue

            try:
                sections = load_file(path)
            except Exception as exc:
                log.warning("could not read %s: %s", path.name, exc)
                remember_skip(path, uri, f"unreadable: {exc}", digest, stat)
                continue
            text = " ".join(s.text for s in sections)
            reason = skip_text(text) if skip_text is not None else None
            if reason:
                remember_skip(path, uri, reason, digest, stat)
                continue
            chunks = chunk_sections(sections, chunk_words, overlap_words)
            if not chunks:
                remember_skip(path, uri, NO_TEXT_AFTER_OCR if _ocr_available() else NO_TEXT,
                              digest, stat)
                continue

            title = path.stem.replace("_", " ").replace("-", " ")
            vectors = embedder.embed_documents(
                [embedding_text(title, c.location, c.text) for c in chunks]
            )
            store.upsert_source(uri, "file", title, [(c.text, c.location) for c in chunks],
                                vectors, sha256=digest, size=stat.st_size, mtime=stat.st_mtime,
                                extra={"name": path.name})
            (report.updated if existing and existing.kind == "file" else report.added).append(
                path.name)
            report.chunks += len(chunks)
            say(f"indexed {path.name} ({len(chunks)} chunks)")

    for kind in ("file", "skipped"):
        for source in store.sources(kind=kind):
            if source.uri not in seen and Path(source.uri).is_relative_to(folder):
                store.delete_source(source.uri)
                if kind == "file":
                    report.removed.append(Path(source.uri).name)
                    say(f"removed {Path(source.uri).name}")
    return report


def ingest_folders(store: KnowledgeStore, embedder: Embedder, folders: list[Path],
                   **kwargs) -> IngestReport:
    """Index several folders in place; folders that don't exist are ignored."""
    total = IngestReport()
    for folder in folders:
        if not folder.expanduser().is_dir():
            continue
        r = ingest_folder(store, embedder, folder, **kwargs)
        total.added += r.added
        total.updated += r.updated
        total.unchanged += r.unchanged
        total.removed += r.removed
        total.skipped += r.skipped
        total.chunks += r.chunks
    return total
