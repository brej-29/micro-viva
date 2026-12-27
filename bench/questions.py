"""Does it ask what real reviewers asked?

For each paper, four lists of ten questions are compared with the points its real reviewers made:

    tool      what micro-viva asks
    plain     the same model, given the same paper and simply asked for ten hard questions
    short     the same, with a request to keep each question short, as micro-viva does
    shuffled  micro-viva's questions about a different paper, to show what luck looks like

A language model does the matching. It gets one reviewer's point at a time and all the lists mixed
together, and is not told where any question came from.
Ask and judge are separate steps, so a stronger model can judge than the one that asks:

    python -m bench.questions ask      # uses MODEL_URL and MODEL
    python -m bench.questions judge
    python -m bench.questions report
"""

from __future__ import annotations

import argparse
import json
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from microviva import claims, questions
from microviva.config import Settings
from microviva.model import Model, material
from microviva.reading import Passage, read

DATA = Path(__file__).parent / "data"
COUNT = 10
TOO_MANY = 4
LISTS = ("tool", "plain", "short", "shuffled")


class Plain(BaseModel):
    questions: list[str]


class Points(BaseModel):
    points: list[str] = Field(description="one weakness or question each, in under 25 words")


class Match(BaseModel):
    issue: str = Field(description="what the authors would have to fix or explain, under 15 words")
    best: str = Field(description="how the closest question compares with that, under 25 words")
    questions: list[int] = Field(description="questions that raise this very issue, often none")


def paper_text(p: dict) -> list[Passage]:
    text = f"# {p['title']}\n\n# Abstract\n\n{p['abstract']}\n\n{p['text']}"
    return read("paper.md", text.encode())


def load(name: str) -> dict:
    path = DATA / name
    return json.loads(path.read_text()) if path.exists() else {}


def save(name: str, value: dict) -> None:
    (DATA / name).write_text(json.dumps(value, ensure_ascii=False, indent=1))


def ask(model: Model, window: int, name: str, start: int, limit: int, parallel: int) -> None:
    done = load(f"asked{name}.json")
    lock = threading.Lock()
    reader = questions.READERS["examiner"][1]

    def one(p: dict) -> None:
        document = paper_text(p)
        found = claims.find(model, document, reader, window)["claims"]
        checked = claims.check(model, found, [])
        tool = questions.write(model, document, checked, reader, "", window, COUNT)
        paper = material("document", claims.text_of(document, window))
        prompt = f"Write the {COUNT} hardest questions a reviewer would ask its authors."
        brief = "Each must be one question, short enough to say aloud."
        plain = model.ask(f"{paper}\n\nRead this paper. {prompt}", Plain)
        short = model.ask(f"{paper}\n\nRead this paper. {prompt} {brief}", Plain)
        with lock:
            done[p["id"]] = {
                "tool": [q["text"] for q in tool],
                "plain": plain.questions[:COUNT],
                "short": short.questions[:COUNT],
                "model": model.name,
            }
            save(f"asked{name}.json", done)
            print(p["id"], len(tool), len(plain.questions), flush=True)

    papers = json.loads((DATA / "papers.json").read_text())[start : start + limit]
    with ThreadPoolExecutor(parallel) as pool:
        list(pool.map(one, [p for p in papers if p["id"] not in done]))


def judge(model: Model, name: str) -> None:
    """One point at a time, against all the lists mixed together, so no list can be favoured."""
    asked, done = load(f"asked{name}.json"), load(f"judged{name}.json")
    papers = {p["id"]: p for p in json.loads((DATA / "papers.json").read_text())}
    ids = list(asked)
    for n, id in enumerate(ids):
        lists = {
            "tool": asked[id]["tool"],
            "plain": asked[id]["plain"],
            "short": asked[id]["short"],
            "shuffled": asked[ids[(n + 1) % len(ids)]]["tool"],
        }
        mixed = [(who, q) for who in LISTS for q in lists[who]]
        random.Random(id).shuffle(mixed)
        paper = done.setdefault(id, {"points": _points(model, papers[id]), "found": []})
        for point in paper["points"][len(paper["found"]) :]:
            got = _match(model, papers[id]["title"], [q for _, q in mixed], point)
            hits = [mixed[i - 1] for i in got.questions if 0 < i <= len(mixed)]
            paper["found"].append({"hits": hits, "issue": got.issue, "best": got.best})
            save(f"judged{name}.json", done)
        print(id, len(paper["points"]), {k: _raised(paper, k) for k in LISTS}, flush=True)


def _points(model: Model, paper: dict) -> list[str]:
    reviews = "\n\n".join(r["text"][:5000] for r in paper["reviews"])
    return model.ask(
        f"{material('reviews', reviews)}\n\nThese are peer reviews of one paper. List the "
        "separate weaknesses and questions the reviewers raise about its content: evidence, "
        "method, assumptions, missing information, interpretation. Leave out praise, "
        "language, formatting, references to add, and summaries. At most 12, most important "
        "first, each specific enough to act on and understandable on its own.",
        Points,
    ).points[:12]


def _match(model: Model, title: str, asked: list[str], point: str) -> Match:
    listed = "\n".join(f"{i}. {t}" for i, t in enumerate(asked, 1))
    return model.ask(
        f"Questions about research papers:\n{listed}\n\n"
        f'A reviewer of the paper "{title}" made this point:\n{point}\n\n'
        "Which of the questions raise this very issue? Someone who had prepared a full answer to "
        "the question would then already have an answer to the reviewer. A shared topic, method "
        "or word is not enough. For most points the right answer is none.",
        Match,
    )


def _raised(paper: dict, name: str) -> int:
    """How many points one list raises. A point said to match more than a few questions is too
    vague to say anything, so it counts for no list."""
    return sum(
        any(who == name for who, _ in f["hits"])
        for f in paper["found"]
        if len(f["hits"]) <= TOO_MANY
    )


def interval(rows: list[tuple[int, int]], draws: int = 5000) -> tuple[float, float, float]:
    """A share of points, with a 95% interval from resampling whole papers."""
    rng = random.Random(1)
    shares = []
    for _ in range(draws):
        pick = [rows[rng.randrange(len(rows))] for _ in rows]
        shares.append(sum(a for a, _ in pick) / max(1, sum(b for _, b in pick)))
    shares.sort()
    total = sum(a for a, _ in rows) / max(1, sum(b for _, b in rows))
    return total, shares[int(0.025 * draws)], shares[int(0.975 * draws)]


def report(name: str) -> None:
    done = [
        d for d in load(f"judged{name}.json").values() if len(d["found"]) == len(d["points"]) > 0
    ]
    print(f"{len(done)} papers, {sum(len(d['found']) for d in done)} reviewer points")
    raised = {who: [_raised(d, who) for d in done] for who in LISTS}
    for who in LISTS:
        rows = [(n, len(d["found"])) for n, d in zip(raised[who], done, strict=True)]
        mean, low, high = interval(rows)
        some = sum(n > 0 for n in raised[who])
        print(
            f"{who:9} {mean:.0%} of points raised (95% interval {low:.0%} to {high:.0%}); "
            f"at least one in {some} of {len(done)} papers"
        )
    for other in ("plain", "short"):
        ahead = [t - p for t, p in zip(raised["tool"], raised[other], strict=True)]
        rows = [(n, len(d["found"])) for n, d in zip(ahead, done, strict=True)]
        mean, low, high = interval(rows)
        print(f"tool minus {other} {mean:+.0%} ({low:+.0%} to {high:+.0%})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("step", choices=["ask", "judge", "report"])
    ap.add_argument("--set", default="", help="keeps results apart, for example -second")
    ap.add_argument("--start", type=int, default=0, help="which paper to start from")
    ap.add_argument("--limit", type=int, default=12)
    args = ap.parse_args()
    if args.step == "report":
        return report(args.set)
    settings = Settings()
    model = Model(settings)
    if args.step == "ask":
        ask(
            model,
            settings.model_window,
            args.set,
            args.start,
            args.limit,
            settings.model_parallel,
        )
    else:
        judge(model, args.set)


if __name__ == "__main__":
    main()
