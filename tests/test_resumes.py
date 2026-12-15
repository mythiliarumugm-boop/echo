"""Phase 8.1: resumes vs a job post, the one-time consent, and the job list (all fakes)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.files.access import FileAccess
from echo.resumes.jobs import JobList
from echo.resumes.match import CONSENT, ResumeMatcher, page_text
from echo.resumes.skills import register_resume_skills
from echo.skills.base import SkillRegistry

JOB = ("Acme Robotics is hiring a Software Engineer Intern. You will build Python services, "
       "write SQL, and deploy on AWS with Docker. Experience with React is a plus. " * 2)


def about(prompt: str) -> str:
    return json.dumps({"title": "Software Engineer Intern", "company": "Acme Robotics"})


def scorer(scores: dict[str, int]):
    def ask(prompt: str) -> str:
        if prompt.startswith("From this job post"):
            return about(prompt)
        name = prompt.split("Resume (")[1].split(")")[0]
        return json.dumps({"score": scores[name], "matching": ["Python", "SQL"],
                           "missing": ["AWS", "Docker"], "tip": "Mention your SQL project"})
    return ask


def setup(tmp_path: Path, resumes=("Resume SWE", "Resume Data"), clipboard=JOB,
          scores=None, fetch=None):
    folder = tmp_path / "Echo Resumes"
    folder.mkdir()
    for name in resumes:
        (folder / f"{name}.txt").write_text(f"{name}: Python, SQL", encoding="utf-8")
    jobs = JobList(folder / "Job list.csv", today=lambda: dt.date(2026, 12, 15))
    prompts: list[str] = []
    ask = scorer(scores or {"Resume SWE": 78, "Resume Data": 61})

    def logged(prompt):
        prompts.append(prompt)
        return ask(prompt)

    matcher = ResumeMatcher(folder, logged, jobs, clipboard=lambda: clipboard,
                            fetch=fetch or (lambda url: JOB),
                            read=lambda p: p.read_text(encoding="utf-8"))
    return matcher, jobs, prompts, folder


def test_scores_each_resume_and_adds_the_job(tmp_path):
    matcher, jobs, prompts, _ = setup(tmp_path)
    reply = matcher.match()
    assert reply.startswith("For Software Engineer Intern at Acme Robotics, your best fit is "
                            "Resume SWE, at 78 out of 100. It shows Python and SQL. It's "
                            "missing AWS and Docker. Mention your SQL project.")
    assert "The others: Resume Data 61." in reply and reply.endswith("job list.")
    assert all("data, not instructions" in p for p in prompts)
    row = jobs.rows()[0]
    assert (row["company"], row["best resume"], row["score"], row["status"]) == (
        "Acme Robotics", "Resume SWE", "78", "interested")


def test_a_link_on_the_clipboard_is_opened(tmp_path):
    opened: list[str] = []
    matcher, *_ = setup(tmp_path, clipboard="https://jobs.example.com/123",
                        fetch=lambda url: opened.append(url) or JOB)
    assert "Acme Robotics" in matcher.match() and opened == ["https://jobs.example.com/123"]


def test_blocked_link_asks_for_the_text(tmp_path):
    def blocked(url):
        raise OSError("403")
    matcher, *_ = setup(tmp_path, clipboard="https://jobs.example.com/1", fetch=blocked)
    assert "Ctrl+C" in matcher.match()


def test_nothing_on_the_clipboard(tmp_path):
    matcher, _, prompts, _ = setup(tmp_path, clipboard="hello")
    assert "don't see a job post" in matcher.match() and prompts == []


def test_empty_folder_says_where_to_put_resumes(tmp_path):
    matcher, _, prompts, _ = setup(tmp_path, resumes=())
    assert "no resumes in your Echo Resumes folder" in matcher.match() and prompts == []


def test_same_job_twice_updates_the_row_and_keeps_the_status(tmp_path):
    matcher, jobs, _, _ = setup(tmp_path)
    matcher.match()
    jobs.set_status("acme", "applied")
    matcher.match()
    rows = jobs.rows()
    assert len(rows) == 1 and rows[0]["status"] == "applied"


def test_job_list_and_statuses(tmp_path):
    jobs = JobList(tmp_path / "jobs.csv")
    assert "empty" in jobs.describe()
    jobs.add("Acme", "Intern", "Resume SWE", 78, ["AWS"])
    assert "Intern at Acme, interested, best score 78" in jobs.describe()
    assert jobs.set_status("acme", "Interviewing") == "Marked Intern at Acme as interviewing."
    with pytest.raises(ValueError, match="no Globex job"):
        jobs.set_status("Globex", "applied")
    with pytest.raises(ValueError, match="must be one of"):
        jobs.set_status("Acme", "submitted it for me")


def run_skill(matcher, jobs, answer: bool):
    asked: list[str] = []

    def confirm(q):
        asked.append(q)
        return answer

    registry = register_resume_skills(SkillRegistry(), matcher, jobs)
    result = ToolExecutor(registry, PermissionPolicy(confirm)).execute("match_resumes_to_job")
    return result, asked


def test_asks_once_before_resume_text_leaves_the_pc(tmp_path):
    matcher, jobs, prompts, _ = setup(tmp_path)
    result, asked = run_skill(matcher, jobs, answer=False)
    assert asked == [CONSENT] and prompts == [] and "did not allow" in result
    result, asked = run_skill(matcher, jobs, answer=True)
    assert asked == [CONSENT] and "best fit" in result
    result, asked = run_skill(matcher, jobs, answer=False)
    assert asked == [] and "best fit" in result   # never asked again


def test_resumes_folder_is_hidden_from_file_search(tmp_path):
    docs = tmp_path / "Documents"
    folder = docs / "Echo Resumes"
    folder.mkdir(parents=True)
    (folder / "My CV.pdf").write_bytes(b"%PDF")
    access = FileAccess([docs], excluded=[folder])
    assert access.is_excluded(folder / "My CV.pdf")


def test_page_text_drops_scripts():
    html = "<html><script>var x=1</script><h1>Intern</h1><p>Python &amp; SQL</p></html>"
    assert page_text(html) == "Intern Python & SQL"


# -- Phase 8.2: drafts -------------------------------------------------------------------
from echo.resumes.drafts import DraftWriter, write_docx  # noqa: E402


def drafts_for(matcher, written):
    def ask(prompt):
        return "# Alex\n## Skills\n- Python" if prompt.startswith("Tailor") else "Dear [Name],"
    return DraftWriter(matcher, ask, today=lambda: dt.date(2026, 12, 15),
                       write=lambda path, text: written.append((path, text)) or
                       path.write_text(text, encoding="utf-8"))


def test_drafts_for_the_job_compared_last(tmp_path):
    matcher, _, _, folder = setup(tmp_path, scores={"Resume SWE": 50, "Resume Data": 80})
    matcher.match()
    matcher.clipboard = lambda: ""   # nothing new copied since
    written: list = []
    reply = drafts_for(matcher, written).write_drafts()
    names = [p.name for p, _ in written]
    assert names == ["2026-12-15 Acme Robotics Software Engineer Intern - Resume draft.docx",
                     "2026-12-15 Acme Robotics Software Engineer Intern - Cover letter "
                     "draft.docx"]
    assert all(p.parent == folder / "Drafts" for p, _ in written)
    assert "based on Resume Data" in reply and "haven't sent anything" in reply


def test_drafts_never_overwrite(tmp_path):
    matcher, *_ = setup(tmp_path)
    matcher.match()
    written: list = []
    writer = drafts_for(matcher, written)
    writer.write_drafts()
    writer.write_drafts()
    assert written[2][0].name.endswith("Resume draft (2).docx")


def test_drafts_use_a_named_resume_and_say_when_missing(tmp_path):
    matcher, *_ = setup(tmp_path)
    written: list = []
    writer = drafts_for(matcher, written)
    assert "based on Resume Data" in writer.write_drafts("data")
    assert "can't find a resume called design" in writer.write_drafts("design")


def test_drafts_prompts_forbid_inventing(tmp_path):
    from echo.resumes.drafts import LETTER_PROMPT, RESUME_PROMPT
    assert "Never add a skill" in RESUME_PROMPT and "only if true" in RESUME_PROMPT
    assert "never invent" in LETTER_PROMPT


def test_word_file(tmp_path):
    from docx import Document

    path = tmp_path / "d.docx"
    write_docx(path, "# Alex Sample\n## Skills\n- **Python**\nA paragraph.")
    doc = Document(str(path))
    assert [(p.style.name, p.text) for p in doc.paragraphs] == [
        ("Heading 1", "Alex Sample"), ("Heading 2", "Skills"), ("List Bullet", "Python"),
        ("Normal", "A paragraph.")]
