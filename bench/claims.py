"""Does it notice when a claim no longer matches its source?

Real sentences from the abstracts of published papers are checked against the body of the same
paper. A third are left as they are. Half have one number changed or their direction turned round. The
rest are checked against another paper, whose text cannot support them. The papers and
sentences are real; the errors are planted, by rule and not by a model.

Each reply is scored twice: as the model gave it, and after micro-viva's own checks (quotes must
exist, numbers must match), so the difference is what those checks add.

    python -m bench.claims run
    python -m bench.claims report
"""

from __future__ import annotations

import argparse
import json
import random
import re
import threading
from concurrent.futures import ThreadPoolExecutor

from microviva import claims
from microviva.config import Settings
from microviva.model import Model
from microviva.numbers import numbers
from microviva.reading import Passage, read
from microviva.text import Search, sentences

from .questions import DATA, load, save

OPPOSITES = [
    ("increased", "decreased"), ("higher", "lower"), ("more likely", "less likely"),
    ("improved", "worsened"), ("greater", "smaller"), ("positive", "negative"),
    ("increase", "decrease"), ("significant", "non-significant"), ("majority", "minority"),
    ("longer", "shorter"), ("above", "below"), ("most", "few"),
]  # fmt: skip


def turn_round(text: str) -> str | None:
    for a, b in OPPOSITES:
        for x, y in ((a, b), (b, a)):
            changed, n = re.subn(rf"\b{x}\b", y, text, count=1)
            if n:
                return changed
    return None


def change_number(text: str, rng: random.Random) -> str | None:
    """Make one figure plausibly wrong: 15% to 40% off, same number of decimals."""
    usable = [n for n in numbers(text) if n.value >= 3 and n.kind != "year" and n.text[0] != "."]
    usable = [n for n in usable if re.search(r"\d", n.text) and text.count(n.text) == 1]
    if not usable:
        return None
    n = rng.choice(usable)
    digits = re.search(r"\d[\d,]*(?:\.\d+)?", n.text)
    assert digits
    places = len(digits[0].partition(".")[2])
    old = float(digits[0].replace(",", ""))
    factor = rng.choice([-1, 1]) * rng.uniform(0.15, 0.4)
    new = old * (1 + factor)
    if n.kind == "percent" and new >= 100:
        new = old * (1 - abs(factor))
    if round(new, places) == old:
        new = old + 1
    shown = f"{new:,.{places}f}" if "," in digits[0] else f"{new:.{places}f}"
    return text.replace(n.text, n.text.replace(digits[0], shown))


def cases(papers: list[dict], per_paper: int, seed: int = 3) -> list[dict]:
    rng = random.Random(seed)
    out = []
    kinds = ["true", "number", "direction", "true", "number", "other paper"]
    for i, p in enumerate(papers):
        good = [s for s in sentences(p["abstract"]) if 60 < len(s) < 350 and not s.startswith("#")]
        good = [s for s in good if numbers(s) or turn_round(s)]
        rng.shuffle(good)
        for s in good[:per_paper]:
            kind = kinds[len(out) % len(kinds)]
            text, source = s, i
            if kind in ("number", "direction"):
                changed = change_number(s, rng) if kind == "number" else turn_round(s)
                if changed is None:  # it has nothing of that sort to change, so do the other
                    kind = "direction" if kind == "number" else "number"
                    changed = change_number(s, rng) if kind == "number" else turn_round(s)
                if changed is None:
                    continue
                text = changed
            elif kind == "other paper":
                source = (i + 1) % len(papers)
            out.append({"kind": kind, "text": text, "original": s, "source": source})
    return out


def run(model: Model, name: str, limit: int, per_paper: int, parallel: int) -> None:
    papers = json.loads((DATA / f"papers{name}.json").read_text())[:limit]
    done = load(f"checked{name}.json")
    lock = threading.Lock()
    groups: dict[int, list[dict]] = {}
    for c in cases(papers, per_paper):
        if c["text"] not in done:
            groups.setdefault(c["source"], []).append(c)

    def one(source: int) -> None:
        body = read("paper.md", papers[source]["text"].encode())
        search = Search(body)
        for i in range(0, len(groups[source]), claims.BATCH):
            part = groups[source][i : i + claims.BATCH]
            shown, answers = claims.ask(model, [c["text"] for c in part], body, search)
            with lock:
                for n, c in enumerate(part, 1):
                    reply = answers[n].model_dump() if n in answers else None
                    done[c["text"]] = {
                        **c,
                        "model": model.name,
                        "reply": reply,  # kept, so changes to the checks can be scored again
                        "shown": [p.to_dict() for p in shown],
                    }
                save(f"checked{name}.json", done)
                print(len(done), flush=True)

    with ThreadPoolExecutor(parallel) as pool:
        list(pool.map(one, groups))


def report(name: str) -> None:
    rows = list(load(f"checked{name}.json").values())
    print(f"{len(rows)} claims checked by {rows[0]['model']}")
    print(f"{'':14}{'n':>4}{'model alone':>14}{'with checks':>14}   called into question")
    for kind in ("true", "number", "direction", "other paper"):
        got = [r for r in rows if r["kind"] == kind]
        if not got:
            continue
        alone = both = 0
        for r in got:
            reply = claims.Checked(**r["reply"]) if r["reply"] else None
            alone += reply is None or reply.verdict != "supported"
            shown = [Passage(**p) for p in r["shown"]]
            both += claims.settle(r["text"], reply, shown)["verdict"] != "backed"
        print(f"{kind:14}{len(got):>4}{alone / len(got):>14.0%}{both / len(got):>14.0%}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("step", choices=["run", "report"])
    ap.add_argument("--set", default="", help="-new for data/papers-new.json, and so on")
    ap.add_argument("--papers", type=int, default=32)
    ap.add_argument("--per-paper", type=int, default=5)
    args = ap.parse_args()
    if args.step == "report":
        return report(args.set)
    settings = Settings()
    run(Model(settings), args.set, args.papers, args.per_paper, settings.model_parallel)


if __name__ == "__main__":
    main()
