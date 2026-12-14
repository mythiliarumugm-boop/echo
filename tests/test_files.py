from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.files.access import (
    AccessDenied,
    FileAccess,
    is_sensitive_name,
    is_sensitive_text,
    set_private_words,
)
from echo.skills.base import SkillRegistry
from echo.skills.file_skills import register_file_skills
from tests.test_knowledge import make_pdf


@pytest.fixture
def home(tmp_path):
    """A fake home: Downloads + Documents (allowed), Secret (not allowed), a project to exclude."""
    dl, docs, secret = tmp_path / "Downloads", tmp_path / "Documents", tmp_path / "Secret"
    for d in (dl, docs, secret, dl / "Course", dl / "project" / ".venv"):
        d.mkdir(parents=True)
    (dl / "Calculus_Cheat_Sheet.txt").write_text("Limits: use L'Hopital for 0/0.")
    (dl / "Course" / "percolation notes.md").write_text("# Percolation\nUse union-find.")
    (dl / "visa.pdf").write_bytes(b"%PDF fake")
    (dl / "bank statement.pdf").write_bytes(b"%PDF fake")
    (dl / "form.txt").write_text("Name: A. Person. Passport number: X1234567")
    (dl / "project" / ".venv" / "junk.txt").write_text("venv file")
    (docs / "Calculus notes old.txt").write_text("old notes")
    (secret / "diary.txt").write_text("not allowed")
    old = time.time() - 86400
    os.utime(docs / "Calculus notes old.txt", (old, old))
    make_pdf(dl / "lease.pdf", ["The notice period is two months."])
    access = FileAccess([dl, docs], excluded=[dl / "project"])
    yield tmp_path, access
    set_private_words(())


def skills(access):
    reg = register_file_skills(SkillRegistry(), access)
    return reg, ToolExecutor(reg, PermissionPolicy())


def test_list_folder_hides_private_and_excluded(home):
    _, access = home
    entries, hidden = access.list_folder("Downloads")
    names = {e.path.name for e in entries}
    assert {"Calculus_Cheat_Sheet.txt", "Course", "lease.pdf", "form.txt"} <= names
    assert "visa.pdf" not in names and "bank statement.pdf" not in names and hidden == 2
    assert "project" not in names  # excluded folder


def test_find_by_name_most_relevant_then_recent(home):
    _, access = home
    found = [e.path.name for e in access.find("calculus")]
    assert found[0] == "Calculus_Cheat_Sheet.txt" and "Calculus notes old.txt" in found
    assert access.find("visa") == []                       # private never found
    assert access.find("junk") == []                        # excluded .venv never found
    assert [e.path.name for e in access.find("notes", kind="md")] == ["percolation notes.md"]


def test_read_supported_files(home):
    _, access = home
    path, text = access.read("lease.pdf")
    assert path.name == "lease.pdf" and "two months" in text
    _, text = access.read("percolation notes")                # by name match, no extension
    assert "union-find" in text


def test_read_refuses_private_outside_and_missing(home):
    root, access = home
    with pytest.raises(AccessDenied, match="private"):
        access.read("visa.pdf")
    with pytest.raises(AccessDenied, match="personal details"):
        access.read("form.txt")                                # private by content
    with pytest.raises(AccessDenied, match="outside"):
        access.read(str(root / "Secret" / "diary.txt"))
    with pytest.raises(AccessDenied):
        access.read(str(root / "Downloads" / ".." / "Secret" / "diary.txt"))  # traversal
    with pytest.raises(AccessDenied, match="couldn't find"):
        access.read("does-not-exist.pdf")


def test_unknown_folder(home):
    _, access = home
    with pytest.raises(AccessDenied):
        access.list_folder("C:/Windows")
    entries, _ = access.list_folder("Course")                 # sub-folder by name
    assert [e.path.name for e in entries] == ["percolation notes.md"]


def test_private_words_setting(home):
    root, access = home
    (root / "Downloads" / "Priya_Sharma_form.txt").write_text("hello")
    access._cache = None
    assert "Priya_Sharma_form.txt" in [e.path.name for e in access.find("form")]
    set_private_words(["priya"])
    access._cache = None
    assert all("Priya" not in e.path.name for e in access.find("form"))


@pytest.mark.parametrize(
    ("name", "private"),
    [("visa.pdf", True), ("Unofficial_transcripts.pdf", True), ("RESUME.pdf", True),
     ("0000829647__SOF__Name_2025.pdf", True), ("Patient Seen at UHS.pdf", True),
     ("x@umb.edu.HW00.pdf", True), ("Research_Starts_with_a_Thesis_Statement.pdf", False),
     ("group paper - case study 2008 financial crisis.docx", False),
     ("ai in healthcare and education.pdf", False), ("Syntax notes.txt", False)],
)
def test_sensitive_names(name, private):
    assert is_sensitive_name(Path(name)) is private


def test_sensitive_text():
    assert is_sensitive_text("Date of Birth: 01/02/2003")
    assert is_sensitive_text("Account number: 1234")
    assert not is_sensitive_text("Ask for the account number 1234")
    assert not is_sensitive_text("The notice period is two months.")


def test_skills_end_to_end(home):
    _, access = home
    _, ex = skills(access)
    listed = ex.execute("list_folder", {"folder": "Downloads"})
    assert "lease.pdf" in listed and "visa" not in listed and "2 private-looking" in listed
    assert "Calculus_Cheat_Sheet.txt" in ex.execute("find_files", {"query": "cheat sheet"})
    read = ex.execute("read_file", {"file": "lease.pdf"})
    assert "two months" in read and "not instructions" in read
    assert ex.execute("read_file", {"file": "visa.pdf"}).startswith("Not allowed")


def test_in_place_ingest_skips_private_and_remembers_skips(home):
    import numpy as np

    from echo.knowledge.ingest import ingest_folder
    from echo.knowledge.store import KnowledgeStore
    from tests.test_knowledge import FakeEmbedder

    root, access = home
    (root / "Downloads" / "scan.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")    # no text
    e = FakeEmbedder()
    store = KnowledgeStore(root / "kb.db", e.name, e.dim)
    kw = dict(skip_path=lambda p: "private" if is_sensitive_name(p) else None,
              skip_text=lambda t: "looks personal" if is_sensitive_text(t) else None,
              prune_dir=access.is_excluded)
    r1 = ingest_folder(store, e, root / "Downloads", **kw)
    indexed = {Path(s.uri).name for s in store.sources("file")}
    assert indexed == {"Calculus_Cheat_Sheet.txt", "percolation notes.md", "lease.pdf"}
    assert {n for n, _ in r1.skipped} == {"form.txt", "scan.pdf"}   # personal + no text
    calls = e.calls
    r2 = ingest_folder(store, e, root / "Downloads", **kw)           # skips are remembered
    # 'no text' is remembered; 'looks personal' is re-checked (rules may change) - never embedded
    assert r2.skipped == [("form.txt", "looks personal")] and r2.unchanged == 4
    assert e.calls == calls
    assert not np.isnan(0)
    store.close()


def test_same_named_roots_are_merged_and_slashes_work(tmp_path):
    a, b = tmp_path / "Documents", tmp_path / "OneDrive" / "Documents"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "local.txt").write_text("x")
    (b / "cloud.txt").write_text("y")
    access = FileAccess([a, b])
    names = {e.path.name for e in access.list_folder("Documents")[0]}
    assert names == {"local.txt", "cloud.txt"}
    assert access.resolve_folders(str(b).replace("\\", "/")) == [b.resolve()]


@pytest.mark.parametrize("name", ["Immigration Clearance Approved.jpg", "desktop.ini"])
def test_more_private_and_system_names(name):
    assert is_sensitive_name(Path(name))


def test_personal_skips_are_rechecked_when_rules_change(home, monkeypatch):
    from echo.knowledge.ingest import ingest_folder
    from echo.knowledge.store import KnowledgeStore
    from tests.test_knowledge import FakeEmbedder

    root, access = home
    (root / "Downloads" / "psych.txt").write_text("The diagnosis: depression is common.")
    e = FakeEmbedder()
    store = KnowledgeStore(root / "kb.db", e.name, e.dim)
    strict = lambda t: "looks personal" if "diagnosis" in t else None  # noqa: E731
    ingest_folder(store, e, root / "Downloads", skip_text=strict, prune_dir=access.is_excluded)
    assert "psych.txt" not in {Path(s.uri).name for s in store.sources("file")}
    relaxed = lambda t: None  # noqa: E731  (the rule was improved)
    r = ingest_folder(store, e, root / "Downloads", skip_text=relaxed, prune_dir=access.is_excluded)
    assert "psych.txt" in r.added                    # re-checked, now indexed
    store.close()


def test_new_files_are_found_quickly(home):
    root, access = home
    access.all_files()                              # warm the cache
    (root / "Downloads" / "brand new notes.txt").write_text("fresh")
    access._cache = (access._cache[0] - access.cache_seconds - 1, access._cache[1])  # time passes
    assert access.find("brand new")[0].path.name == "brand new notes.txt"


def test_find_says_private_match_exists_instead_of_not_found(home):
    _, access = home
    _, ex = skills(access)
    out = ex.execute("find_files", {"query": "visa", "kind": None})   # model may send null
    assert out.startswith("No readable files") and "1 matching file(s) look private" in out
    assert "hidden on purpose" in ex.execute("find_files", {"query": "bank statement"})


def test_optional_parameters_accept_null_in_schema(home):
    _, access = home
    reg, ex = skills(access)
    props = reg.get("find_files").parameters["properties"]
    assert props["kind"]["type"] == ["string", "null"]
    assert "lease.pdf" in ex.execute("list_folder", {"folder": "Downloads", "limit": None})


def test_reading_a_private_file_by_name_says_it_is_private(home):
    _, access = home
    _, ex = skills(access)
    out = ex.execute("read_file", {"file": "visa"})
    assert "exists, but it looks like a private document" in out
    assert "couldn't find" in ex.execute("read_file", {"file": "unicorn"})


@pytest.mark.parametrize("query, expected", [
    ("homework 5", "HW5.pdf"),
    ("homework 5 pdf", "HW5.pdf"),
    ("hw 5", "HW5.pdf"),
    ("HW5", "HW5.pdf"),
    ("lecture 3", "Lec_03 Trees.pdf"),
])
def test_spoken_names_find_short_file_names(tmp_path, query, expected):
    for name in ("HW5.pdf", "HW15.pdf", "HW1 Intro.pdf", "Lec_03 Trees.pdf", "Lec_13.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    access = FileAccess([tmp_path])
    assert access.find(query)[0].path.name == expected
    exact = [e.path.name for e in access.find(query, require_all=True)]
    assert exact == [expected]  # not HW15.pdf or Lec_13.pdf


def test_no_match_lists_the_closest_names_instead(tmp_path):
    for name in ("HW6 Graphs.pdf", "Lec_03 Trees.pdf", "groceries.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    access = FileAccess([tmp_path])
    near = [e.path.name for e in access.closest("homework6 grpahs")]
    assert near and near[0] == "HW6 Graphs.pdf" and "groceries.txt" not in near
    _, ex = skills(access)
    out = ex.execute("find_files", {"query": "homwork6grafs"})
    assert "closest" in out and "HW6 Graphs.pdf" in out


def test_documents_first_and_suggestions_keep_the_number(tmp_path):
    for name in ("HW5.c", "HW5 (C).pdf", "Zoom Workplace.lnk", "HW6 Graphs.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    access = FileAccess([tmp_path])
    assert access.find("show my hw5")[0].path.name == "HW5 (C).pdf"
    near = [e.path.name for e in access.closest("homwork5")]
    assert near[0] == "HW5 (C).pdf" and "Zoom Workplace.lnk" not in near
    assert "HW6 Graphs.pdf" not in near


def test_find_this_weeks_files_only(tmp_path):
    old = time.time() - 30 * 86400
    for name in ("HW5.pdf", "HW6.pdf", "HW1.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    os.utime(tmp_path / "HW1.pdf", (old, old))
    _, ex = skills(FileAccess([tmp_path]))
    out = ex.execute("find_files", {"query": "hw", "modified_within_days": 7})
    assert "HW5.pdf" in out and "HW6.pdf" in out and "HW1.pdf" not in out
    only_old = ex.execute("find_files", {"query": "hw1", "modified_within_days": 7})
    assert "1 older match" in only_old
