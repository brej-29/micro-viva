"""Turning an uploaded file into plain text.

Kept deliberately small and separate from the LLM layer: this is a file-format problem, not a
language one, and the extractor role should never have to care which container the words arrived
in. Everything downstream sees a string.

Supported: PDF (pypdf, pure-python so there is no system dependency to install), plus plain text
and Markdown. DOCX is not handled — it would be another dependency for a format most engineering
CVs are not sent in, and the manual form covers the gap.
"""

from __future__ import annotations

import io

MAX_BYTES = 5 * 1024 * 1024
TEXT_SUFFIXES = (".txt", ".md", ".markdown", ".rst")


class UnsupportedDocument(ValueError):
    pass


def extract_text(filename: str, data: bytes) -> str:
    """Best-effort text out of an uploaded document.

    Raises UnsupportedDocument with a message meant to be shown to the user — this runs on an
    intake path where the fix is almost always "send a different file", so a helpful error beats
    a generic 400.
    """
    if len(data) > MAX_BYTES:
        raise UnsupportedDocument(
            f"That file is {len(data) // 1024 // 1024} MB; the limit is "
            f"{MAX_BYTES // 1024 // 1024} MB."
        )

    name = (filename or "").lower()

    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception as exc:  # noqa: BLE001 — malformed PDFs are a user problem, not a crash
            raise UnsupportedDocument(f"That PDF could not be read: {exc}") from exc

        if len(text.strip()) < 40:
            # Almost always a scanned CV: the pages are images, so there is no text layer.
            raise UnsupportedDocument(
                "No text could be extracted — that PDF looks like scanned images rather than "
                "text. OCR would be the production answer; for now, paste the text instead."
            )
        return text

    if name.endswith(TEXT_SUFFIXES) or not name:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return data.decode("latin-1", errors="replace")

    raise UnsupportedDocument(
        f"{filename} is not a supported format. Upload a PDF, .txt or .md, or paste the text."
    )
