"""Turn files into text sections that remember where they came from (page / heading)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SUPPORTED = {".txt", ".md", ".markdown", ".pdf", ".docx"}


@dataclass(frozen=True)
class Section:
    text: str
    location: str = ""  # "page 3", "Notice period", "Lease > Termination", ...


def load_file(path: Path) -> list[Section]:
    suffix = path.suffix.lower()
    if suffix in (".txt",):
        return _plain(path.read_text(encoding="utf-8", errors="replace"))
    if suffix in (".md", ".markdown"):
        return _markdown(path.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".pdf":
        return _pdf(path)
    if suffix == ".docx":
        return _docx(path)
    raise ValueError(f"Unsupported file type: {path.suffix}")


def _plain(text: str) -> list[Section]:
    text = text.strip()
    return [Section(text)] if text else []


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def _markdown(text: str) -> list[Section]:
    sections: list[Section] = []
    trail: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append(Section(body, " > ".join(trail)))
        buf.clear()

    for line in text.splitlines():
        m = _MD_HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            trail[:] = trail[: level - 1] + [m.group(2).strip()]
        else:
            buf.append(line)
    flush()
    return sections


def _pdf(path: Path) -> list[Section]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            log.warning("skipping password-protected PDF: %s", path.name)
            return []
    texts: dict[int, str] = {}
    empty: list[int] = []
    for number, page in enumerate(reader.pages, 1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception as exc:  # one bad page shouldn't lose the whole file
            log.warning("%s page %d unreadable: %s", path.name, number, exc)
            text = ""
        if len(text) >= 20:
            texts[number] = text
        else:
            empty.append(number)  # scanned / image-only page: try text recognition
    scanned: dict[int, str] = {}
    if empty:
        from echo.knowledge import ocr

        scanned = ocr.ocr_pdf_pages(path, empty)
    sections = [Section(texts[n], f"page {n}") if n in texts
                else Section(scanned[n], f"page {n} (scanned)")
                for n in sorted(set(texts) | set(scanned))]
    if not sections:
        log.warning("%s has no readable text (scanned with no recognisable text?)", path.name)
    return sections


def _docx(path: Path) -> list[Section]:
    import docx

    document = docx.Document(str(path))
    sections: list[Section] = []
    heading = ""
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append(Section(body, heading))
        buf.clear()

    for para in document.paragraphs:
        style = (para.style.name if para.style is not None else "") or ""
        if style.lower().startswith("heading") or style.lower() == "title":
            flush()
            heading = para.text.strip()
        elif para.text.strip():
            buf.append(para.text.strip())
    for table in document.tables:  # tables often hold the important numbers
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                buf.append(" | ".join(cells))
    flush()
    return sections
