

def test_a_failed_read_back_still_asks_in_plain_words():
    from echo.core.safety import PermissionPolicy
    from echo.skills.base import Risk, Skill

    def broken(_args):
        raise ValueError("can't resolve that folder")

    skill = Skill("move_files", "Move files into another allowed folder. Never overwrites.",
                  lambda **_: "ok", {"type": "object", "properties": {}}, Risk.CONFIRM,
                  confirm_question=broken)
    question = PermissionPolicy.describe(skill, {"destination": "CS240"})
    assert question == "Should I move files (destination: CS240)?"
    assert "Never overwrites" not in question


def test_unknown_arguments_from_the_model_are_ignored():
    from echo.core.executor import ToolExecutor
    from echo.core.safety import PermissionPolicy
    from echo.skills.base import Skill, SkillRegistry

    registry = SkillRegistry()
    registry.register(Skill("ping", "Ping.", lambda: "pong"))
    assert ToolExecutor(registry, PermissionPolicy()).execute("ping", {"": {}}) == "pong"
