"""File actions (Phase 3.2): delete (to the Recycle Bin), move, rename, create folder.

Changing skills are Risk.CONFIRM: Echo reads the exact files back in its yes/no question
before anything happens. Only exact files (see FileAccess.resolve_exact) - never guesses.
Nothing is ever overwritten. Private files are invisible, so they can't be touched.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from pathlib import Path

from echo.files.access import AccessDenied, FileAccess, is_sensitive_name
from echo.skills.base import Risk, Skill, SkillRegistry

log = logging.getLogger(__name__)
_BAD_NAME = set('<>:"/\\|?*')


def spoken_list(names: list[str], max_items: int = 5) -> str:
    shown = names[:max_items]
    rest = len(names) - len(shown)
    if rest:
        return ", ".join(shown) + f" and {rest} more"
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def register_file_action_skills(registry: SkillRegistry, access: FileAccess,
                                on_change: Callable[[], None] | None = None) -> SkillRegistry:
    def changed() -> None:
        access.invalidate()
        if on_change is not None:
            try:
                on_change()  # e.g. refresh the document index in the background
            except Exception:
                log.exception("on_change hook failed")

    def guarded(fn):
        def run(**kwargs) -> str:
            try:
                return fn(**kwargs)
            except AccessDenied as exc:
                return f"Not done: {exc}"
        return run

    def files_question(verb: str, fixed_to: str = ""):
        def ask(args: dict) -> str:
            try:
                paths = access.resolve_many(list(args.get("files") or []))
            except AccessDenied as exc:
                return f"{exc} Should I go ahead anyway?"  # handler will refuse; says no-op
            names = [p.name for p in paths]
            n = len(names)
            what = "this file" if n == 1 else f"these {n} files"
            dest = args.get("destination")
            to = (f" to {access.label(access.destination_folder(dest))}" if dest
                  else f" {fixed_to}" if fixed_to else "")
            return f"Should I {verb} {what}{to}: {spoken_list(names)}?"
        return ask

    # -- delete ------------------------------------------------------------------------
    def delete_files(files: list[str]) -> str:
        from send2trash import send2trash

        paths = access.resolve_many(files)
        done = []
        for p in paths:
            send2trash(str(p))
            done.append(p.name)
        changed()
        return (f"Moved {len(done)} file(s) to the Recycle Bin: {spoken_list(done)}. "
                "They can be restored from the Recycle Bin.")

    # -- move --------------------------------------------------------------------------
    def move_files(files: list[str], destination: str) -> str:
        paths = access.resolve_many(files)
        target = access.destination_folder(destination)
        clashes = [p.name for p in paths if (target / p.name).exists()]
        if clashes:
            raise AccessDenied(f"{access.label(target)} already has {spoken_list(clashes)}; "
                               "I won't overwrite anything.")
        for p in paths:
            shutil.move(str(p), str(target / p.name))
        changed()
        return f"Moved {spoken_list([p.name for p in paths])} to {access.label(target)}."

    # -- rename ------------------------------------------------------------------------
    def rename_question(args: dict) -> str:
        try:
            path = access.resolve_exact(str(args.get("file", "")))
        except AccessDenied as exc:
            return f"{exc} Should I go ahead anyway?"
        return f"Should I rename {path.name} to {_new_name(path, str(args.get('new_name', '')))}?"

    def rename_file(file: str, new_name: str) -> str:
        path = access.resolve_exact(file)
        name = _new_name(path, new_name)
        target = path.with_name(name)
        if target.exists():
            raise AccessDenied(f"{name} already exists there; I won't overwrite it.")
        if is_sensitive_name(target):
            raise AccessDenied("That new name looks like a private document name; pick another.")
        path.rename(target)
        changed()
        return f"Renamed {path.name} to {name}."

    # -- create folder ------------------------------------------------------------------
    def create_folder(name: str, inside: str) -> str:
        parent = access.destination_folder(inside)
        clean = name.strip()
        if not clean or any(c in _BAD_NAME for c in clean) or clean in (".", ".."):
            raise AccessDenied(f"{name!r} isn't a valid folder name.")
        target = parent / clean
        if target.exists():
            return f"{access.label(target)} already exists."
        target.mkdir()
        changed()
        return f"Created the folder {access.label(target)}."

    files_param = {"type": "array", "items": {"type": "string"},
                   "description": "exact file names or paths, as returned by find_files"}
    for skill in (
        Skill("delete_files",
              "Delete files by moving them to the Recycle Bin (restorable). First use "
              "find_files and tell the user which files; pass the exact names or paths. The "
              "user is asked to confirm the exact list before anything is deleted.",
              guarded(delete_files),
              {"type": "object", "properties": {"files": files_param}, "required": ["files"]},
              Risk.CONFIRM, files_question("move", "to the Recycle Bin")),
        Skill("move_files",
              "Move files into another allowed folder (e.g. Documents or a sub-folder). Never "
              "overwrites. The user confirms the exact list first.",
              guarded(move_files),
              {"type": "object", "properties": {
                  "files": files_param,
                  "destination": {"type": "string", "description": "target folder"}},
               "required": ["files", "destination"]},
              Risk.CONFIRM, files_question("move")),
        Skill("rename_file",
              "Rename one file (same folder, keeps its extension if none is given). Never "
              "overwrites. The user confirms first.",
              guarded(rename_file),
              {"type": "object", "properties": {
                  "file": {"type": "string", "description": "exact file name or path"},
                  "new_name": {"type": "string", "description": "the new file name"}},
               "required": ["file", "new_name"]},
              Risk.CONFIRM, rename_question),
        Skill("create_folder",
              "Create a new folder inside one of the allowed folders.",
              guarded(create_folder),
              {"type": "object", "properties": {
                  "name": {"type": "string", "description": "new folder name"},
                  "inside": {"type": "string", "description": "e.g. Downloads or Documents"}},
               "required": ["name", "inside"]},
              Risk.SAFE),
    ):
        registry.register(skill)
    return registry


def _new_name(path: Path, new_name: str) -> str:
    name = new_name.strip().strip('"')
    if not name or any(c in _BAD_NAME for c in name) or name in (".", ".."):
        raise AccessDenied(f"{new_name!r} isn't a valid file name.")
    if not Path(name).suffix and path.suffix:
        name += path.suffix  # "rename it to notes" keeps .pdf
    return name
