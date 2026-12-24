"""Is the exam any good? Measured on real open source projects, not on examples written for it.

    python eval/run.py build          make a question bank for every project in corpus.json
    python eval/run.py guess          can someone who never reads the code pass?
    python eval/run.py audit          are the answer keys right? (checked by a separate route)
    python eval/run.py simulate       are the intervals honest, and does choosing questions help?

Needs micro-viva itself and `pip install -r eval/requirements.txt`. Downloads are pinned by hash.
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from collections import defaultdict
from pathlib import Path

from microviva import bank, engine, source
from microviva.ability import SPREAD, knows
from microviva.bank import NOTHING_FAILS, Bank, Item, centrality, name_overlap
from microviva.exam import Exam

HERE = Path(__file__).parent
CACHE = HERE / ".cache"


def corpus() -> list[dict[str, str]]:
    return json.loads((HERE / "corpus.json").read_text())


def fetch(entry: dict[str, str]) -> Path:
    home = CACHE / "src" / f"{entry['name']}-{entry['version']}"
    if not home.exists():
        with urllib.request.urlopen(entry["url"], timeout=60) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise SystemExit(f"{entry['name']}: checksum mismatch")
        partial = home.with_suffix(".partial")
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(partial, filter="data")
        partial.rename(home)
    return next(p for p in home.iterdir() if p.is_dir())


def build_one(entry: dict[str, str], effort: float) -> str:
    root = fetch(entry)
    project = source.load(root)
    try:
        with engine.Engine(project, sys.executable, entry.get("tests", "").split(), 90) as eng:
            made = bank.build(project, eng, seconds=effort)
    except engine.EngineError as exc:
        return f"{entry['name']:<15} skipped: {str(exc).splitlines()[0]}"
    out = CACHE / "banks" / f"{entry['name']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(made.to_json()))
    s = made.stats
    return (f"{entry['name']:<15} {s['functions']:>4} functions  {len(made.items):>4} questions  "
            f"{s['calls_confirmed']:>4}/{s['calls_recorded']:<4} calls reproduced  "
            f"{len(made.gaps):>3} gaps  {s['build_seconds']:>5}s")


def banks() -> dict[str, Bank]:
    found = {p.stem: Bank.from_json(json.loads(p.read_text()))
             for p in sorted((CACHE / "banks").glob("*.json"))}
    if not found:
        raise SystemExit("run `python eval/run.py build` first")
    return found


# ---------------------------------------------------------------------- guessing without reading


def best(options: list[str], score: list[float]) -> list[int]:
    top = max(score)
    return [i for i, s in enumerate(score) if s >= top - 1e-9]


def strategies(item: Item) -> dict[str, list[int]]:
    """Each returns the options it cannot choose between. Scoring splits the credit."""
    texts = [o.text for o in item.options]
    n = range(len(texts))
    values = [i for i in n if texts[i] != NOTHING_FAILS]
    out = {
        "most like the others": best(texts, [centrality(texts, i) for i in n]),
        "least like the others": best(texts, [-centrality(texts, i) for i in n]),
        "longest": best(texts, [len(t) for t in texts]),
        "shortest": best(texts, [-len(t) for t in texts]),
        "first": [0], "last": [len(texts) - 1],
    }
    seen = f"{item.receiver} {item.call}"
    if item.kind == "predict":
        out["repeats the argument"] = [i for i in n if len(texts[i]) > 2 and texts[i] in seen] \
            or list(n)
        out["odd type out"] = [i for i in n if sum(bank.shape(t) == bank.shape(texts[i])
                                                   for t in texts) == 1] or list(n)
    if item.kind == "break":
        out["name matches"] = best(texts, [name_overlap(t, item.function) for t in texts])
        out["always 'no test fails'"] = [i for i in n if texts[i] == NOTHING_FAILS]
        out["never 'no test fails'"] = values
    if item.kind == "connect":
        path, _ = item.function.split("::")
        out["same file"] = [i for i in n if f"({path})" in texts[i]] or list(n)
        out["other file"] = [i for i in n if f"({path})" not in texts[i]] or list(n)
        out["name matches"] = best(texts, [name_overlap(texts[i], item.function) for i in n])
    return out


def guess() -> list[str]:
    tally: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    chance: dict[str, list[float]] = defaultdict(list)
    for b in banks().values():
        for item in b.items:
            chance[item.kind].append(item.guess)
            for name, picks in strategies(item).items():
                tally[item.kind][name].append((item.answer in picks) / len(picks))
    questions: dict[str, list[tuple[str, Item]]] = defaultdict(list)
    for project, b in banks().items():
        for item in b.items:
            questions[item.kind].append((project, item))
    lines = []
    for kind, rows in tally.items():
        n = len(chance[kind])
        base = sum(chance[kind]) / n
        lines.append(f"\n{kind}: {n} questions, chance {base:.0%}")
        p, seen = learned(questions[kind])
        lines.append(f"  {'trained on the answers':<24} {p:4.0%}"
                     f"  (+/- {1.96 * math.sqrt(p * (1 - p) / seen):.0%})")
        for name, hits in sorted(rows.items(), key=lambda r: -sum(r[1])):
            p = sum(hits) / n
            lines.append(f"  {name:<24} {p:4.0%}  (+/- {1.96 * math.sqrt(p * (1 - p) / n):.0%})")
    return lines


def cues(item: Item) -> list[list[float]]:
    """Everything about each option that can be seen without understanding the code."""
    texts = [o.text for o in item.options]
    n = range(len(texts))
    path = item.function.split("::")[0]
    asked = f"{item.receiver} {item.call}"

    def scaled(xs: list[float]) -> list[float]:
        mean = sum(xs) / len(xs)
        sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / len(xs)) or 1.0
        return [(x - mean) / sd for x in xs]

    columns = [
        scaled([centrality(texts, i) for i in n]),
        scaled([len(t) for t in texts]),
        scaled([sum(c.isdigit() for c in t) for t in texts]),
        scaled([sum(bank.shape(t) != bank.shape(texts[i]) for t in texts) for i in n]),
        scaled([bank.similarity(t, asked) for t in texts]),
        scaled([name_overlap(t, item.function) for t in texts]),
        [float(len(t) > 2 and t in asked) for t in texts],
        [float(f"({path})" in t) for t in texts],
        [float(t == NOTHING_FAILS) for t in texts],
        [float(i == 0) for i in n], [float(i == len(texts) - 1) for i in n],
    ]
    return [list(row) for row in zip(*columns)]


def chances(weights: list[float], rows: list[list[float]]) -> list[float]:
    scores = [math.exp(sum(w * x for w, x in zip(weights, row))) for row in rows]
    return [s / sum(scores) for s in scores]


def learned(questions: list[tuple[str, Item]], folds: int = 6) -> tuple[float, int]:
    """The strongest guesser we could think of: a model trained on the answers to other projects'
    questions, using every surface cue at once, then tested on projects it has never seen."""
    data = [(project, cues(i), i.answer) for project, i in questions]
    names = sorted({p for p, _, _ in data})
    right = total = 0.0
    for fold in range(folds):
        held = set(names[fold::folds])
        train = [(x, y) for p, x, y in data if p not in held]
        test = [(x, y) for p, x, y in data if p in held]
        if not train or not test:
            continue
        weights = [0.0] * len(train[0][0][0])
        for _ in range(100):   # gradient ascent on the conditional likelihood, lightly regularised
            slope = [-0.002 * w * len(train) for w in weights]
            for rows, answer in train:
                p = chances(weights, rows)
                for j in range(len(weights)):
                    slope[j] += rows[answer][j] - sum(q * r[j] for q, r in zip(p, rows))
            weights = [w + 0.8 * g / len(train) for w, g in zip(weights, slope)]
        for rows, answer in test:
            picks = best(["" for _ in rows], chances(weights, rows))
            right += (answer in picks) / len(picks)
            total += 1
    return right / total if total else 0.0, int(total)


# ---------------------------------------------------------------------- simulated people


def simulate(people: int) -> list[str]:
    """Sit simulated people down for real exams on the corpus banks.

    `as assumed` people behave exactly as the model says. `not as assumed` people do not: every
    difficulty is off by a random amount, they misclick, and they guess better than chance. The
    model never sees any of that, so this shows how far its intervals can be trusted when wrong.
    """
    usable = [b for b in banks().values() if len(b.items) >= 30]
    lines = [f"{people} people per row, 10 questions each",
             f"{'':<34}{'80% interval holds':>20}{'error, overall':>17}{'error, by area':>17}"]
    for label, off, slip, lucky in (("as assumed", 0.0, 0.0, 1.0),
                                    ("not as assumed", 0.8, 0.08, 1.4)):
        for way in ("chosen by micro-viva", "chosen at random"):
            rng = random.Random(5)
            held: list[bool] = []
            wide, near = [], []
            for n in range(people):
                b = usable[n % len(usable)]
                sitting = Exam(None, b, remember=False)   # type: ignore[arg-type]
                g = rng.gauss(0, 1)
                level = {a: g + rng.gauss(0, SPREAD) for a in sitting.difficulties}
                true = {i.id: knows(level[i.area], i.difficulty + rng.gauss(0, off))
                        for i in b.items}
                pool = rng.sample(b.items, len(b.items))
                while sitting.current:
                    if way == "chosen at random":
                        sitting.current = pool.pop()
                    item = sitting.current
                    correct = rng.random() < true[item.id] * (1 - slip)
                    if not correct:
                        correct = rng.random() < min(1.0, lucky * item.guess)
                    sitting.answer(item.id, item.answer if correct else None)
                share: dict[str, list[float]] = defaultdict(list)
                for i in b.items:
                    share[i.area].append(true[i.id])
                rows = sitting.areas()
                for row in rows:
                    fact = sum(share[row["area"]]) / len(share[row["area"]])
                    held.append(row["low"] <= fact <= row["high"])
                    near.append((abs(row["mean"] - fact), row["weight"]))
                wide.append(abs(sum(r["weight"] * (r["mean"] - sum(share[r["area"]])
                                                   / len(share[r["area"]])) for r in rows)))
            by_area = sum(e * w for e, w in near) / sum(w for _, w in near)
            lines.append(f"{label + ', ' + way:<34}{sum(held) / len(held):>20.0%}"
                         f"{sum(wide) / len(wide):>17.3f}{by_area:>17.3f}")
    return lines


# ---------------------------------------------------------------------- auditing the keys

EVALUATE = """
import importlib, json, sys
sys.dont_write_bytecode = True
rows, out = json.load(open(sys.argv[1])), []
for module, call, key in rows:
    try:
        scope = dict(vars(importlib.import_module(module)))
        try:
            got = repr(eval(call, scope))
        except Exception as e:
            got = "raises " + type(e).__name__
        same = got == key
        if not same and not key.startswith("raises"):
            same = eval(got, dict(scope)) == eval(key, dict(scope))
        out.append([same, got])
    except Exception as e:
        out.append([None, repr(e)])
json.dump(out, open(sys.argv[2], "w"))
"""


def audit_values(entry: dict[str, str], b: Bank) -> tuple[int, int, int, list[str]]:
    """Paste the call exactly as it was displayed into Python and compare. Shares no code with the
    engine, so it also proves that what is on screen is enough to work the answer out."""
    root = fetch(entry)
    items = [i for i in b.items if i.kind == "predict" and not i.receiver
             and i.prompt != "What is `self` afterwards?" and "self" not in i.call]
    if not items:
        return 0, 0, 0, []
    src = root / "src"
    rows = []
    for i in items:
        path = i.function.split("::")[0]
        if path.startswith("src/"):
            path = path[4:]
        rows.append([path[:-3].replace("/", ".").removesuffix(".__init__"), i.call,
                     i.options[i.answer].text])
    with tempfile.TemporaryDirectory() as tmp:
        a, z = Path(tmp, "in.json"), Path(tmp, "out.json")
        a.write_text(json.dumps(rows))
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(src), str(root)])}
        subprocess.run([sys.executable, "-c", EVALUATE, str(a), str(z)], cwd=tmp, env=env,
                       capture_output=True, timeout=60)
        results = json.loads(z.read_text()) if z.exists() else [[None, "crashed"]] * len(rows)
    wrong = [f"{entry['name']}: {r[1]} expected {r[2]}, got {got}"
             for r, (ok, got) in zip(rows, results) if ok is False]
    good = sum(ok is True for ok, _ in results)
    return good, len(wrong), sum(ok is None for ok, _ in results), wrong


def audit_tests(entry: dict[str, str], b: Bank, sample: int) -> tuple[int, int, list[str]]:
    """Edit the file on disk in a copy of the project and run plain pytest on the named tests."""
    items = [i for i in b.items if i.kind == "break"]
    random.Random(1).shuffle(items)
    good, wrong = 0, []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp, "copy")
        shutil.copytree(fetch(entry), root)
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root)]),
               "PYTHONDONTWRITEBYTECODE": "1"}
        for item in items[:sample]:
            path = root / item.function.split("::")[0]
            text = path.read_text(encoding="utf-8")
            lines = text.split("\n")
            at = item.edit["line"] - 1
            if lines[at].rstrip() != item.edit["before"]:
                wrong.append(f"{item.id}: line does not match")
                continue
            lines[at] = item.edit["after"]
            path.write_text("\n".join(lines), encoding="utf-8")
            try:
                for option in item.options:
                    if option.text == NOTHING_FAILS:
                        continue
                    test = option.text.replace(" :: ", "::")
                    run = subprocess.run(
                        [sys.executable, "-m", "pytest", "-q", "-o", "addopts=", "-p",
                         "no:cacheprovider", test], cwd=root, env=env, capture_output=True,
                        timeout=60)
                    if (run.returncode == 1) == option.correct:
                        good += 1
                    else:
                        wrong.append(f"{item.id}: {test} exited {run.returncode}")
            finally:
                path.write_text(text, encoding="utf-8")
    return good, len(wrong), wrong


def audit(sample: int) -> list[str]:
    known = {e["name"]: e for e in corpus()}
    everything = banks()
    with futures.ThreadPoolExecutor(3) as pool:
        values = [pool.submit(audit_values, known[n], b) for n, b in everything.items()]
        tests = [pool.submit(audit_tests, known[n], b, sample) for n, b in everything.items()]
        v, t = [f.result() for f in values], [f.result() for f in tests]
    lines = [f"values: {sum(r[0] for r in v)} keys matched, {sum(r[1] for r in v)} wrong, "
             f"{sum(r[2] for r in v)} not expressible as a plain call",
             f"tests:  {sum(r[0] for r in t)} pass/fail claims matched, "
             f"{sum(r[1] for r in t)} wrong"]
    return lines + [f"  {re.sub(chr(10), ' ', w)}" for r in v for w in r[3]] + \
        [f"  {w}" for r in t for w in r[2]]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["build", "guess", "audit", "simulate"])
    p.add_argument("--only", nargs="*", help="project names")
    p.add_argument("--effort", type=float, default=20)
    p.add_argument("--sample", type=int, default=3, help="`break` questions audited per project")
    p.add_argument("--people", type=int, default=300, help="simulated people per condition")
    args = p.parse_args()
    if args.step == "build":
        entries = [e for e in corpus() if not args.only or e["name"] in args.only]
        with futures.ProcessPoolExecutor(2) as pool:   # each build uses several processes itself
            for line in pool.map(build_one, entries, [args.effort] * len(entries)):
                print(line, flush=True)
    else:
        steps = {"guess": guess, "audit": lambda: audit(args.sample),
                 "simulate": lambda: simulate(args.people)}
        print("\n".join(steps[args.step]()))


if __name__ == "__main__":
    main()
