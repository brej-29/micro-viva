"""Does it ask what real reviewers asked?

For each paper, three lists of ten questions are compared with the points its real reviewers made:

    tool      what micro-viva asks
    plain     the same model, given the same paper and simply asked for ten hard questions
    shuffled  micro-viva's questions about a different paper, to show what luck looks like

Matching is judged by a language model that sees the lists without knowing where they came from.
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
LISTS = ("tool", "plain", "shuffled")


class Plain(BaseModel):
    questions: list[str]


class Points(BaseModel):
    points: list[str] = Field(description="one weakness or question each, in under 25 words")


class Match(BaseModel):
    point: int
    question: int = Field(description="the question that raises the same issue, or 0")


class Matches(BaseModel):
    matches: list[Match]


def paper_text(p: dict) -> list[Passage]:
    text = f"# {p['title']}\n\n# Abstract\n\n{p['abstract']}\n\n{p['text']}"
    return read("paper.md", text.encode())


def load(name: str) -> dict:
    path = DATA / name
    return json.loads(path.read_text()) if path.exists() else {}


def save(name: str, value: dict) -> None:
    (DATA / name).write_text(json.dumps(value, ensure_ascii=False, indent=1))


def ask(model: Model, window: int, limit: int, parallel: int) -> None:
    done = load("asked.json")
    lock = threading.Lock()
    reader = questions.READERS["examiner"][1]

    def one(p: dict) -> None:
        document = paper_text(p)
        found = claims.find(model, document, reader, window)["claims"]
        checked = claims.check(model, found, [])
        tool = questions.write(model, document, checked, reader, "", window, COUNT)
        plain = model.ask(
            f"{material('document', claims.text_of(document, window))}\n\n"
            f"Read this paper. Write the {COUNT} hardest questions a reviewer would ask its "
            "authors.",
            Plain,
        )
        with lock:
            done[p["id"]] = {
                "tool": [q["text"] for q in tool],
                "plain": plain.questions[:COUNT],
                "model": model.name,
            }
            save("asked.json", done)
            print(p["id"], len(tool), len(plain.questions), flush=True)

    papers = json.loads((DATA / "papers.json").read_text())[:limit]
    with ThreadPoolExecutor(parallel) as pool:
        list(pool.map(one, [p for p in papers if p["id"] not in done]))


def judge(model: Model) -> None:
    asked, done = load("asked.json"), load("judged.json")
    papers = {p["id"]: p for p in json.loads((DATA / "papers.json").read_text())}
    ids = list(asked)
    for n, id in enumerate(ids):
        if id in done:
            continue
        reviews = "\n\n".join(r["text"][:5000] for r in papers[id]["reviews"])
        points = model.ask(
            f"{material('reviews', reviews)}\n\nThese are peer reviews of one paper. List the "
            "separate weaknesses and questions the reviewers raise about its content: evidence, "
            "method, assumptions, missing information, interpretation. Leave out praise, "
            "language, formatting, references to add, and summaries. At most 12, most important "
            "first, each understandable on its own.",
            Points,
        ).points[:12]
        lists = {
            "tool": asked[id]["tool"],
            "plain": asked[id]["plain"],
            "shuffled": asked[ids[(n + 1) % len(ids)]]["tool"],
        }
        order = list(LISTS)
        random.Random(id).shuffle(order)
        matched = {name: _match(model, points, lists[name]) for name in order}
        done[id] = {"points": points, "matched": matched, "judge": model.name}
        save("judged.json", done)
        print(id, len(points), {k: len(v) for k, v in matched.items()}, flush=True)


def _match(model: Model, points: list[str], asked: list[str]) -> dict[str, int]:
    """Which of the reviewers' points one list of questions raises."""

    def numbered(items: list[str]) -> str:
        return "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))

    got = model.ask(
        f"Points made by reviewers of a paper:\n{numbered(points)}\n\n"
        f"Questions somebody else wrote:\n{numbered(asked)}\n\n"
        "For each point, give the number of the question that raises the same specific issue, so "
        "that preparing for the question would prepare the authors for the point. Sharing a "
        "topic is not enough. Give 0 if there is none, which is common.",
        Matches,
    )
    return {
        str(m.point): m.question
        for m in got.matches
        if 0 < m.point <= len(points) and 0 < m.question <= len(asked)
    }


def interval(rows: list[tuple[int, int]], draws: int = 5000) -> tuple[float, float, float]:
    """Share matched, with a 95% interval from resampling whole papers."""
    rng = random.Random(1)
    shares = []
    for _ in range(draws):
        pick = [rows[rng.randrange(len(rows))] for _ in rows]
        shares.append(sum(a for a, _ in pick) / max(1, sum(b for _, b in pick)))
    shares.sort()
    total = sum(a for a, _ in rows) / max(1, sum(b for _, b in rows))
    return total, shares[int(0.025 * draws)], shares[int(0.975 * draws)]


def report() -> None:
    done = {k: v for k, v in load("judged.json").items() if v["points"]}
    print(f"{len(done)} papers, {sum(len(d['points']) for d in done.values())} reviewer points")
    for name in LISTS:
        rows = [(len(d["matched"][name]), len(d["points"])) for d in done.values()]
        mean, low, high = interval(rows)
        hit = sum(bool(a) for a, _ in rows)
        print(
            f"{name:9} {mean:.0%} of points raised (95% interval {low:.0%} to {high:.0%}); "
            f"at least one in {hit} of {len(rows)} papers"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("step", choices=["ask", "judge", "report"])
    ap.add_argument("--limit", type=int, default=30)
    args = ap.parse_args()
    if args.step == "report":
        return report()
    settings = Settings()
    model = Model(settings)
    if args.step == "ask":
        ask(model, settings.model_window, args.limit, settings.model_parallel)
    else:
        judge(model)


if __name__ == "__main__":
    main()
