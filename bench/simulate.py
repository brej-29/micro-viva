"""Does the score mean what it says?

Simulated people with a known ability sit real exams, generated from a real code base. Then we
check that the reported range contains the truth about as often as it claims, that guessing does
not pass, and that wrong difficulty guesses do not wreck it.

    python bench/simulate.py [path-to-project] [--people 400]
"""

from __future__ import annotations

import argparse
import random
import statistics as st
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from microviva import codemap, ingest, measure, questions  # noqa: E402
from microviva.config import Settings  # noqa: E402


def sit(pool, rng, answers_right, limit):
    """One exam. `answers_right(item)` says whether this person gets it right."""
    asked, answers = [], []
    difficulties = [i.difficulty for i in pool]
    est = measure.estimate([], difficulties)
    while not measure.finished(est, limit):
        item = measure.choose(pool, asked, est.ability, rng)
        if item is None:
            break
        asked.append(item)
        answers.append(measure.Answered(item.difficulty, item.guess, answers_right(item)))
        est = measure.estimate(answers, difficulties)
    return est


def study(pool, people, limit, wrong_by, seed=1):
    """People with abilities drawn from the prior; true difficulties off by `wrong_by` logits."""
    rng = random.Random(seed)
    inside, errors, widths, asked = 0, [], [], []
    for _ in range(people):
        t = rng.gauss(0, measure.PRIOR_SD)
        true = {i.id: i.difficulty + rng.gauss(0, wrong_by) for i in pool}
        truth = measure.knows(t, list(true.values()))

        def person(i, t=t, true=true):
            return rng.random() < measure.p_right(t, true[i.id], i.guess)

        est = sit(pool, rng, person, limit)
        inside += est.low <= truth <= est.high
        errors.append(abs(est.score - truth))
        widths.append(est.width)
        asked.append(est.asked)
    return inside / people, st.mean(errors), st.mean(widths), st.mean(asked)


def verdicts(pool, people, limit, knows, seed=2):
    """`knows` is the chance of knowing any answer; otherwise the person guesses."""
    rng = random.Random(seed)
    out: Counter = Counter()
    for _ in range(people):
        est = sit(pool, rng, lambda i: rng.random() < knows + (1 - knows) * i.guess, limit)
        out[measure.verdict(est)] += 1
    return {k: out[k] / people for k in measure.VERDICTS}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project", nargs="?", default=str(ROOT / "microviva"))
    ap.add_argument("--people", type=int, default=400)
    args = ap.parse_args()

    pool = questions.generate(codemap.build(ingest.from_directory(Path(args.project), Settings())))
    print(f"{len(pool)} questions from {args.project}, {args.people} people per row\n")
    print(
        "| Questions | Difficulty guesses off by | Truth inside 90% range | Mean error | Mean range width | Asked |"
    )
    print("|---|---|---|---|---|---|")
    for limit in (6, 10, 15):
        for off in (0.0, 1.0):
            cover, err, width, n = study(pool, args.people, limit, off)
            print(
                f"| {limit} | {off:.1f} logits | {cover:.0%} | {err:.2f} | {width:.2f} | {n:.1f} |"
            )
    print("\n| Person | Questions | " + " | ".join(measure.VERDICTS.values()) + " |")
    print("|---|---|" + "---|" * len(measure.VERDICTS))
    for label, knows in (
        ("Guesses everything", 0.0), ("Knows half", 0.5), ("Knows 80%", 0.8), ("Knows 95%", 0.95)
    ):  # fmt: skip
        for limit in (10, 15):
            row = verdicts(pool, args.people, limit, knows)
            print(f"| {label} | {limit} | " + " | ".join(f"{v:.0%}" for v in row.values()) + " |")


if __name__ == "__main__":
    main()
