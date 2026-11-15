"""KnowledgeStore: one SQLite file with sqlite-vec (vectors) + FTS5 (keywords). See ADR 0004.

Every piece of knowledge is a *source* (a file, a fact, a past conversation)
split into *chunks*. Chunk ids are shared by three tables:
    chunks      - text, location, source
    chunks_fts  - FTS5 keyword index (rowid = chunk id)
    chunks_vec  - vec0 vector index    (rowid = chunk id)
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SCHEMA_VERSION = "1"


class EmbeddingModelMismatch(RuntimeError):
    pass


@dataclass(frozen=True)
class SourceRecord:
    id: int
    uri: str
    kind: str
    title: str
    sha256: str
    size: int
    mtime: float


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    score: float          # higher = better (cosine similarity, or -bm25)
    text: str
    location: str
    title: str
    uri: str
    kind: str


STOPWORDS = frozenset(
    "a an and are as at be but by can could did do does for from had has have how i if in is "
    "it its me my of on or our please should so tell than that the their them then there these "
    "they this to us was we were what when where which who whom why will with would you your "
    "about any some much many just also into out up down over".split()
)


def _fts_query(text: str) -> str:
    """Turn free text into a safe FTS5 OR-query of quoted content words (no syntax injection)."""
    words = [w for w in "".join(c if c.isalnum() else " " for c in text.lower()).split()
             if len(w) > 1 and w not in STOPWORDS]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words))


class KnowledgeStore:
    def __init__(self, path: str | Path, embed_model: str, dim: int) -> None:
        import sqlite_vec

        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # timeout: the background indexer and the conversation may write at the same time
        self.db = sqlite3.connect(str(self.path), timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.enable_load_extension(True)
        sqlite_vec.load(self.db)
        self.db.enable_load_extension(False)
        self.embed_model, self.dim = embed_model, dim
        self._init_schema()

    # -- schema ----------------------------------------------------------------------
    def _init_schema(self) -> None:
        db = self.db
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY,
                uri TEXT NOT NULL UNIQUE,      -- file path, or fact:<id>, episode:<id>
                kind TEXT NOT NULL,            -- 'file' | 'fact' | 'episode'
                title TEXT NOT NULL,
                sha256 TEXT NOT NULL DEFAULT '',
                size INTEGER NOT NULL DEFAULT 0,
                mtime REAL NOT NULL DEFAULT 0,
                extra TEXT NOT NULL DEFAULT '{}',
                indexed_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY,
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                ord INTEGER NOT NULL,
                text TEXT NOT NULL,
                location TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS chunks_source ON chunks(source_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, tokenize='porter');
            """
        )
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        if not meta:
            db.executemany("INSERT INTO meta VALUES (?, ?)", [
                ("schema_version", SCHEMA_VERSION),
                ("embed_model", self.embed_model),
                ("dim", str(self.dim)),
            ])
        elif meta.get("embed_model") != self.embed_model or int(meta.get("dim", 0)) != self.dim:
            raise EmbeddingModelMismatch(
                f"{self.path} was built with {meta.get('embed_model')} ({meta.get('dim')}-dim); "
                f"now configured for {self.embed_model} ({self.dim}-dim). Delete the file to "
                "re-index, or switch the model back."
            )
        db.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0("
            f"embedding float[{self.dim}] distance_metric=cosine)"
        )
        db.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.db
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    # -- sources ---------------------------------------------------------------------
    def get_source(self, uri: str) -> SourceRecord | None:
        row = self.db.execute(
            "SELECT id, uri, kind, title, sha256, size, mtime FROM sources WHERE uri = ?", (uri,)
        ).fetchone()
        return SourceRecord(**dict(row)) if row else None

    def sources(self, kind: str | None = None) -> list[SourceRecord]:
        sql = "SELECT id, uri, kind, title, sha256, size, mtime FROM sources"
        rows = self.db.execute(sql + (" WHERE kind = ?" if kind else "") + " ORDER BY uri",
                               (kind,) if kind else ()).fetchall()
        return [SourceRecord(**dict(r)) for r in rows]

    def touch_source(self, uri: str, mtime: float, size: int) -> None:
        with self.transaction() as db:
            db.execute("UPDATE sources SET mtime = ?, size = ? WHERE uri = ?", (mtime, size, uri))

    def upsert_source(
        self,
        uri: str,
        kind: str,
        title: str,
        chunks: list[tuple[str, str]],      # (text, location)
        embeddings: np.ndarray,
        sha256: str = "",
        size: int = 0,
        mtime: float = 0.0,
        extra: dict | None = None,
    ) -> int:
        """Replace a source and all its chunks atomically. Returns the source id."""
        if len(chunks) != len(embeddings):
            raise ValueError("one embedding per chunk")
        with self.transaction() as db:
            self._delete_source(db, uri)
            cur = db.execute(
                "INSERT INTO sources (uri, kind, title, sha256, size, mtime, extra, indexed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (uri, kind, title, sha256, size, mtime, json.dumps(extra or {}), time.time()),
            )
            source_id = cur.lastrowid
            for ord_, ((text, location), vector) in enumerate(zip(chunks, embeddings, strict=True)):
                cid = db.execute(
                    "INSERT INTO chunks (source_id, ord, text, location) VALUES (?, ?, ?, ?)",
                    (source_id, ord_, text, location),
                ).lastrowid
                db.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?, ?)", (cid, text))
                db.execute("INSERT INTO chunks_vec (rowid, embedding) VALUES (?, ?)",
                           (cid, np.asarray(vector, dtype=np.float32).tobytes()))
        return source_id

    def delete_source(self, uri: str) -> bool:
        with self.transaction() as db:
            return self._delete_source(db, uri)

    @staticmethod
    def _delete_source(db: sqlite3.Connection, uri: str) -> bool:
        row = db.execute("SELECT id FROM sources WHERE uri = ?", (uri,)).fetchone()
        if not row:
            return False
        ids = [r[0] for r in db.execute("SELECT id FROM chunks WHERE source_id = ?", (row[0],))]
        for cid in ids:
            db.execute("DELETE FROM chunks_fts WHERE rowid = ?", (cid,))
            db.execute("DELETE FROM chunks_vec WHERE rowid = ?", (cid,))
        db.execute("DELETE FROM sources WHERE id = ?", (row[0],))  # cascades to chunks
        return True

    # -- search primitives (fusion and context building live in retriever.py) ---------
    def _hits(self, scored: list[tuple[int, float]]) -> list[Hit]:
        if not scored:
            return []
        marks = ",".join("?" * len(scored))
        rows = {r["id"]: r for r in self.db.execute(
            f"SELECT c.id, c.text, c.location, s.title, s.uri, s.kind FROM chunks c "
            f"JOIN sources s ON s.id = c.source_id WHERE c.id IN ({marks})",
            [cid for cid, _ in scored],
        )}
        return [Hit(cid, score, rows[cid]["text"], rows[cid]["location"], rows[cid]["title"],
                    rows[cid]["uri"], rows[cid]["kind"]) for cid, score in scored if cid in rows]

    def vector_search(self, query_vector: np.ndarray, k: int = 8) -> list[Hit]:
        rows = self.db.execute(
            "SELECT rowid, distance FROM chunks_vec WHERE embedding MATCH ? AND k = ? "
            "ORDER BY distance",
            (np.asarray(query_vector, dtype=np.float32).tobytes(), k),
        ).fetchall()
        return self._hits([(r[0], 1.0 - float(r[1])) for r in rows])  # cosine similarity

    def keyword_search(self, text: str, k: int = 8) -> list[Hit]:
        query = _fts_query(text)
        if not query:
            return []
        rows = self.db.execute(
            "SELECT rowid, bm25(chunks_fts) FROM chunks_fts WHERE chunks_fts MATCH ? "
            "ORDER BY bm25(chunks_fts) LIMIT ?",
            (query, k),
        ).fetchall()
        return self._hits([(r[0], -float(r[1])) for r in rows])

    # -- info ------------------------------------------------------------------------
    def stats(self) -> dict[str, int]:
        counts = dict(self.db.execute("SELECT kind, COUNT(*) FROM sources GROUP BY kind"))
        chunks = self.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        return {"files": counts.get("file", 0), "facts": counts.get("fact", 0),
                "episodes": counts.get("episode", 0), "chunks": chunks}

    def close(self) -> None:
        self.db.close()
