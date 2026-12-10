"""The single gate for file access. See echo/files/__init__.py."""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

# File names that suggest identity, legal, money, health or job-application documents.
SENSITIVE_NAME = re.compile(
    r"visa|i[-_ ]?94|i[-_ ]?20\b|passport|sevis|green ?card|\bead\b|transcript|mark ?sheet|"
    r"grade ?report|affidavit|financial ?(support|aid|statement)|payment|bank|"
    r"(bank|account|card|financial) ?statement|\btax(es)?\b|tax ?return|\bw[-_ ]?2\b|1099|ssn|"
    r"social ?security|medical|patient|prescription|health ?(record|report|insurance|form)|"
    r"lab ?report|insurance|resume|"
    r"\bcv\b|cover ?letter|docusign|biographical|aadhaa?r|pan ?card|salary|pay ?slip|pay ?stub|"
    r"offer ?letter|birth ?cert|marriage ?cert|driver|licen[cs]e|password|credential|\.kdbx$|"
    r"id ?card|(^|[_\W])sof([_\W]|$)|immigration|clearance|@|^desktop\.ini$|^thumbs\.db$",
    re.IGNORECASE,
)
# Strong signs inside the text that a document is personal/identity/financial.
# Form fields WITH a value ("Date of birth: 01/02/2003"), not topic words: a psychology
# lecture that mentions "diagnosis" or a paper about "medical records" is not personal.
SENSITIVE_TEXT = re.compile(
    r"(passport (no|number)|date of birth|\bd\.?o\.?b\.?|social security (no|number)|\bssn|"
    r"account (no|number)|routing (no|number)|\biban|swift code|aadhaa?r (no|number)|"
    r"card number|\bcvv|admission (record )?number|i-94 number|sevis id|patient (name|id)|"
    r"mrn|medical record (no|number))\s*[:#]\s*\S",
    re.IGNORECASE,
)
EXCLUDED_DIRS = {".venv", "venv", ".git", "node_modules", "__pycache__", "AppData", "site-packages",
                 "$RECYCLE.BIN", ".cache", ".idea", ".vscode"}
READABLE = {".txt", ".md", ".markdown", ".pdf", ".docx", ".csv", ".json", ".py", ".c", ".java",
            ".html", ".log"}


class AccessDenied(Exception):
    """A path outside the allowed folders, excluded, sensitive, or not found."""



# Spoken words and the short forms used in file names ("homework 5" -> HW5.pdf).
ALIASES: dict[str, tuple[str, ...]] = {
    "homework": ("hw",), "hw": ("homework",),
    "assignment": ("assign", "hw"), "lecture": ("lec",), "lec": ("lecture",),
    "chapter": ("ch",), "ch": ("chapter",), "project": ("proj",),
    "exercise": ("ex",), "number": ("no",),
}
_EDGE_L, _EDGE_R = r"(?<![a-z0-9])", r"(?![a-z0-9])"


def _search_terms(query: str) -> list[tuple[re.Pattern[str], re.Pattern[str]]]:
    """(loose, whole-token) patterns per search term. A word followed by a number
    becomes one term, so "homework 5" matches HW5.pdf, hw_5.pdf and Homework 05.pdf
    but not HW15.pdf."""
    raw = [w for w in re.split(r"[\s_\-.,()]+", query.lower()) if w]
    terms: list[str] = []
    i = 0
    while i < len(raw):
        word = raw[i]
        if word.isdigit():
            terms.append(rf"(?<!\d)0*{int(word)}(?!\d)")
            i += 1
            continue
        names = "|".join(re.escape(w) for w in (word, *ALIASES.get(word, ())))
        if i + 1 < len(raw) and raw[i + 1].isdigit():
            terms.append(rf"(?:{names})[\s_\-.#]*0*{int(raw[i + 1])}(?!\d)")
            i += 2
            continue
        if len(word) > 1:
            terms.append(rf"(?:{names})")
        i += 1
    return [(re.compile(t), re.compile(_EDGE_L + t + _EDGE_R)) for t in terms]



DOCUMENTS = (".pdf", ".docx", ".doc", ".pptx", ".ppt", ".txt", ".md", ".xlsx")


def _is_document(name: str) -> bool:
    """When names match equally well, a document beats code, zips and shortcuts."""
    return name.lower().endswith(DOCUMENTS)


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _short_forms(query: str) -> list[list[str]]:
    """The query with each word swapped for its short forms ("homework 5" -> "hw 5")."""
    words = query.lower().split()
    return [[ALIASES[w][0] if w in ALIASES else w for w in words]]

@dataclass(frozen=True)
class Entry:
    path: Path
    display: str          # e.g. "Downloads\\HW3 (C).pdf"
    is_dir: bool
    size: int
    modified: float

    def describe(self) -> str:
        when = dt.datetime.fromtimestamp(self.modified).strftime("%d %b %Y")
        if self.is_dir:
            return f"[folder] {self.display}  (modified {when})"
        size = (f"{self.size / 1e6:.1f} MB" if self.size >= 1e6
                else f"{max(1, self.size // 1024)} KB")
        return f"{self.display}  ({size}, modified {when})"


_private_words: tuple[str, ...] = ()


def set_private_words(words) -> None:
    """Extra words that mark a file as private, e.g. the user's own name ([files].private_words)."""
    global _private_words
    _private_words = tuple(w.lower() for w in words if w.strip())


def is_sensitive_name(path: Path) -> bool:
    name = path.name.lower()
    return bool(SENSITIVE_NAME.search(path.name)) or any(w in name for w in _private_words)


def is_sensitive_text(text: str) -> bool:
    return bool(SENSITIVE_TEXT.search(text[:20000]))


class FileAccess:
    def __init__(self, roots: list[Path], excluded: list[Path] | None = None,
                 max_read_chars: int = 4000, cache_seconds: float = 15.0) -> None:
        self.roots = [r.resolve() for r in roots if r.exists()]
        self.excluded = [e.resolve() for e in (excluded or [])]
        self.max_read_chars = max_read_chars
        self.cache_seconds = cache_seconds
        self._cache: tuple[float, list[Entry]] | None = None
        self._hidden: list[Path] = []  # private files seen in the last scan (names only)

    # -- rules -----------------------------------------------------------------------
    def label(self, path: Path) -> str:
        home = Path.home().resolve()
        try:
            return str(path.relative_to(home))
        except ValueError:
            return str(path)

    def root_of(self, path: Path) -> Path | None:
        for root in self.roots:
            if path == root or path.is_relative_to(root):
                return root
        return None

    def is_excluded(self, path: Path) -> bool:
        if any(path == e or path.is_relative_to(e) for e in self.excluded):
            return True
        return any(part in EXCLUDED_DIRS or part.startswith(".") for part in path.parts[-6:])

    def allowed(self, path: Path) -> bool:
        path = path.resolve()
        return self.root_of(path) is not None and not self.is_excluded(path)

    # -- browsing --------------------------------------------------------------------
    def _entry(self, path: Path) -> Entry:
        st = path.stat()
        return Entry(path, self.label(path), path.is_dir(), st.st_size, st.st_mtime)

    def all_files(self) -> list[Entry]:
        """Every visible file under the roots (cached briefly; skips excluded and sensitive)."""
        if self._cache and time.monotonic() - self._cache[0] < self.cache_seconds:
            return self._cache[1]
        found: list[Entry] = []
        hidden: list[Path] = []
        for root in self.roots:
            for dirpath, dirnames, filenames in os.walk(root):
                here = Path(dirpath)
                dirnames[:] = [d for d in dirnames
                               if not self.is_excluded(here / d) and not d.startswith(".")]
                for name in filenames:
                    p = here / name
                    if name.startswith((".", "~$")):
                        continue
                    if is_sensitive_name(p):
                        hidden.append(p)
                        continue
                    try:
                        found.append(self._entry(p))
                    except OSError:
                        continue
                if len(found) > 50000:
                    break
        self._cache = (time.monotonic(), found)
        self._hidden = hidden
        return found

    def resolve_folders(self, where: str) -> list[Path]:
        """'downloads' / 'documents' / 'desktop' (every root with that name, e.g. both
        Documents and OneDrive\\Documents), or a path / sub-folder inside an allowed root."""
        key = where.strip().strip("\\/").replace("/", "\\").lower()
        if key in ("", "all", "everything"):
            raise AccessDenied("Say which folder: " + ", ".join(self.label(r) for r in self.roots))
        named = [r for r in self.roots
                 if r.name.lower() == key or self.label(r).lower() == key]
        if named:
            return named
        raw = where.strip().replace("/", "\\")
        candidate = Path(raw).expanduser()
        candidates = ([candidate] if candidate.is_absolute()
                      else [r / raw for r in self.roots] + [Path.home() / raw])
        found = [c.resolve() for c in candidates if c.resolve().is_dir() and self.allowed(c)]
        if found:
            return list(dict.fromkeys(found))
        raise AccessDenied(f"I can't see a folder called {where!r} in "
                           + ", ".join(self.label(r) for r in self.roots) + ".")

    def list_folder(self, where: str, limit: int = 25) -> tuple[list[Entry], int]:
        entries, hidden = [], 0
        for folder in self.resolve_folders(where):
            try:
                children = list(folder.iterdir())
            except OSError:
                continue
            for p in children:
                if p.name.startswith((".", "~$")) or self.is_excluded(p.resolve()):
                    continue
                if p.is_file() and is_sensitive_name(p):
                    hidden += 1
                    continue
                try:
                    entries.append(self._entry(p))
                except OSError:
                    continue
        entries.sort(key=lambda e: e.modified, reverse=True)
        return entries[:limit], hidden

    def find(self, query: str, limit: int = 15, kind: str = "",
             require_all: bool = False) -> list[Entry]:
        """Files whose name matches the words in `query` (all words first, then most words)."""
        terms = _search_terms(query)
        kind = kind.lower().lstrip(".")
        scored = []
        for e in self.all_files():
            name = e.path.name.lower()
            if kind and not name.endswith("." + kind):
                continue
            hits = sum(1 for loose, _ in terms if loose.search(name))
            if terms and (hits == 0 or (require_all and hits < len(terms))):
                continue
            whole = sum(1 for _, exact in terms if exact.search(name))
            scored.append((hits / max(1, len(terms)), whole, _is_document(name),
                           e.modified, e))
        scored.sort(key=lambda t: t[:4], reverse=True)
        return [t[4] for t in scored[:limit]]

    def closest(self, query: str, limit: int = 5, cutoff: float = 0.45) -> list[Entry]:
        """Files whose names look most like `query`, for when nothing matches by word
        ("hw5 grpahs" -> "HW6 Graphs.pdf"). Spelling slips and short forms are fine."""
        from difflib import SequenceMatcher

        wanted = {_squash(query)} | {_squash(" ".join(v)) for v in _short_forms(query)}
        wanted.discard("")
        scored = []
        numbers = re.findall(r"\d+", query)
        for e in self.all_files():
            stem = _squash(e.path.stem)
            if any(not re.search(rf"(?<!\d)0*{int(n)}(?!\d)", stem) for n in numbers):
                continue  # "hw5" never suggests HW6 or Zoom
            score = max((SequenceMatcher(None, w, stem).ratio() for w in wanted), default=0)
            if score >= cutoff:
                scored.append((score, _is_document(e.path.name), e.modified, e))
        best = max((t[0] for t in scored), default=0)
        # Names within 0.25 of the best count as equally close: documents go first.
        scored.sort(key=lambda t: (t[0] >= best - 0.25, t[1], t[0], t[2]), reverse=True)
        return [t[3] for t in scored[:limit]]

    def hidden_matches(self, query: str) -> int:
        """How many PRIVATE files match - so Echo can say 'it's there but private'."""
        self.all_files()
        words = [w for w in re.split(r"[\s_\-.,()]+", query.lower()) if len(w) > 1]
        return sum(1 for p in self._hidden if words and any(w in p.name.lower() for w in words))

    # -- reading ---------------------------------------------------------------------
    def resolve_file(self, name_or_path: str) -> Path:
        """An exact path inside an allowed root, or the best single name match."""
        raw = name_or_path.strip().strip('"')
        candidate = Path(raw).expanduser()
        options = [candidate] if candidate.is_absolute() else (
            [r / raw for r in self.roots] + [Path.home() / raw])
        for c in options:
            c = c.resolve()
            if c.is_file():
                if not self.allowed(c):
                    raise AccessDenied(f"{raw} is outside the folders I'm allowed to use.")
                if is_sensitive_name(c):
                    raise AccessDenied(
                        f"{c.name} looks like a private document, so I won't open it.")
                return c
        # Fall back to a name search - but EVERY word of the name must match (the extension
        # is not a word), so "does-not-exist.pdf" can never pick some other random PDF.
        stem = Path(raw).stem if Path(raw).suffix else raw
        kind = Path(raw).suffix.lstrip(".")
        matches = self.find(stem, limit=1, kind=kind, require_all=True)
        if not matches:
            if self.hidden_matches(stem):
                raise AccessDenied(
                    f"A file matching {raw!r} exists, but it looks like a private document "
                    "(ID, visa, transcript, medical, finance or resume), so I won't open or "
                    "read it.")
            raise AccessDenied(f"I couldn't find a file called {raw!r} in the allowed folders.")
        return matches[0].path

    # -- strict resolution for actions that change things -------------------------------
    def resolve_exact(self, name_or_path: str) -> Path:
        """For delete/move/rename: an exact path, or a file name that matches exactly ONE
        visible file. Never a fuzzy guess - a wrong guess here could lose the wrong file."""
        raw = name_or_path.strip().strip('"').replace("/", "\\")
        candidate = Path(raw).expanduser()
        if candidate.is_absolute() or "\\" in raw:
            options = [candidate] if candidate.is_absolute() else (
                [r / raw for r in self.roots] + [Path.home() / raw])
            for c in options:
                c = c.resolve()
                if c.exists():
                    if not self.allowed(c) or is_sensitive_name(c):
                        raise AccessDenied(f"{raw} is private or outside my allowed folders.")
                    return c
            raise AccessDenied(f"{raw} doesn't exist.")
        same = [e.path for e in self.all_files() if e.path.name.lower() == raw.lower()]
        if len(same) == 1:
            return same[0]
        if len(same) > 1:
            raise AccessDenied(
                f"There are {len(same)} files called {raw}: "
                + "; ".join(self.label(p) for p in same[:5]) + ". Say which one (use the path).")
        if self.hidden_matches(Path(raw).stem):
            raise AccessDenied(f"{raw} looks like a private document, so I won't touch it.")
        raise AccessDenied(f"No file called exactly {raw!r}. Use find_files to get exact names.")

    def resolve_many(self, names: list[str], limit: int = 25) -> list[Path]:
        if not names:
            raise AccessDenied("No files were given.")
        if len(names) > limit:
            raise AccessDenied(f"That's {len(names)} files - I do at most {limit} at a time.")
        paths = list(dict.fromkeys(self.resolve_exact(n) for n in names))
        return paths

    def destination_folder(self, where: str) -> Path:
        folders = self.resolve_folders(where)
        if len(folders) > 1:
            raise AccessDenied(f"{where!r} could mean " + " or ".join(
                self.label(f) for f in folders) + ". Say which one.")
        return folders[0]

    def invalidate(self) -> None:
        self._cache = None

    def read(self, name_or_path: str) -> tuple[Path, str]:
        from echo.knowledge.loaders import SUPPORTED, load_file

        path = self.resolve_file(name_or_path)
        suffix = path.suffix.lower()
        if suffix not in READABLE:
            raise AccessDenied(f"I can't read {suffix or 'this kind of'} files yet.")
        if suffix in SUPPORTED:
            text = "\n".join(
                (f"[{s.location}] " if s.location else "") + s.text for s in load_file(path))
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
        if is_sensitive_text(text):
            raise AccessDenied(f"{path.name} contains personal details, so I won't read it out.")
        if not text.strip():
            raise AccessDenied(f"{path.name} has no readable text (it may be scanned images).")
        return path, text
