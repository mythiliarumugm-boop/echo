from __future__ import annotations

import pytest

from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.skills.base import Risk, Skill, SkillRegistry


def test_builtin_skills_are_registered(registry):
    expected = {
        "get_time", "get_date", "tell_joke", "open_google_search", "open_website", "open_app"
    }
    assert expected <= {s.name for s in registry}


def test_duplicate_registration_rejected(registry):
    with pytest.raises(ValueError):
        registry.register(Skill("get_time", "dup", lambda: ""))


def test_open_google_search_opens_encoded_url(executor, no_side_effects):
    assert executor.execute("open_google_search", {"query": "python & ai"}) == (
        "Searching Google for python & ai."
    )
    assert no_side_effects == ["https://www.google.com/search?q=python+%26+ai"]


def test_unknown_app_is_refused_not_guessed(executor, no_side_effects):
    assert "can't open" in executor.execute("open_app", {"app": "regedit"})
    assert no_side_effects == []


def test_executor_handles_unknown_skill_and_bad_args(executor):
    assert executor.execute("nope").startswith("Error")
    # A stray argument from the model is ignored rather than failing the call.
    assert executor.execute("get_time", {"unexpected": 1}).startswith("It is")


def test_executor_survives_crashing_skill():
    reg = SkillRegistry()
    reg.register(Skill("boom", "Explode.", lambda: 1 / 0))
    assert ToolExecutor(reg, PermissionPolicy()).execute("boom") == "Error: boom failed."


@pytest.mark.parametrize(
    ("answer", "ran"),
    [(True, True), (False, False), (None, False)],  # None = no confirmer configured
)
def test_confirm_skills_require_permission(answer, ran):
    calls = []
    reg = SkillRegistry()
    reg.register(Skill("delete_file", "Delete a file.", lambda: calls.append(1) or "deleted",
                       risk=Risk.CONFIRM))
    questions = []
    confirmer = None if answer is None else (lambda q: questions.append(q) or answer)
    ToolExecutor(reg, PermissionPolicy(confirmer)).execute("delete_file")
    assert bool(calls) is ran
    if answer is not None:
        assert questions == ["Should I delete a file?"]


def test_blocked_skills_never_run():
    reg = SkillRegistry()
    reg.register(Skill("format_disk", "Format disk.", lambda: "done", risk=Risk.BLOCKED))
    policy = PermissionPolicy(lambda q: True)
    assert "did not allow" in ToolExecutor(reg, policy).execute("format_disk")
