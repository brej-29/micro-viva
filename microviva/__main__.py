"""The command line: `microviva serve`, `microviva quiz PATH`, `microviva inspect PATH`."""

from __future__ import annotations

import argparse
import os
import random
import secrets
import sys
import time
from collections import Counter
from pathlib import Path

from . import __version__, codemap, ingest, measure, questions
from .config import Settings
from .questions import Item
from .viva import Viva


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="microviva", description="Prove you understand the code you ship."
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    serve.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))

    quiz = sub.add_parser("quiz", help="sit a viva in the terminal; nothing leaves your machine")
    quiz.add_argument("path", type=Path, nargs="?", default=Path("."))
    quiz.add_argument(
        "-n", "--questions", type=int, default=10, choices=range(6, 21), metavar="6-20"
    )

    look = sub.add_parser("inspect", help="list what a project can be examined on")
    look.add_argument("path", type=Path, nargs="?", default=Path("."))
    look.add_argument("--answers", action="store_true", help="also print every question")

    args = parser.parse_args(argv)
    if args.command == "serve":
        return _serve(args.host, args.port)
    try:
        code = codemap.build(ingest.from_directory(args.path, Settings()))
        pool = questions.generate(code, secrets.randbits(63))
    except (ingest.ImportProblem, questions.NotEnoughCode) as e:
        print(e, file=sys.stderr)
        return 1
    if args.command == "inspect":
        return _inspect(code, pool, args.answers)
    try:
        return _quiz(pool, args.questions)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        return 130


def _serve(host: str, port: int) -> int:
    import uvicorn

    uvicorn.run(
        "microviva.api:create_app",
        factory=True,
        host=host,
        port=port,
        # Behind a proxy, set FORWARDED_ALLOW_IPS so rate limits see the real visitor.
        proxy_headers=True,
        # Viva links are secrets, so request paths stay out of the logs.
        access_log=False,
    )
    return 0


def _inspect(code: codemap.CodeMap, pool: list[Item], answers: bool) -> int:
    print(f"{len(code.source.files)} files, {len(code.units)} functions, {len(pool)} questions\n")
    for label, counts in (
        ("By area", Counter(i.area for i in pool)),
        ("By kind", Counter(i.kind for i in pool)),
    ):
        print(label)
        for name, n in counts.most_common():
            print(f"  {n:>4}  {name}")
    if answers:
        for i in pool:
            print(f"\n[{i.kind}] {i.path}:{i.start} {i.subject}\n  {i.prompt}\n  {i.explanation}")
    return 0


def _show(item: Item) -> None:
    if item.code is None:
        return
    print(f"\n  {item.path}")
    for n, row in enumerate(item.code, item.code_start):
        print(f"  {n:>5} | {'?' * 12 if n == item.blank else row}")


def _ask(item: Item) -> int | None:
    if item.choices:
        for n, c in enumerate(item.choices, 1):
            print(f"  {n}. {c}")
        prompt, valid = (
            "Your answer (number, or Enter if you don't know): ",
            {n + 1: n for n in range(len(item.choices))},
        )
    else:
        prompt, valid = (
            "Line number (or Enter if you don't know): ",
            {n: n for n in item.selectable},
        )
    while True:
        raw = input(prompt).strip()
        if not raw:
            return None
        if raw.isdigit() and int(raw) in valid:
            return valid[int(raw)]
        print("  That is not one of the options.")


def _quiz(pool: list[Item], limit: int) -> int:
    by_id = {i.id: i for i in pool}
    v = Viva(seed=random.SystemRandom().getrandbits(48), limit=limit)
    v.advance(pool, time.time())
    while turn := v.waiting:
        item = by_id[turn.item_id]
        number = len(v.turns)
        print(f"\nQuestion {number}\n{item.prompt}")
        _show(item)
        print()
        marked = v.answer(pool, number, _ask(item), time.time())
        print(f"\n  {'Right.' if marked.correct else 'Not right.'} {item.explanation}")
        v.advance(pool, time.time())
    est = v.estimate(pool)
    right = sum(1 for t in v.turns if t.correct)
    print(f"\n{measure.VERDICTS[measure.verdict(est)]}")
    print(f"{right} of {est.asked} right.")
    print(
        f"You could probably answer {est.score:.0%} of the questions this code supports "
        f"(likely between {est.low:.0%} and {est.high:.0%})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
