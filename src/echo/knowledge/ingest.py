"""Incremental folder sync: new/changed files indexed, unchanged skipped, deleted removed."""

from __future__ import annotations

import fnmatch
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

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


def ingest_folder(
    store: KnowledgeStore,
    embedder: Embedder,
    folder: Path,
    exclude: tuple[str, ...] = (),
    max_file_mb: float = 25.0,
    chunk_words: int = 300,
    overlap_words: int = 45,
    progress: Callable[[str], None] | None = None,
) -> IngestReport:
    report = IngestReport()
    folder = folder.expanduser().resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f"Knowledge folder not found: {folder}")
    say = progress or (lambda msg: None)

    seen: set[str] = set()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        uri = str(path)
        if path.suffix.lower() not in SUPPORTED or _excluded(path, folder, exclude):
            continue
        seen.add(uri)
        stat = path.stat()
        if stat.st_size > max_file_mb * 1024 * 1024:
            report.skipped.append((path.name, f"larger than {max_file_mb:g} MB"))
            continue

        existing = store.get_source(uri)
        if existing and existing.size == stat.st_size and existing.mtime == stat.st_mtime:
            report.unchanged += 1
            continue
        digest = _sha256(path)
        if existing and existing.sha256 == digest:  # touched but not changed
            store.touch_source(uri, stat.st_mtime, stat.st_size)
            report.unchanged += 1
            continue

        try:
            chunks = chunk_sections(load_file(path), chunk_words, overlap_words)
        except Exception as exc:
            log.warning("could not read %s: %s", path.name, exc)
            report.skipped.append((path.name, f"unreadable: {exc}"))
            continue
        if not chunks:
            report.skipped.append((path.name, "no text found"))
            continue

        title = path.stem.replace("_", " ").replace("-", " ")
        vectors = embedder.embed_documents(
            [embedding_text(title, c.location, c.text) for c in chunks]
        )
        store.upsert_source(uri, "file", title, [(c.text, c.location) for c in chunks], vectors,
                            sha256=digest, size=stat.st_size, mtime=stat.st_mtime,
                            extra={"name": path.name})
        (report.updated if existing else report.added).append(path.name)
        report.chunks += len(chunks)
        say(f"indexed {path.name} ({len(chunks)} chunks)")

    for source in store.sources(kind="file"):
        if source.uri not in seen and Path(source.uri).is_relative_to(folder):
            store.delete_source(source.uri)
            report.removed.append(Path(source.uri).name)
            say(f"removed {Path(source.uri).name}")
    return report
