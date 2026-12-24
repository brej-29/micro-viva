"""micro-viva [PATH]            sit an exam on the code in PATH
micro-viva gaps [PATH]       list changes to your code that no test would notice
micro-viva status [PATH]     what you have shown you understand, and what has changed since
micro-viva demo              try it on a small bundled project
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from . import __version__, ability, bank, engine, exam, history, report, source

COMMANDS = {"sit", "gaps", "status", "demo"}
Progress = Callable[[str, str], None]


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="micro-viva", description="An oral exam on your own code, "
                                "with the answer key proven by running it.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", metavar="{sit,gaps,status,demo}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("path", nargs="?", default=".", help="project folder (default: here)")
    common.add_argument("--since", metavar="REF",
                        help="only functions changed since this commit or branch")
    common.add_argument("--python", metavar="EXE",
                        help="interpreter that runs the project's tests (default: its .venv)")
    common.add_argument("--tests", metavar="ARGS", default="",
                        help="extra pytest arguments, e.g. 'tests/unit -k \"not slow\"'")
    common.add_argument("--effort", type=float, default=45, metavar="SECONDS",
                        help="time to spend preparing after the tests have run (default: 45)")
    common.add_argument("--timeout", type=float, default=300, metavar="SECONDS",
                        help="limit for one run of the test suite (default: 300)")
    common.add_argument("--fresh", action="store_true", help="ignore the cached question bank")
    sitting = argparse.ArgumentParser(add_help=False)
    sitting.add_argument("-n", "--questions", type=int, default=10)
    sitting.add_argument("--terminal", action="store_true", help="ask here, not in the browser")
    sitting.add_argument("--port", type=int, default=0)
    sitting.add_argument("--no-browser", action="store_true", help="print the address only")
    sitting.add_argument("--forget", action="store_true",
                         help="neither use nor record earlier answers")
    sub.add_parser("sit", parents=[common, sitting], help="sit an exam (the default)")
    sub.add_parser("gaps", parents=[common], help="changes to your code no test would notice")
    sub.add_parser("status", parents=[common], help="what you have shown you understand")
    sub.add_parser("demo", parents=[common, sitting], help="try it on a small bundled project")
    return p


# ---------------------------------------------------------------------- preparing


def bank_for(project: source.Project, args: argparse.Namespace, focus: set[str] | None,
             progress: Progress) -> bank.Bank:
    """Build the question bank, or reuse the one built from exactly this code and these tests."""
    import shlex

    python = engine.find_python(project.root, args.python)
    digest = hashlib.sha256()
    for part in (__version__, python, args.tests, str(args.effort), repr(sorted(focus or ()))):
        digest.update(part.encode())
    for here, folders, files in os.walk(project.root):
        folders[:] = sorted(d for d in folders if not d.startswith(".")
                            and d not in ("venv", "node_modules", "__pycache__"))
        for name in sorted(f for f in files if f.endswith((".py", ".toml", ".cfg", ".ini"))):
            path = Path(here, name)
            digest.update(str(path).encode() + path.read_bytes())
    cache = history.folder(project.root) / "bank.json"
    if cache.exists() and not args.fresh:
        try:
            saved = json.loads(cache.read_text(encoding="utf-8"))
            if saved["digest"] == digest.hexdigest():
                return bank.Bank.from_json(saved["bank"])
        except (ValueError, KeyError, TypeError):
            pass   # written by another version
    with engine.Engine(project, python, shlex.split(args.tests), args.timeout) as eng:
        built = bank.build(project, eng, focus=focus, seconds=args.effort, progress=progress)
    cache.write_text(json.dumps({"digest": digest.hexdigest(), "bank": built.to_json()}),
                     encoding="utf-8")
    return built


def open_project(args: argparse.Namespace) -> tuple[source.Project, set[str] | None]:
    root = Path(args.path).resolve()
    if not root.is_dir():
        raise engine.EngineError(f"{args.path} is not a folder.")
    project = source.load(root)
    if not project.functions:
        raise engine.EngineError(f"No Python functions found in {root}.")
    if not args.since:
        return project, None
    try:
        focus = source.touched(project, source.changed_since(root, args.since))
    except ValueError as exc:
        raise engine.EngineError(str(exc)) from None
    if not focus:
        raise engine.EngineError(f"No functions have changed since {args.since}.")
    return project, focus


def prepare(args: argparse.Namespace, progress: Progress) -> exam.Exam:
    project, focus = open_project(args)
    built = bank_for(project, args, focus, progress)
    if not built.items:
        raise engine.EngineError(
            "Nothing here could be turned into a question with a provable answer. That happens "
            "when tests only call code through mocks, a network or a subprocess, or when "
            "functions work on objects that cannot be shown in full.")
    past = [] if args.forget else history.split(history.load(project.root), project)[0]
    made = exam.Exam(project, built, past, args.questions, remember=not args.forget)
    if made.current is None and past:
        raise engine.EngineError("You have already answered every question about this code as it "
                                 "stands. Use --forget to sit it again.")
    return made


# ---------------------------------------------------------------------- commands


def say(stage: str, detail: str) -> None:
    print(f"  {detail}...", file=sys.stderr, flush=True)


def sit(args: argparse.Namespace) -> int:
    name = Path(args.path).resolve().name
    scope = f"changes since {args.since}" if args.since else ""
    if args.terminal:
        return in_terminal(prepare(args, say), name, scope)

    import socket

    import uvicorn

    from .server import Sitting, create_app

    open_project(args)   # complain about a bad path here, not in the browser
    sitting = Sitting(name, scope, lambda progress: prepare(args, progress))
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", args.port))
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    print(f"micro-viva is examining {name} at {url}   (Ctrl+C to stop)", flush=True)
    sitting.start()
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    server = uvicorn.Server(uvicorn.Config(create_app(sitting), log_level="warning"))
    server.run(sockets=[sock])
    return 0


def in_terminal(sitting: exam.Exam, name: str, scope: str) -> int:
    while (item := sitting.current) is not None:
        code = sitting.code(item.function)
        print(f"\n{'-' * 78}\n{len(sitting.responses) + 1}/{sitting.length}  "
              f"{code['name']}  {code['path']}\n")
        if item.kind != "connect":
            for constant in sitting.project.context(item.function)["constants"]:
                print("\n".join(f"        {line}" for line in str(constant["source"]).split("\n")))
            marks = set(item.mark)
            for i, line in enumerate(code["source"].split("\n"), code["first_line"]):
                print(f"{'>' if i in marks else ' '}{i:5}  {line}")
        if item.edit:
            print(f"\n  - {item.edit['before'].strip()}\n  + {item.edit['after'].strip()}")
        if item.call:
            print("\n  " + (f"self = {item.receiver}\n  " if item.receiver else "") + item.call)
        print(f"\n{item.prompt}\n")
        for i, option in enumerate(item.options):
            print(f"  {i + 1}. {option.text}")
        choice = ask(len(item.options))
        if choice == "quit":
            sitting.finish()
            break
        result = sitting.answer(item.id, choice)
        right = result["options"][result["answer"]]
        if result["correct"]:
            print(f"\n  Right. {right['why']}")
        else:
            if choice is not None:
                print(f"\n  No. {result['options'][choice]['why']}")
            print(f"  The answer is {right['text']}. {right['why']}")
        if result["chain"]:
            print("  " + " -> ".join(result["chain"]))
    print("\n" + report.markdown(name, sitting.report(), scope))
    return 0


def ask(options: int) -> int | Literal["quit"] | None:
    while True:
        try:
            typed = input(f"\n1-{options}, Enter if you are not sure, q to stop: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return "quit"
        if typed == "q":
            return "quit"
        if not typed:
            return None
        if typed.isdigit() and 1 <= int(typed) <= options:
            return int(typed) - 1


def gaps(args: argparse.Namespace) -> int:
    project, focus = open_project(args)
    built = bank_for(project, args, focus, say)
    tried = built.stats["edits_tested"]
    if not built.gaps:
        print(f"Your tests caught all {tried} of the edits tried." if tried
              else "No edits could be checked against these tests.")
        return 0
    print(f"{len(built.gaps)} of {tried} edits changed a result that your tests compute, and no "
          "test failed:\n")
    for g in built.gaps:
        path, name = g.function.split("::")
        print(f"{path}:{g.line}  {name}\n    - {g.before.strip()}\n    + {g.after.strip()}")
        if g.receiver:
            print(f"    self = {g.receiver}")
        print(f"    {g.call}\n      now    {g.was}\n      after  {g.now}\n")
    return 0


def status(args: argparse.Namespace) -> int:
    project, focus = open_project(args)
    current, stale = history.split(history.load(project.root), project)
    if focus is not None:
        current = [r for r in current if r.function in focus]
    if not current and not stale:
        print("No answers recorded for this project yet. Run `micro-viva` to sit an exam.")
        return 0
    if current:
        def area(r: history.Record) -> str:
            return r.function.split("::")[0]

        posterior = ability.Posterior({area(r) for r in current}, [
            ability.Answer(area(r), r.difficulty, r.guess, r.correct) for r in current])
        width = max(len(a) for a in posterior.areas)
        print("Understanding, from answers about code that has not changed since:\n")
        for name in posterior.areas:
            e = posterior.estimate(name)
            print(f"  {name:<{width}}  {report.bar(e.low, e.mean, e.high)}  {e.mean:4.0%}   "
                  f"{e.answers} answer{'s' if e.answers != 1 else ''}")
    if stale:
        print("\nChanged since you were asked about them:")
        for key in sorted({r.function for r in stale}):
            print(f"  {key.replace('::', '  ')}" + ("" if key in project.functions else "  (gone)"))
    return 0


def demo(args: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory(prefix="microviva-demo-") as tmp:
        root = Path(tmp) / "parking"
        shutil.copytree(Path(__file__).parent / "demo", root)
        args.path, args.since, args.python = str(root), None, args.python or sys.executable
        return sit(args)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in COMMANDS and argv[0] not in ("-h", "--help", "--version")):
        argv.insert(0, "sit")
    args = parser().parse_args(argv)
    try:
        return {"sit": sit, "gaps": gaps, "status": status, "demo": demo}[args.command](args)
    except engine.EngineError as exc:
        print(f"micro-viva: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
