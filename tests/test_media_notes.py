from __future__ import annotations

from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.skills.base import SkillRegistry
from echo.skills.media_notes_skills import register_media_notes_skills
from echo.system.apps import AppFinder, StartApp, launch_target

APPS = [StartApp("WhatsApp", "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"),
        StartApp("Outlook",
                 "Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows"),
        StartApp("Outlook (classic)", "Microsoft.Office.OUTLOOK.EXE.15"),
        StartApp("Microsoft Teams", "MSTeams_8wekyb3d8bbwe!MSTeams"),
        StartApp("Telegram Desktop", "Telegram.Desktop")]


def env(tmp_path):
    launched, opened = [], []
    finder = AppFinder(loader=lambda: APPS)
    reg = register_media_notes_skills(SkillRegistry(), finder, tmp_path / "Echo Notes",
                                      launcher=launched.append, browser=opened.append)
    return ToolExecutor(reg, PermissionPolicy()), launched, opened


def test_finder_exact_then_all_words_then_shortest():
    f = AppFinder(loader=lambda: APPS)
    assert f.find("outlook").name == "Outlook"                       # exact beats "(classic)"
    assert f.find("outlook classic").name == "Outlook (classic)"
    assert f.find("teams").name == "Microsoft Teams"
    assert f.find("telegram").name == "Telegram Desktop"
    assert f.find("WhatsApp.exe").name == "WhatsApp"
    assert f.find("photoshop") is None


def test_uninstallers_are_never_listed(monkeypatch):
    import json

    import echo.system.apps as apps

    fake = json.dumps([{"Name": "Telegram", "AppID": "t"},
                       {"Name": "Uninstall Telegram", "AppID": "u"},
                       {"Name": "Python 3.14 Documentation", "AppID": "d"}])

    class Out:
        returncode, stdout, stderr = 0, fake, ""

    monkeypatch.setattr(apps.subprocess, "run", lambda *a, **k: Out())
    assert [a.name for a in apps.load_start_apps()] == ["Telegram"]


def test_open_installed_app(tmp_path):
    ex, launched, _ = env(tmp_path)
    assert ex.execute("open_installed_app", {"name": "whatsapp"}) == "Opening WhatsApp."
    assert launched == [launch_target(APPS[0])]
    assert launched[0] == r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"
    assert "couldn't find" in ex.execute("open_installed_app", {"name": "photoshop"})


def test_play_music_services(tmp_path):
    ex, launched, opened = env(tmp_path)
    ex.execute("play_music", {"query": "lo-fi beats", "service": None})
    assert launched == ["spotify:search:lo-fi%20beats"]
    ex.execute("play_music", {"query": "AR Rahman", "service": "youtube"})
    ex.execute("play_music", {"query": "AR Rahman", "service": "youtube music"})
    assert opened == ["https://www.youtube.com/results?search_query=AR+Rahman",
                      "https://music.youtube.com/search?q=AR+Rahman"]


def test_notes_are_saved_and_read_back_newest_first(tmp_path):
    ex, _, _ = env(tmp_path)
    assert ex.execute("read_notes", {}) == "You don't have any notes yet."
    assert ex.execute("take_note", {"text": "Buy printer ink"}).startswith("Noted")
    ex.execute("take_note", {"text": "CS240 test 3 is on Monday"})
    out = ex.execute("read_notes", {"count": 5})
    assert out.index("CS240 test 3") < out.index("Buy printer ink")
    files = list((tmp_path / "Echo Notes").glob("Notes *.md"))
    assert len(files) == 1 and files[0].read_text(encoding="utf-8").startswith("# Echo notes")


def test_read_notes_is_read_only(tmp_path):
    reg = register_media_notes_skills(SkillRegistry(), None, tmp_path)
    assert reg.get("read_notes").read_only and not reg.get("take_note").read_only
    assert reg.get("open_installed_app") is None          # no finder -> no skill


def test_finder_understands_common_aliases():
    f = AppFinder(loader=lambda: [StartApp("Visual Studio Code", "Microsoft.VisualStudioCode")])
    assert f.find("vs code").name == "Visual Studio Code"
    assert f.find("vscode").name == "Visual Studio Code"
