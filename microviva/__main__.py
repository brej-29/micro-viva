"""The command line: run the web app, or check a document against its sources."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import textwrap
from pathlib import Path

from . import __version__, questions
from .config import Settings
from .model import Model, ModelError
from .reading import READERS as FILE_TYPES
from .reading import Unreadable, read
from .rules import ABSENT, BACKED, CONFLICT, PARTLY, UNCHECKED
from .service import study

LABELS = {
    BACKED: "Backed up",
    PARTLY: "Partly backed up",
    CONFLICT: "Your files say otherwise",
    ABSENT: "Not in your files",
    UNCHECKED: "Not checked",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="microviva", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    serve.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))

    check = sub.add_parser("check", help="check a document's claims and list the likely questions")
    check.add_argument("document", type=Path)
    check.add_argument(
        "--source", type=Path, action="append", default=[], metavar="PATH",
        help="a file or folder the document is based on (repeatable)",
    )  # fmt: skip
    check.add_argument("--reader", choices=list(questions.READERS), default="manager")
    check.add_argument(
        "--strict", action="store_true", help="exit with 1 if a source contradicts a claim"
    )

    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args.host, args.port)
    try:
        return _check(args.document, args.source, args.reader, args.strict)
    except (Unreadable, ModelError, OSError) as e:
        print(e, file=sys.stderr)
        return 2


def _serve(host: str, port: int) -> int:
    import uvicorn

    from .api import create_app

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings()
    if not settings.model_ready:
        log = logging.getLogger("microviva")
        log.warning("no AI model is set, so only the example works. See docs/setup.md.")
    # Links to documents work like passwords, so requests are not written to the log.
    uvicorn.run(create_app(settings), host=host, port=port, access_log=False)
    return 0


def _files(paths: list[Path]) -> list[Path]:
    out = []
    for p in paths:
        if p.is_dir():
            out += [f for f in sorted(p.rglob("*")) if f.suffix[1:].lower() in FILE_TYPES]
        else:
            out.append(p)
    return out


def _check(document: Path, sources: list[Path], reader: str, strict: bool) -> int:
    settings = Settings()
    result = study(
        Model(settings),
        read(document.name, document.read_bytes()),
        [p for f in _files(sources) for p in read(f.name, f.read_bytes())],
        questions.READERS[reader][1],
        "",
        settings,
        progress=lambda stage: print(f"  {stage}", file=sys.stderr),
    )
    print(textwrap.fill(result["about"], 96), "\n")
    for c in result["claims"]:
        print(f"{LABELS[c['verdict']].upper()}  ({c['where']})")
        print(textwrap.indent(textwrap.fill(c["text"], 92), "  "))
        for e in c["evidence"]:
            print(
                textwrap.indent(
                    textwrap.fill(f"{e['file']}, {e['where']}: “{e['quote']}”", 88), "    "
                )
            )
        for n in c.get("numbers", []):
            print(f"    {n}")
        print()
    print("QUESTIONS TO EXPECT")
    for n, q in enumerate(result["questions"], 1):
        print(textwrap.fill(f"{n}. {q['text']}", 96, subsequent_indent="   "))
    found = any(c["verdict"] == CONFLICT for c in result["claims"])
    return 1 if strict and found else 0


if __name__ == "__main__":
    sys.exit(main())
