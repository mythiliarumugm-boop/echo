from __future__ import annotations

import pytest

from echo.knowledge import ocr
from echo.knowledge.ingest import NO_TEXT, NO_TEXT_AFTER_OCR, ingest_folder
from echo.knowledge.loaders import load_file
from echo.knowledge.store import KnowledgeStore
from tests.test_knowledge import FakeEmbedder, make_pdf

pytest.importorskip("sqlite_vec")


def fake_ocr(recognised: dict[int, str], calls: list):
    def run(path, pages, max_pages=200):
        calls.append((path.name, list(pages)))
        return {p: recognised[p] for p in pages if p in recognised}
    return run


def test_text_pages_are_read_normally_and_empty_pages_go_to_ocr(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ocr, "ocr_pdf_pages",
                        fake_ocr({2: "Methods: a method is a function tied to an object."}, calls))
    pdf = tmp_path / "slides.pdf"
    make_pdf(pdf, ["Using data types in Python, lecture one.", "", ""])   # pages 2-3: images
    sections = load_file(pdf)
    assert [s.location for s in sections] == ["page 1", "page 2 (scanned)"]
    assert "a method is a function" in sections[1].text
    assert calls == [("slides.pdf", [2, 3])]          # only the empty pages were sent to OCR


def test_no_ocr_needed_when_every_page_has_text(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ocr, "ocr_pdf_pages", fake_ocr({}, calls))
    pdf = tmp_path / "notes.pdf"
    make_pdf(pdf, ["The notice period is two months."])
    load_file(pdf)
    assert calls == []


def test_old_no_text_skips_are_rechecked_once_when_ocr_arrives(tmp_path, monkeypatch):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    make_pdf(folder / "scan.pdf", [""])                # one image-only page
    e = FakeEmbedder()
    store = KnowledgeStore(tmp_path / "kb.db", e.name, e.dim)

    monkeypatch.setattr(ocr, "available", lambda: False)  # before OCR existed
    r1 = ingest_folder(store, e, folder)
    assert r1.skipped == [("scan.pdf", NO_TEXT)]

    monkeypatch.setattr(ocr, "available", lambda: True)   # OCR now installed
    monkeypatch.setattr(ocr, "ocr_pdf_pages",
                        fake_ocr({1: "Recursion: a function that calls itself."}, []))
    r2 = ingest_folder(store, e, folder)
    assert r2.added == ["scan.pdf"]                        # re-checked and indexed
    assert store.keyword_search("recursion")[0].location == "page 1 (scanned)"
    store.close()


def test_still_unreadable_after_ocr_is_not_retried_forever(tmp_path, monkeypatch):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    make_pdf(folder / "handwriting.pdf", [""])
    e = FakeEmbedder()
    store = KnowledgeStore(tmp_path / "kb.db", e.name, e.dim)
    calls = []
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "ocr_pdf_pages", fake_ocr({}, calls))   # OCR finds nothing usable
    r1 = ingest_folder(store, e, folder)
    assert r1.skipped == [("handwriting.pdf", NO_TEXT_AFTER_OCR)]
    r2 = ingest_folder(store, e, folder)
    assert r2.unchanged == 1 and len(calls) == 1          # not OCR'd again
    store.close()


def test_ocr_can_be_switched_off(monkeypatch):
    ocr.set_enabled(False)
    try:
        assert not ocr.available()
        assert ocr.ocr_pdf_pages(None, [1]) == {}
    finally:
        ocr.set_enabled(True)
