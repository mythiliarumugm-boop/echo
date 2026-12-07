from __future__ import annotations

import os
import time

import pytest

import echo.files.duplicates as dup
from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.files.access import FileAccess
from echo.skills.base import SkillRegistry
from echo.skills.file_skills import register_file_skills


@pytest.fixture
def folders(tmp_path):
    dl, docs = tmp_path / "Downloads", tmp_path / "Documents"
    dl.mkdir()
    docs.mkdir()
    pdf = b"%PDF-1.4 lecture notes " * 500
    (dl / "Recursion.pdf").write_bytes(pdf)
    (dl / "Recursion (1).pdf").write_bytes(pdf)                 # same content, other name
    (docs / "recursion-copy.pdf").write_bytes(pdf)               # third copy elsewhere
    (dl / "notes.docx").write_bytes(b"A" * 4000)
    (docs / "notes-old.docx").write_bytes(b"A" * 4000)
    (dl / "same-size-different.txt").write_bytes(b"x" * 4000)   # same size, other content
    (dl / "visa.pdf").write_bytes(pdf)                          # private: never counted
    (dl / "empty1.txt").write_bytes(b"")
    (dl / "empty2.txt").write_bytes(b"")                        # empty files ignored
    old = time.time() - 3600
    os.utime(dl / "Recursion.pdf", (old, old))
    return dl, docs, FileAccess([dl, docs])


def test_groups_identical_content_whatever_the_name(folders):
    _, _, access = folders
    groups = dup.find_duplicates(access.all_files())
    sets = sorted(sorted(e.path.name for e in g.entries) for g in groups)
    assert sets == [["Recursion (1).pdf", "Recursion.pdf", "recursion-copy.pdf"],
                    ["notes-old.docx", "notes.docx"]]
    biggest = groups[0]
    assert biggest.kind == "PDFs" and biggest.extra_copies == 2
    assert biggest.entries[-1].path.name == "Recursion.pdf"        # newest first, oldest last
    assert not biggest.sampled


def test_private_files_and_empty_files_are_ignored(folders):
    _, _, access = folders
    names = {e.path.name for g in dup.find_duplicates(access.all_files()) for e in g.entries}
    assert "visa.pdf" not in names and "empty1.txt" not in names


def test_description_counts_by_type(folders):
    _, _, access = folders
    text = dup.describe(dup.find_duplicates(access.all_files()), "your folders")
    assert "2 sets of duplicates, 3 extra copies" in text
    assert "PDFs: 1 set(s), 2 extra copies" in text
    assert "Word documents: 1 set(s), 1 extra copy" in text
    assert dup.describe([], "Downloads") == "No duplicate files in Downloads."


def test_very_large_files_are_labelled_as_sampled(folders, monkeypatch):
    _, _, access = folders
    monkeypatch.setattr(dup, "FULL_HASH_LIMIT", 1000)    # pretend these are huge files
    groups = dup.find_duplicates(access.all_files())
    assert all(g.sampled for g in groups)
    assert "compared by samples, very likely identical" in dup.describe(groups, "x")


def test_skill_scopes_to_one_folder_and_is_read_only(folders):
    dl, docs, access = folders
    ex = ToolExecutor(register_file_skills(SkillRegistry(), access), PermissionPolicy())
    only_dl = ex.execute("find_duplicate_files", {"folder": "Downloads"})
    assert "Recursion (1).pdf" in only_dl and "recursion-copy.pdf" not in only_dl
    everywhere = ex.execute("find_duplicate_files", {"folder": None})
    assert "recursion-copy.pdf" in everywhere
    assert (dl / "Recursion (1).pdf").exists() and (docs / "recursion-copy.pdf").exists()


def test_find_prefers_whole_word_matches(tmp_path):
    dl = tmp_path / "Downloads"
    dl.mkdir()
    (dl / "Exam1 (C).pdf").write_text("x")
    (dl / "Example (C).pdf").write_text("x")             # contains "exam" only as part of a word
    (dl / "Exam (C).pdf").write_text("x")
    names = [e.path.name for e in FileAccess([dl]).find("exam")]
    assert names[0] == "Exam (C).pdf"                    # the whole word "exam" ranks first
