"""Files in, passages of plain text out, each one knowing where it came from.

Uploads are untrusted. Every format is size-checked before a parser sees it, nothing in a file is
ever run, and whatever a parser raises becomes a sentence the person can act on.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

from .text import sentences

MAX_CHARS = 700  # one passage
MAX_PAGES = 300
MAX_ROWS = 5_000
MAX_UNPACKED = 200 * 1024 * 1024


class Unreadable(ValueError):
    """The message is shown to the person who uploaded the file."""


@dataclass(frozen=True)
class Passage:
    file: str
    where: str  # "page 3", "slide 4", "Sales, rows 2 to 9"
    text: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


Piece = tuple[str, str]  # where, text


def read(name: str, data: bytes) -> list[Passage]:
    name = name.replace("\\", "/").rsplit("/", 1)[-1][:120] or "document"
    kind = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    reader = READERS.get(kind)
    if reader is None:
        raise Unreadable(f"{name}: this type of file is not supported. Use {SUPPORTED}.")
    if data[:4] == b"PK\x03\x04":
        _check_unpacked(name, data)
    try:
        pieces = list(reader(data))
    except Unreadable as e:
        raise Unreadable(f"{name}: {e}") from None
    except Exception as e:  # parsers raise anything at all on a damaged file
        raise Unreadable(f"{name}: this file could not be opened. It may be damaged.") from e
    passages = [Passage(name, where, text) for where, text in _pack(pieces)]
    if not passages:
        hint = " It looks like a scan, which has no text to read." if kind == "pdf" else ""
        raise Unreadable(f"{name}: there is no text in this file.{hint}")
    return passages


def _check_unpacked(name: str, data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            size = sum(i.file_size for i in z.infolist())
    except zipfile.BadZipFile:
        raise Unreadable(f"{name}: this file could not be opened. It may be damaged.") from None
    if size > MAX_UNPACKED:
        raise Unreadable(f"{name}: this file is too large once unpacked.")


def _pack(pieces: list[Piece]) -> Iterator[Piece]:
    """Join short neighbours from the same place and split long ones at sentence ends."""
    where, held = "", ""
    for at, raw in pieces:
        text = re.sub(r"[ \t\u00a0]+", " ", raw).strip()
        if not re.search(r"\w", text):
            continue
        for part in _split(text):
            if held and (at != where or len(held) + len(part) > MAX_CHARS):
                yield where, held
                held = ""
            where, held = at, f"{held}\n{part}" if held else part
    if held:
        yield where, held


def _split(text: str) -> Iterator[str]:
    if len(text) <= MAX_CHARS:
        yield text
        return
    held = ""
    for s in sentences(text):
        while len(s) > MAX_CHARS:  # no sentence ends at all: a table flattened into one line
            cut = s.rfind(" ", 0, MAX_CHARS)
            cut = cut if cut > 0 else MAX_CHARS
            if held:
                yield held
                held = ""
            yield s[:cut]
            s = s[cut:].strip()
        if held and len(held) + len(s) > MAX_CHARS:
            yield held
            held = ""
        held = f"{held} {s}" if held else s
    if held:
        yield held


# --------------------------------------------------------------------------------- formats


def _plain(data: bytes) -> Iterator[Piece]:
    heading, first = "", 1
    block: list[str] = []

    def flush() -> Iterator[Piece]:
        if block:
            yield (f"under “{heading}”" if heading else f"line {first}", " ".join(block))

    for n, line in enumerate(_decode(data).splitlines(), 1):
        title = re.match(r"#{1,6}\s+(.+)", line)
        listed = re.match(r"\s*([-*•|]|\d+[.)])\s", line)
        if title or listed or not line.strip():
            yield from flush()
            block = []
        if title:
            heading = title[1].strip(" #*")[:70]
            yield f"under “{heading}”", heading
        elif line.strip() and not re.fullmatch(r"[\s|:-]+", line):
            if not block:
                first = n
            block.append(line.strip())
    yield from flush()


def _decode(data: bytes) -> str:
    for encoding in (
        ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",)
    ):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    if b"\x00" in data[:2000]:
        raise Unreadable("this does not look like a text file.")
    return data.decode("cp1252", errors="replace")


def _pdf(data: bytes) -> Iterator[Piece]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise Unreadable("this PDF has a password. Save a copy without one.")
    if len(reader.pages) > MAX_PAGES:
        raise Unreadable(f"this PDF is over {MAX_PAGES} pages. Upload the part that matters.")
    for n, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        text = re.sub(r"(\w)-\n(?=[a-z])", r"\1", text)  # words broken across lines
        for block in re.split(r"\n\s*\n", text):
            yield f"page {n}", re.sub(r"\s*\n\s*", " ", block)


def _docx(data: bytes) -> Iterator[Piece]:
    from docx import Document
    from docx.table import Table

    where = "the start"
    for item in Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(item, Table):
            rows = [[c.text.strip() for c in row.cells] for row in item.rows]
            for _, _, text in _rows(rows):
                yield f"{where}, in a table", text
            continue
        style = (item.style.name or "") if item.style else ""
        if item.text.strip() and re.match(r"(Heading|Title)", style):
            where = f"under “{item.text.strip()[:70]}”"
        yield where, item.text


def _pptx(data: bytes) -> Iterator[Piece]:
    from pptx import Presentation

    def shapes(group: Any) -> Iterator[str]:
        for shape in group:
            if hasattr(shape, "shapes"):
                yield from shapes(shape.shapes)
            elif getattr(shape, "has_table", False):
                rows = [[c.text.strip() for c in r.cells] for r in shape.table.rows]
                yield from (text for _, _, text in _rows(rows))
            elif getattr(shape, "has_chart", False):
                yield from _chart(shape.chart)
            elif shape.has_text_frame:
                yield shape.text_frame.text

    for n, slide in enumerate(Presentation(io.BytesIO(data)).slides, 1):
        for text in shapes(slide.shapes):
            yield f"slide {n}", text
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            yield f"slide {n}, in the notes", slide.notes_slide.notes_text_frame.text


def _chart(chart: Any) -> Iterator[str]:
    for plot in chart.plots:
        names = [str(c) for c in plot.categories]
        for series in plot.series:
            pairs = zip(names, series.values, strict=False)
            points = "; ".join(f"{k}: {_cell(v)}" for k, v in pairs if v is not None)
            yield f"Chart, {series.name}: {points}"


def _xlsx(data: bytes) -> Iterator[Piece]:
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    for sheet in book.worksheets:
        rows = []
        for n, row in enumerate(sheet.iter_rows()):
            if n > MAX_ROWS:
                raise Unreadable(f"the sheet {sheet.title} is over {MAX_ROWS:,} rows.")
            rows.append([_cell(c.value, getattr(c, "number_format", "")) for c in row])
        for a, b, text in _rows(rows):
            yield f"{sheet.title}, rows {a} to {b}", text


def _csv(data: bytes) -> Iterator[Piece]:
    text = _decode(data)
    try:
        dialect: Any = csv.Sniffer().sniff(text[:4000], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for n, row in enumerate(csv.reader(io.StringIO(text), dialect)):
        if n > MAX_ROWS:
            raise Unreadable(f"this file is over {MAX_ROWS:,} rows. Upload a summary of it.")
        rows.append([c.strip() for c in row])
    for a, b, joined in _rows(rows):
        yield f"rows {a} to {b}", joined


def _cell(value: Any, style: str = "") -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%-d %B %Y")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "%" in style:
            return f"{value * 100:.10g}%"
        return f"{value:.10g}"
    return str(value).strip()


def _rows(rows: list[list[str]]) -> Iterator[tuple[int, int, str]]:
    """Table rows as "heading: value", so a number never loses its label.

    The heading is the first row where most cells are filled and none is a number.
    """
    numbered = [(n, r) for n, r in enumerate(rows, 1) if any(r)]
    head: list[str] = []
    for i, (_, row) in enumerate(numbered[:8]):
        filled = [c for c in row if c]
        if len(filled) >= max(2, 0.6 * len(row)) and not any(
            re.match(r"[-$€£₹]?\d", c) for c in filled
        ):
            head, numbered = row, numbered[i + 1 :] if i == 0 else numbered[:i] + numbered[i + 1 :]
            break
    held: list[str] = []
    start = last = 0
    for n, row in numbered:
        cells = [
            f"{head[i]}: {c}" if i < len(head) and head[i] and head[i] != c else c
            for i, c in enumerate(row)
            if c
        ]
        # Merged cells repeat; say each thing once.
        line = "; ".join(dict.fromkeys(cells))
        if held and sum(map(len, held)) + len(line) > MAX_CHARS - 20:
            yield start, last, "\n".join(held)
            held = []
        if not held:
            start = n
        held.append(line)
        last = n
    if held:
        yield start, last, "\n".join(held)


READERS: dict[str, Callable[[bytes], Iterator[Piece]]] = {
    "pdf": _pdf,
    "docx": _docx,
    "pptx": _pptx,
    "xlsx": _xlsx,
    "csv": _csv,
    "tsv": _csv,
    "txt": _plain,
    "md": _plain,
    "markdown": _plain,
}
SUPPORTED = "PDF, Word, PowerPoint, Excel, CSV, Markdown or plain text"
