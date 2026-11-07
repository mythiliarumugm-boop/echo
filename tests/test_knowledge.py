from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import numpy as np
import pytest

from echo.knowledge.chunker import chunk_sections
from echo.knowledge.ingest import ingest_folder
from echo.knowledge.loaders import Section, load_file
from echo.knowledge.store import EmbeddingModelMismatch, KnowledgeStore, _fts_query

pytest.importorskip("sqlite_vec")


class FakeEmbedder:
    """Deterministic bag-of-words hashing embedder: same words -> similar vectors."""

    name = "fake-bow"
    dim = 512  # enough buckets that unrelated words rarely collide

    def _vec(self, text: str) -> np.ndarray:
        from echo.knowledge.store import STOPWORDS

        v = np.zeros(self.dim, dtype=np.float32)
        for word in re.findall(r"[a-z]+", text.lower()):
            if word in STOPWORDS:
                continue
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_documents(self, texts):
        self.calls = getattr(self, "calls", 0) + len(texts)
        return np.array([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim))

    def embed_query(self, text):
        return self._vec(text)


@pytest.fixture
def store(tmp_path):
    s = KnowledgeStore(tmp_path / "echo.db", FakeEmbedder.name, FakeEmbedder.dim)
    yield s
    s.close()


def make_pdf(path: Path, pages: list[str]) -> None:
    """Write a tiny valid PDF with one line of text per page (no PDF library needed)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content_id = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)


# --- loaders -----------------------------------------------------------------------

def test_markdown_sections_keep_heading_trail(tmp_path):
    p = tmp_path / "notes.md"
    p.write_text("# Lease\nIntro line.\n## Termination\nTwo months notice.\n"
                 "# Car\nService in May.\n")
    assert load_file(p) == [Section("Intro line.", "Lease"),
                            Section("Two months notice.", "Lease > Termination"),
                            Section("Service in May.", "Car")]


def test_pdf_pages(tmp_path):
    p = tmp_path / "lease.pdf"
    make_pdf(p, ["The notice period is two months.", "Rent is due on the first."])
    sections = load_file(p)
    assert [s.location for s in sections] == ["page 1", "page 2"]
    assert "two months" in sections[0].text


def test_docx_headings_and_tables(tmp_path):
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_heading("Insurance", level=1)
    d.add_paragraph("Policy renews every March.")
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Premium", "12,000 rupees"
    d.save(tmp_path / "policy.docx")
    sections = load_file(tmp_path / "policy.docx")
    assert sections[0].location == "Insurance"
    assert "renews every March" in sections[0].text
    assert "Premium | 12,000 rupees" in sections[0].text


# --- chunker -----------------------------------------------------------------------

def test_chunker_respects_size_and_overlap():
    words = [f"w{i}" for i in range(1000)]
    paras = "\n\n".join(" ".join(words[i: i + 50]) for i in range(0, 1000, 50))
    chunks = chunk_sections([Section(paras, "page 1")], max_words=300, overlap_words=45)
    assert len(chunks) >= 3 and all(c.location == "page 1" for c in chunks)
    assert all(len(c.text.split()) <= 300 + 45 for c in chunks)
    first_tail = chunks[0].text.split()[-45:]
    assert chunks[1].text.split()[:45] == first_tail  # overlap carried over


def test_chunker_splits_one_giant_paragraph():
    giant = " ".join(["word"] * 1000) + "."
    assert len(chunk_sections([Section(giant)], max_words=300, overlap_words=0)) >= 4


# --- store -------------------------------------------------------------------------

def test_fts_query_is_injection_safe():
    assert _fts_query('notice" OR 1=1; DROP') == '"notice" OR "drop"'
    assert _fts_query("?!") == ""
    assert _fts_query("what is the notice period") == '"notice" OR "period"'  # stopwords dropped


def test_store_upsert_search_delete(store):
    e = FakeEmbedder()
    texts = [("The notice period is two months.", "page 3"), ("Rent is due monthly.", "page 1")]
    store.upsert_source("C:/k/lease.pdf", "file", "lease", texts,
                        e.embed_documents([t for t, _ in texts]))
    store.upsert_source("fact:1", "fact", "fact", [("Priya's birthday is June 3.", "")],
                        e.embed_documents(["Priya's birthday is June 3."]))
    assert store.stats() == {"files": 1, "facts": 1, "episodes": 0, "chunks": 3}

    top = store.vector_search(e.embed_query("what is the notice period"), k=1)[0]
    assert top.title == "lease" and top.location == "page 3" and 0 < top.score <= 1
    kw = store.keyword_search("birthday Priya")
    assert kw and kw[0].kind == "fact"

    store.upsert_source("C:/k/lease.pdf", "file", "lease", texts[:1],
                        e.embed_documents([texts[0][0]]))      # replace: 2 chunks -> 1
    assert store.stats()["chunks"] == 2
    assert store.delete_source("C:/k/lease.pdf") and not store.delete_source("C:/k/lease.pdf")
    assert store.stats()["chunks"] == 1
    assert store.keyword_search("notice") == []  # FTS + vector rows removed too


def test_store_refuses_other_embedding_model(tmp_path):
    KnowledgeStore(tmp_path / "x.db", "model-a", 512).close()
    with pytest.raises(EmbeddingModelMismatch):
        KnowledgeStore(tmp_path / "x.db", "model-b", 512)


# --- ingest ------------------------------------------------------------------------

def test_ingest_is_incremental(store, tmp_path):
    folder = tmp_path / "EchoKnowledge"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.md").write_text("# Wifi\nThe password is in the blue notebook.")
    (folder / "sub" / "b.txt").write_text("Car service is due in May.")
    make_pdf(folder / "lease.pdf", ["The notice period is two months."])
    (folder / "~$lock.docx").write_bytes(b"office lock file")      # excluded
    (folder / "photo.jpg").write_bytes(b"\xff\xd8")                # unsupported, ignored
    e = FakeEmbedder()

    r1 = ingest_folder(store, e, folder, exclude=("~$*",))
    assert sorted(r1.added) == ["a.md", "b.txt", "lease.pdf"] and r1.chunks == 3
    calls_after_first = e.calls

    r2 = ingest_folder(store, e, folder, exclude=("~$*",))
    assert r2.unchanged == 3 and not r2.added
    assert e.calls == calls_after_first  # nothing re-embedded

    (folder / "sub" / "b.txt").write_text("Car service is due in June now.")
    st = (folder / "a.md").stat()
    os.utime(folder / "a.md", (st.st_atime, st.st_mtime + 10))      # touched, same content
    (folder / "lease.pdf").unlink()
    r3 = ingest_folder(store, e, folder, exclude=("~$*",))
    assert r3.updated == ["b.txt"] and r3.removed == ["lease.pdf"]
    assert r3.unchanged == 1                  # a.md: touched, same content
    assert e.calls == calls_after_first + 1   # only b.txt's single chunk was re-embedded
    assert store.keyword_search("June")[0].title == "b"


def test_ingest_skips_big_and_empty_files(store, tmp_path):
    (tmp_path / "big.txt").write_text("x " * 600_000)
    (tmp_path / "empty.md").write_text("   ")
    r = ingest_folder(store, FakeEmbedder(), tmp_path, max_file_mb=1)
    assert {n for n, _ in r.skipped} == {"big.txt", "empty.md"}


def test_ingest_missing_folder(store, tmp_path):
    with pytest.raises(FileNotFoundError):
        ingest_folder(store, FakeEmbedder(), tmp_path / "nope")
