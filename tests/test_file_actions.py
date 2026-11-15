from __future__ import annotations

from pathlib import Path

import pytest

from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.files.access import AccessDenied, FileAccess
from echo.skills.base import SkillRegistry
from echo.skills.file_action_skills import register_file_action_skills, spoken_list


@pytest.fixture
def setup(tmp_path, monkeypatch):
    dl, docs = tmp_path / "Downloads", tmp_path / "Documents"
    (dl / "old").mkdir(parents=True)
    docs.mkdir()
    for n in ("HW1 (C).pdf", "HW2 (C).pdf", "HW3 (C).pdf", "notes.txt", "visa.pdf"):
        (dl / n).write_text("x")
    (dl / "old" / "notes.txt").write_text("older notes")  # same name, different folder
    trashed: list[str] = []
    import send2trash
    monkeypatch.setattr(send2trash, "send2trash", lambda p: (trashed.append(Path(p).name),
                                                              Path(p).unlink()))
    access = FileAccess([dl, docs])
    changes: list[int] = []
    questions: list[str] = []
    answer = {"yes": True}

    def confirm(q):
        questions.append(q)
        return answer["yes"]

    reg = register_file_action_skills(SkillRegistry(), access, on_change=lambda: changes.append(1))
    ex = ToolExecutor(reg, PermissionPolicy(confirm))
    return dict(dl=dl, docs=docs, ex=ex, questions=questions, answer=answer,
                trashed=trashed, changes=changes, access=access)


def test_spoken_list():
    assert spoken_list(["a"]) == "a"
    assert spoken_list(["a", "b", "c"]) == "a, b and c"
    assert spoken_list([str(i) for i in range(8)]) == "0, 1, 2, 3, 4 and 3 more"


def test_delete_reads_the_exact_list_back_then_uses_recycle_bin(setup):
    s = setup
    out = s["ex"].execute("delete_files", {"files": ["HW1 (C).pdf", "HW2 (C).pdf"]})
    assert s["questions"] == [
        "Should I move these 2 files to the Recycle Bin: HW1 (C).pdf and HW2 (C).pdf?"]
    assert s["trashed"] == ["HW1 (C).pdf", "HW2 (C).pdf"] and "restored" in out
    assert not (s["dl"] / "HW1 (C).pdf").exists() and s["changes"] == [1]


def test_saying_no_deletes_nothing(setup):
    s = setup
    s["answer"]["yes"] = False
    out = s["ex"].execute("delete_files", {"files": ["HW3 (C).pdf"]})
    assert "did not allow" in out and (s["dl"] / "HW3 (C).pdf").exists() and not s["trashed"]


def test_never_guesses_ambiguous_or_fuzzy_names(setup):
    s = setup
    out = s["ex"].execute("delete_files", {"files": ["notes.txt"]})     # two notes.txt exist
    assert "There are 2 files called notes.txt" in out and not s["trashed"]
    out = s["ex"].execute("delete_files", {"files": ["HW"]})            # fuzzy: refused
    assert "No file called exactly" in out and not s["trashed"]
    out = s["ex"].execute("delete_files", {"files": [str(s["dl"] / "old" / "notes.txt")]})
    assert s["trashed"] == ["notes.txt"] and (s["dl"] / "notes.txt").exists()


def test_private_and_outside_files_cannot_be_touched(setup, tmp_path):
    s = setup
    assert "private" in s["ex"].execute("delete_files", {"files": ["visa.pdf"]})
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("x")
    assert "private or outside" in s["ex"].execute("delete_files", {"files": [str(outside)]})
    assert outside.exists() and (s["dl"] / "visa.pdf").exists() and not s["trashed"]


def test_bulk_limit(setup):
    with pytest.raises(AccessDenied, match="at most 25"):
        setup["access"].resolve_many([f"f{i}" for i in range(30)])


def test_move_confirms_destination_and_never_overwrites(setup):
    s = setup
    out = s["ex"].execute("move_files", {"files": ["HW1 (C).pdf"], "destination": "Documents"})
    q = s["questions"][-1]
    assert q.startswith("Should I move this file to ") and q.endswith("Documents: HW1 (C).pdf?")
    assert (s["docs"] / "HW1 (C).pdf").exists() and "Moved" in out
    (s["docs"] / "HW2 (C).pdf").write_text("already here")
    by_name = s["ex"].execute("move_files", {"files": ["HW2 (C).pdf"], "destination": "Documents"})
    assert "There are 2 files called" in by_name            # now ambiguous: refuses to guess
    exact = str(s["dl"] / "HW2 (C).pdf")
    out = s["ex"].execute("move_files", {"files": [exact], "destination": "Documents"})
    assert "won't overwrite" in out and (s["dl"] / "HW2 (C).pdf").exists()


def test_rename_keeps_extension_and_never_overwrites(setup):
    s = setup
    out = s["ex"].execute("rename_file", {"file": "HW3 (C).pdf", "new_name": "C homework 3"})
    assert s["questions"][-1] == "Should I rename HW3 (C).pdf to C homework 3.pdf?"
    assert (s["dl"] / "C homework 3.pdf").exists() and "Renamed" in out
    out = s["ex"].execute("rename_file", {"file": "HW1 (C).pdf", "new_name": "HW2 (C).pdf"})
    assert "won't overwrite" in out
    assert "isn't a valid" in s["ex"].execute("rename_file",
                                              {"file": "HW1 (C).pdf", "new_name": "a/b"})


def test_create_folder_is_safe_and_validated(setup):
    s = setup
    new = {"name": "Math 141", "inside": "Downloads"}
    assert "Created" in s["ex"].execute("create_folder", new)
    assert (s["dl"] / "Math 141").is_dir() and s["questions"] == []   # no confirmation needed
    assert "already exists" in s["ex"].execute("create_folder",
                                               {"name": "Math 141", "inside": "Downloads"})
    bad = {"name": "..", "inside": "Downloads"}
    assert "isn't a valid" in s["ex"].execute("create_folder", bad)
