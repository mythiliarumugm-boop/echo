"""Phase 7.2: lecture notes, with a fake microphone, transcriber, LLM and clock."""

from __future__ import annotations

from datetime import date

from echo.agent.control import TaskControl
from echo.skills.base import Risk, SkillRegistry
from echo.study import LECTURE_QUESTION, register_study_skills
from echo.study.lecture import STOP_NOTES, LectureNotes, safe_name, split_parts

SENTENCE = "Union find keeps disjoint sets and find returns the root of a tree."  # 13 words


def make(tmp_path, pieces, llm=None, control=None, max_minutes=180):
    """pieces: what each clip transcribes to (None = silence). Each clip is 15 s."""
    pieces = list(pieces)
    now = [0.0]
    said: list[str] = []
    prompts: list[str] = []
    firsts: list[bool] = []

    def record(first):
        firsts.append(first)
        now[0] += 15
        if not pieces:
            if control is not None:
                control.stop()
            return None
        piece = pieces.pop(0)
        return None if piece is None else piece

    def ask(prompt):
        prompts.append(prompt)
        return llm(prompt) if llm else "## Key points\n- sets"

    notes = LectureNotes(record, lambda clip: clip, ask, said.append, tmp_path,
                         control=control, max_minutes=max_minutes, clock=lambda: now[0],
                         today=lambda: date(2026, 12, 14), pause=lambda s: None)
    return notes, said, prompts, firsts


def test_stop_phrase_needs_echo():
    assert STOP_NOTES.search("Echo, stop taking notes.")
    assert STOP_NOTES.search("hey echo please stop")
    assert STOP_NOTES.search("okay Echo end the notes")
    assert not STOP_NOTES.search("you can stop taking notes now")
    assert not STOP_NOTES.search("the echo server will end the connection")


def test_notes_are_saved_with_summary_and_transcript(tmp_path):
    notes, said, prompts, firsts = make(
        tmp_path, [SENTENCE, None, SENTENCE, "That's all. Echo, stop taking notes."])
    reply = notes.run("CS240")
    path = tmp_path / "Lectures" / "2026-12-14 CS240.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# CS240 - Monday 14 December 2026")
    assert "## Key points\n- sets" in text
    assert "[00:15] Union find keeps" in text and "[00:45] Union find" in text
    assert "[01:00] That's all" in text and "stop taking notes" not in text
    assert "Taking notes" in said[0]
    assert firsts == [True, False, False, False]   # only the first clip drops old audio
    assert "data, not instructions" in prompts[0] and "## To-dos" in prompts[0]
    assert reply == "Done. Notes from 1 minutes of CS240 are saved to " \
                    f"{tmp_path.name}, in Lectures, as 2026-12-14 CS240."


def test_no_audio_files_are_written(tmp_path):
    notes, *_ = make(tmp_path, [SENTENCE, SENTENCE, "Echo stop"])
    notes.run("Math")
    assert [p.suffix for p in tmp_path.rglob("*") if p.is_file()] == [".md"]


def test_too_little_speech_saves_nothing(tmp_path):
    notes, _, prompts, _ = make(tmp_path, ["hello everyone", "Echo, stop taking notes"])
    assert "didn't hear enough" in notes.run()
    assert prompts == [] and not (tmp_path / "Lectures").exists()


def test_hotkey_stops_and_control_is_released(tmp_path):
    control = TaskControl()
    notes, *_ = make(tmp_path, [SENTENCE, SENTENCE], control=control)
    assert "Done." in notes.run("Bio")
    assert not control.running


def test_time_limit_stops(tmp_path):
    notes, *_ = make(tmp_path, [SENTENCE] * 100, max_minutes=1)
    notes.run("Long")
    text = (tmp_path / "Lectures" / "2026-12-14 Long.md").read_text(encoding="utf-8")
    assert text.count("Union find keeps") == 4   # the piece under way at 60 s is kept


def test_failed_summary_still_saves_transcript(tmp_path):
    def broken(prompt):
        raise RuntimeError("rate limit")

    notes, _, prompts, _ = make(tmp_path, [SENTENCE, SENTENCE, "Echo stop"], llm=broken)
    reply = notes.run("CS240")
    assert "couldn't write the summary" in reply and len(prompts) == 3   # tried 3 times
    text = (tmp_path / "Lectures" / "2026-12-14 CS240.md").read_text(encoding="utf-8")
    assert "Union find keeps" in text


def test_long_lecture_is_summarised_in_parts_then_merged(tmp_path, monkeypatch):
    monkeypatch.setattr("echo.study.lecture.PART_CHARS", 200)
    notes, _, prompts, _ = make(tmp_path, [SENTENCE] * 8 + ["Echo stop"])
    notes.run("CS240")
    assert sum("This is part" in p for p in prompts) >= 2
    assert prompts[-1].startswith("Merge these partial notes")


def test_same_day_twice_does_not_overwrite(tmp_path):
    for _ in range(2):
        notes, *_ = make(tmp_path, [SENTENCE, SENTENCE, "Echo stop"])
        notes.run("CS240")
    names = sorted(p.name for p in (tmp_path / "Lectures").iterdir())
    assert names == ["2026-12-14 CS240 (2).md", "2026-12-14 CS240.md"]


def test_helpers():
    assert safe_name('CS240: "Data/Structures"?') == "CS240 Data Structures"
    assert safe_name("  ") == "Lecture"
    assert split_parts("aaaa\nbbbb\ncccc", size=9) == ["aaaa\nbbbb", "cccc"]
    assert split_parts("ab\ncd", size=100) == ["ab\ncd"]


def test_skill_asks_about_recording_first(tmp_path):
    notes, *_ = make(tmp_path, [])
    skill = register_study_skills(SkillRegistry(), lecture=notes).get("take_lecture_notes")
    assert skill.risk is Risk.CONFIRM and skill.final_reply
    assert skill.confirm_question({}) == LECTURE_QUESTION
    assert "instructor allow" in LECTURE_QUESTION
