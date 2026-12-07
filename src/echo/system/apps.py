"""Every app in the Start menu (desktop and Store apps), found with Windows' Get-StartApps.

Launching uses the same ID Windows uses: `shell:AppsFolder\\<AppID>`. Uninstallers and
help/readme entries are left out so "open Telegram" never runs "Uninstall Telegram".
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)

_SKIP = re.compile(r"uninstall|readme|help|documentation|release notes|website|license",
                   re.IGNORECASE)


@dataclass(frozen=True)
class StartApp:
    name: str
    app_id: str


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9+#]+", text.lower()) if w]


def load_start_apps() -> list[StartApp]:
    """Ask Windows for the Start-menu apps (about a second)."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
        capture_output=True, text=True, timeout=30, creationflags=0x08000000)
    if out.returncode != 0 or not out.stdout.strip():
        log.warning("Get-StartApps failed: %s", out.stderr.strip()[:200])
        return []
    data = json.loads(out.stdout)
    data = data if isinstance(data, list) else [data]
    return [StartApp(d["Name"], d["AppID"]) for d in data
            if d.get("Name") and d.get("AppID") and not _SKIP.search(d["Name"])]


class AppFinder:
    def __init__(self, loader=load_start_apps, cache_seconds: float = 600.0) -> None:
        self._loader = loader
        self._cache_seconds = cache_seconds
        self._apps: list[StartApp] = []
        self._loaded_at = float("-inf")

    def apps(self) -> list[StartApp]:
        if time.monotonic() - self._loaded_at > self._cache_seconds:
            try:
                self._apps = self._loader()
            except Exception as exc:
                log.warning("could not list Start-menu apps: %s", exc)
            self._loaded_at = time.monotonic()
        return self._apps

    def find(self, name: str) -> StartApp | None:
        """Exact name first; else every spoken word appears in the app name (shortest wins)."""
        from echo.system.windows import APPS, app_key

        key = app_key(name)  # known aliases: "vs code" -> Visual Studio Code, "calc", ...
        if key is not None:
            name = APPS[key][2]
        wanted = _words(name.replace(".exe", ""))
        if not wanted:
            return None
        apps = self.apps()
        exact = [a for a in apps if _words(a.name) == wanted]
        if exact:
            return exact[0]
        matches = [a for a in apps if all(w in _words(a.name) for w in wanted)]
        if not matches:  # allow partial words: "whatsap" / "vscode"-style typos are rarer
            matches = [a for a in apps if all(w in a.name.lower() for w in wanted)]
        return min(matches, key=lambda a: len(a.name)) if matches else None

    def names(self, limit: int = 40) -> list[str]:
        return sorted(a.name for a in self.apps())[:limit]


def launch_target(app: StartApp) -> str:
    return f"shell:AppsFolder\\{app.app_id}"
