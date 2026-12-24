"""Turn recorded behaviour into questions whose answers have been checked by running the code.

Four kinds, one for each thing "understanding this code" can mean:

    predict   what does this call produce?               the data
    trace     which way does this call go?               the control flow
    break     if this token changed, what would notice?  the safety net
    connect   what ends up running this?                 the structure

Every right answer was observed, then reproduced. Every wrong answer is wrong for a stated reason:
usually it is exactly what the code *would* do if one token were different.
"""

from __future__ import annotations

import concurrent.futures as futures
import difflib
import functools
import hashlib
import itertools
import math
import random
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from . import mutate
from .engine import WORKERS, Engine, Replay, base_test, job, merge_outcomes
from .mutate import Mutant
from .source import Function, Project

MAX_FUNCTIONS = 160
MAX_CALLS = 8            # recorded calls replayed per function
MAX_MUTANTS = 24         # edits tried per function
MAX_NEARBY = 14          # nudged versions of each call
MAX_EDITS_TESTED = 8     # edits per function that are run against the tests
MAX_COVERING_TESTS = 40  # beyond this, running a function's tests per mutant is too slow
NOTHING_FAILS = "No test fails"

Progress = Callable[[str, str], None]


@dataclass
class Option:
    text: str
    correct: bool
    why: str                                  # shown after answering
    edit: dict[str, Any] | None = None        # {line, before, after} when a mutant produced it


@dataclass
class Item:
    id: str
    kind: str
    function: str                # Function.key
    area: str
    prompt: str
    options: list[Option]
    difficulty: float            # logits; a structural prior, not a calibrated value
    call: str = ""
    receiver: str | None = None
    edit: dict[str, Any] | None = None
    mark: list[int] = field(default_factory=list)     # lines to point at in the question
    path: list[int] = field(default_factory=list)     # lines executed, revealed afterwards
    chain: list[str] = field(default_factory=list)
    show_source: bool = True

    @property
    def guess(self) -> float:
        return 1 / len(self.options)

    @property
    def answer(self) -> int:
        return next(i for i, o in enumerate(self.options) if o.correct)


@dataclass
class Gap:
    """An edit that changes a result your tests already compute, and that no test notices."""

    function: str
    line: int
    before: str
    after: str
    summary: str
    call: str
    receiver: str | None
    was: str
    now: str
    tests: int


@dataclass
class Bank:
    items: list[Item] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=dict)      # area -> how much rests on it
    rests: dict[str, float] = field(default_factory=dict)        # the same, per function
    areas: dict[str, str] = field(default_factory=dict)          # function -> area
    stats: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Bank:
        items = [Item(**{**i, "options": [Option(**o) for o in i["options"]]})
                 for i in data["items"]]
        return cls(**{**data, "items": items, "gaps": [Gap(**g) for g in data["gaps"]]})


# ---------------------------------------------------------------------- choosing the options


def shape(text: str) -> str:
    """Coarse type of a displayed value, so options do not give themselves away by looking odd."""
    if text.startswith("raises "):
        return "raises"
    if text in ("True", "False", "None"):
        return "constant"
    if re.fullmatch(r"-?\d+", text):
        return "int"
    if re.fullmatch(r"-?[\d.]+(e[-+]?\d+)?", text):
        return "float"
    head = re.match(r"[\w.]*[(\[{'\"]?", text)
    return head.group(0) if head else ""


@functools.lru_cache(maxsize=50_000)
def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def centrality(options: list[str], index: int) -> float:
    """How much one option resembles the others."""
    return sum(similarity(options[index], o) for i, o in enumerate(options) if i != index)


def resembles(key: str, text: str) -> bool:
    """Could these two plausibly be answers to the same question?"""
    if shape(key) != shape(text):
        return False
    return shape(key) in ("int", "float", "constant") or \
        similarity(key, text) >= 0.5


Feature = Callable[[list[str], int], float]


def longness(options: list[str], index: int) -> float:
    return len(options[index])


@dataclass
class Proposal:
    cost: float
    wrong: list[Option]
    won: dict[tuple[Feature, int], float]


class Ledger:
    """Keeps every guessing strategy's winnings at chance.

    Wrong answers made by mutating the truth all resemble the truth, so left alone the right answer
    is the option most like the others, and a test-wise guesser finds it without reading any code.
    The same goes for length, or for names that echo the question. So each such strategy ("pick the
    longest", "pick the shortest", ...) has an account of how far ahead of chance it is over the
    questions made so far, and wrong answers are chosen to bring every account back to zero.
    Questions with little choice of wrong answers are paid for by those with more.

    `eval/run.py guess` measures how well this works.
    """

    def __init__(self, features: dict[Feature, float]) -> None:
        self.features = features
        self.ahead = {(f, sign): 0.0 for f in features for sign in (1, -1)}

    def _winnings(self, texts: list[str]) -> dict[tuple[Feature, int], float]:
        """What each strategy gains on a question whose right answer is `texts[0]`."""
        out = {}
        for feature in self.features:
            scores = [feature(texts, i) for i in range(len(texts))]
            for sign, best in ((1, max(scores)), (-1, min(scores))):
                tied = sum(abs(s - best) < 1e-9 for s in scores)
                won = 1 / tied if abs(scores[0] - best) < 1e-9 else 0.0
                out[feature, sign] = won - 1 / len(texts)
        return out

    def propose(self, key: str, pool: list[Option], rng: random.Random, count: int = 3
                ) -> Proposal:
        """The best wrong answers for this key. `pool` runs from the most plausible to the least."""
        best: Proposal | None = None
        for combo in itertools.combinations(range(len(pool)), count):
            won = self._winnings([key, *(pool[i].text for i in combo)])
            cost = 0.02 * sum(combo) + 1e-6 * rng.random() + sum(
                self.features[f] * (self.ahead[f, sign] + gain) ** 2
                for (f, sign), gain in won.items())
            if best is None or cost < best.cost:
                best = Proposal(cost, [pool[i] for i in combo], won)
        if best is None:
            raise ValueError("fewer wrong answers than places for them")
        return best

    def settle(self, accepted: Proposal) -> list[Option]:
        for account, gain in accepted.won.items():
            self.ahead[account] += gain
        return accepted.wrong


def oddness(options: list[str], index: int) -> float:
    return sum(shape(o) != shape(options[index]) for o in options)


def like_for_like(key: str, pool: list[Option]) -> list[Option]:
    """Wrong values for a right value, of the same type where there are enough of them."""
    same = [o for o in pool if shape(o.text) == shape(key)]
    other = [o for o in pool if shape(o.text) != shape(key)]
    return (same + other[:max(1, 3 - len(same))])[:10]


def shuffled(options: list[Option], rng: random.Random) -> list[Option]:
    options = list(options)
    rng.shuffle(options)
    return options


def seeded(*parts: object) -> random.Random:
    return random.Random(hashlib.sha256("|".join(map(str, parts)).encode()).digest())


def edit_of(m: Mutant) -> dict[str, Any]:
    return {"line": m.line, "before": m.before, "after": m.after, "summary": m.summary}


def outcome_text(outcome: dict[str, str]) -> str:
    return f"raises {outcome['value']}" if outcome["kind"] == "raise" else outcome["value"]


def clip(x: float, low: float = -2.0, high: float = 2.5) -> float:
    return round(max(low, min(high, x)), 2)


# ---------------------------------------------------------------------- the four kinds


@dataclass
class Evidence:
    """Everything observed about one function."""

    fn: Function
    module: str
    calls: list[Replay]
    #: mutant id -> {call index: what the edited code did instead}
    changed: dict[str, dict[int, Replay]]
    mutants: dict[str, Mutant]
    nearby: dict[int, list[Replay]] = field(default_factory=dict)


def predict_ledger() -> tuple[Ledger, dict[str, str]]:
    about = {"call": ""}

    def fits(options: list[str], index: int) -> float:
        """How much an option looks like the arguments."""
        return similarity(options[index].lower(), about["call"])

    return Ledger({centrality: 1.0, longness: 1.0, fits: 1.0, oddness: 0.7}), about


def predict_items(ev: Evidence, area: str, ledger: Ledger, about: dict[str, str],
                  limit: int = 2) -> list[Item]:
    if ev.fn.name == "__init__" and not ev.fn.branches:
        return []   # copying arguments onto self is not worth a question
    ranked = []
    for i, call in enumerate(ev.calls):
        key = outcome_text(call.outcome)
        if len(key) > 110 or (call.outcome["kind"] == "return" and key == "None"):
            continue
        pool: dict[str, Option] = {}
        for mid, results in ev.changed.items():
            wrong = results.get(i)
            if wrong is None:
                continue
            # A changed return must be offered against returns, a changed object against objects.
            if {wrong.outcome["kind"], call.outcome["kind"]} == {"state", "return"}:
                continue
            text, m = outcome_text(wrong.outcome), ev.mutants[mid]
            if text != key and len(text) <= 110:
                pool.setdefault(text, Option(text, False,
                                             f"Right if line {m.line} were different: {m.summary}.",
                                             edit_of(m)))
        from_mutants = len(pool)

        def offer(other: Replay, why: str, i: int = i, key: str = key,
                  pool: dict[str, Option] = pool, call: Replay = call) -> None:
            text = outcome_text(other.outcome)
            if text != key and other.outcome["kind"] == call.outcome["kind"] and len(text) <= 110:
                on = f" on `{other.receiver}`" if other.receiver else ""
                pool.setdefault(text, Option(text, False, why.format(f"`{other.call}`{on}")))

        for other in ev.nearby.get(i, []):
            offer(other, "That is {}: close, but not this call.")
        close = len(pool)
        for j, other in enumerate(ev.calls):
            # Results of unrelated calls are easy to rule out, so they only fill gaps.
            if j != i and close < 3 and resembles(key, outcome_text(other.outcome)):
                offer(other, "That is {}.")
        if from_mutants >= 1 and close >= 2 and len(pool) >= 3:
            # A call that hands its argument straight back can be answered without reading.
            echo = 3 if len(key) > 2 and key in f"{call.receiver} {call.call}" else 0
            ranked.append((min(from_mutants, 4) + min(call.steps, 12) / 12 - echo, i, key, pool))
    ranked.sort(key=lambda r: (-r[0], r[1]))

    items: list[Item] = []
    rng = seeded("predict", ev.fn.key)
    while ranked and len(items) < limit:
        # Of the best few calls, take the one that can be disguised best.
        offers = []
        for place, (_, i, key, pool) in enumerate(ranked[:4]):
            about["call"] = f"{ev.calls[i].receiver or ''} {ev.calls[i].call}".lower()
            made = ledger.propose(key, like_for_like(key, list(pool.values())), rng)
            offers.append((made.cost + 0.1 * place, place, made))
        _, place, made = min(offers, key=lambda o: o[:2])
        _, i, key, _ = ranked.pop(place)
        ranked = [r for r in ranked if r[2] != key]
        call, chosen = ev.calls[i], ledger.settle(made)
        kind = call.outcome["kind"]
        may_raise = kind == "raise" or any(o.text.startswith("raises ") for o in chosen)
        prompt = "What is `self` afterwards?" if kind == "state" else \
            f"What does this call return{' or raise' if may_raise else ''}?"
        items.append(Item(
            id=f"predict:{ev.fn.key}:{call.call}|{call.receiver or ''}", kind="predict",
            function=ev.fn.key, area=area, prompt=prompt,
            options=shuffled([Option(key, True, "Confirmed by running it."), *chosen], rng),
            difficulty=clip(-0.9 + 0.22 * min(ev.fn.branches, 7)
                            + 0.22 * math.log2(1 + call.steps)),
            call=call.call, receiver=call.receiver, path=sorted(call.hits)))
    return items


def exit_items(ev: Evidence, area: str) -> list[Item]:
    """Which `return` or `raise` does this call leave through?"""
    fn = ev.fn
    lines = fn.source.split("\n")
    if len(fn.exits) < 3:
        return []

    def exit_for(call: Replay) -> tuple[int, int] | None:
        hit = [span for span in fn.exits if span[0] <= call.last <= span[1]]
        if not hit:
            return None
        raised = lines[hit[-1][0] - fn.first_line].strip().startswith("raise")
        # `return g(x)` where g raised: "which line ends the call" would be a trick question.
        return hit[-1] if raised == (call.outcome["kind"] == "raise") else None

    taken: dict[tuple[int, int], list[Replay]] = {}
    for call in ev.calls:
        span = exit_for(call)
        if span:
            taken.setdefault(span, []).append(call)
    if not taken:
        return []
    rng = seeded("exit", fn.key)
    span = rng.choice(sorted(taken))
    call = max(taken[span], key=lambda c: c.steps)

    def option(s: tuple[int, int]) -> Option:
        text = f"line {s[0]}: {lines[s[0] - fn.first_line].strip()}"
        if s == span:
            return Option(text, True, "The last line this call executed.")
        users = taken.get(s)
        return Option(text, False, f"`{users[0].call}` leaves there." if users
                      else "None of the recorded calls leave there.")

    # Offer the exits nearest the real one, but choose at random how many come before it.
    before = [s for s in fn.exits if s < span][::-1]
    after = [s for s in fn.exits if s > span]
    early = max(min(rng.randrange(4), len(before)), 3 - len(after))
    chosen = sorted([span, *before[:early], *after[:3 - early]])
    return [Item(id=f"trace:{fn.key}:exit", kind="trace", function=fn.key, area=area,
                 prompt="Which line does this call finish on?", options=[option(s) for s in chosen],
                 difficulty=clip(-1.0 + 0.2 * min(fn.branches, 8) + 0.1 * len(fn.exits)),
                 call=call.call, receiver=call.receiver, mark=[s[0] for s in chosen],
                 path=sorted(call.hits))]


def count_items(ev: Evidence, area: str) -> list[Item]:
    """How many times does a loop body run?"""
    best: tuple[int, int, int] | None = None
    for i, call in enumerate(ev.calls):
        for line in ev.fn.loop_lines:
            n = call.hits.get(line, 0)
            if 2 <= n <= 12 and (best is None or n > best[0]):
                best = (n, i, line)
    if best is None:
        return []
    n, i, line = best
    call = ev.calls[i]
    pool: dict[int, Option] = {}
    for mid, results in ev.changed.items():
        if i in results and (wrong := results[i].hits.get(line, 0)) != n and wrong <= 2 * n + 2:
            m = ev.mutants[mid]
            pool.setdefault(wrong, Option(str(wrong), False,
                                          f"Right if line {m.line} were different: {m.summary}.",
                                          edit_of(m)))
    for wrong in (n - 1, n + 1, n + 2, n - 2, n + 3):
        if wrong > 0:
            pool.setdefault(wrong, Option(str(wrong), False, f"Off by {abs(wrong - n)}."))
    rng = seeded("count", ev.fn.key, call.call)
    # Choose how many options sit below the key, so the middle value is no better a guess.
    below = sorted((v for v in pool if v < n), reverse=True)
    above = sorted(v for v in pool if v > n)
    low = min(rng.randrange(4), len(below))
    low = max(low, 3 - len(above))
    chosen = [*below[:low], *above[:3 - low]]
    if len(chosen) < 3:
        return []
    options = [Option(str(n), True, "Counted while it ran."), *(pool[v] for v in chosen)]
    options.sort(key=lambda o: int(o.text))
    return [Item(id=f"trace:{ev.fn.key}:count", kind="trace", function=ev.fn.key, area=area,
                 prompt=f"How many times does line {line} run?", options=options,
                 difficulty=clip(-0.4 + 0.12 * n + 0.15 * min(ev.fn.branches, 6)),
                 call=call.call, receiver=call.receiver, mark=[line], path=sorted(call.hits))]


def connect_items(project: Project, seen: dict[str, Any], areas: dict[str, str],
                  focus: set[str]) -> list[Item]:
    """Which of these ends up running X?"""
    about = {"target": ""}    # what `same_file` and `echo` compare an option with

    def same_file(texts: list[str], i: int) -> float:
        return f"({about['target'].split('::')[0]})" in texts[i]

    def echo(texts: list[str], i: int) -> float:
        return name_overlap(texts[i], about["target"])

    ledger = Ledger({same_file: 1.0, echo: 1.0, longness: 1.0, centrality: 1.0})
    items = []
    executed = sorted(k for k in seen["tests"] if not k.endswith("__init__"))
    reach = {k: project.static_reach(k) for k in executed}
    for target in sorted(focus & set(executed)):
        ancestors = {k: chain for k, chain in seen["callers"].get(target, {}).items()
                     if k != target and k in reach}
        fn = project.functions[target]
        rng = seeded("connect", target)
        # Two hops or more needs a mental model of the code. One hop only needs a text search.
        far = [k for k, chain in ancestors.items() if len(chain) > 2]
        clean = [k for k in executed if k not in ancestors and k != target
                 and target not in reach[k]]
        if not ancestors or len(clean) < 3:
            continue

        def label(k: str) -> str:
            path, name = k.split("::")
            return f"{name}  ({path})"

        about["target"] = target
        near = [k for k in clean if k.startswith(f"{fn.path}::")]
        rest = [k for k in clean if k not in near]
        strangers = rng.sample(near, min(4, len(near))) + rng.sample(rest, min(5, len(rest)))
        why = f"Never reaches `{fn.qualname}`: not while testing, nor by following names."
        pool = [Option(label(k), False, why) for k in strangers]
        right = rng.sample(sorted(far or ancestors), min(5, len(far or ancestors)))
        made, key = min(((ledger.propose(label(k), pool, rng), k) for k in right),
                        key=lambda m: m[0].cost)
        wrong = ledger.settle(made)

        chain = ancestors[key]
        items.append(Item(
            id=f"connect:{target}", kind="connect", function=target, area=areas[target],
            prompt=f"Which of these ends up running `{fn.qualname}`?",
            options=shuffled([
                Option(label(key), True, "Seen on the call stack while your tests ran."), *wrong],
                rng),
            difficulty=clip(-0.1 + 0.45 * (len(chain) - 2)),
            chain=[k.split("::")[1] for k in chain]))
    return items


def name_overlap(test: str, function: str) -> float:
    """How strongly a test's name gives away the function it covers."""
    words = {w for w in re.split(r"[_\W]+", function.split("::")[1].lower()) if len(w) > 2}
    seen = set(re.split(r"[_\W]+", test.lower()))
    return len(words & seen) / len(words) if words else 0.0


def break_item(ev: Evidence, area: str, mutant: Mutant, outcomes: dict[str, str],
               bystanders: list[str], ledger: Ledger) -> Item | None:
    """If this line changed, which test would tell you?"""
    rng = seeded("break", mutant.id)
    key = ev.fn.key

    def option(test: str, correct: bool, why: str) -> Option:
        return Option(test.replace("::", " :: "), correct, why)

    failed = sorted(t for t, o in outcomes.items() if o == "failed")
    # Tests that run the function and still pass are the best wrong answers. Failing that, tests
    # from the same files, so the choice is not between one relevant test and two strangers.
    quiet = sorted(t for t, o in outcomes.items() if o == "passed")
    files = {t.split("::")[0] for t in outcomes}
    others = [t for t in bystanders if t not in outcomes]
    rng.shuffle(others)
    others.sort(key=lambda t: (t.split("::")[0] not in files, -name_overlap(t, key)))
    want = 2 if failed else 3
    pool = [option(t, False, "Runs this function, and still passes.") for t in quiet]
    rng.shuffle(pool)
    pool = pool[:6]
    pool += [option(t, False, "Never runs this function.") for t in others[:max(0, 6 - len(pool))]]
    if len(pool) < want:
        return None
    if failed:
        right = rng.sample(failed, min(5, len(failed)))
        made, test = min(((ledger.propose(t.replace("::", " :: "), pool, rng, want), t)
                          for t in right), key=lambda m: m[0].cost)
        if mine_only(test, made.wrong, key):
            return None   # only one option mentions the function: a name match, not a question
        wrong = ledger.settle(made)
        options = [option(test, True, "Confirmed by making the change and running it."), *wrong]
    else:
        options = pool[:want]
    options = shuffled(options, rng)
    why = "Confirmed by making the change and running every test that could notice."
    if failed:
        why = "One test fails." if len(failed) == 1 else f"{len(failed)} tests fail."
    options.append(Option(NOTHING_FAILS, not failed, why))
    return Item(id=f"break:{mutant.id}", kind="break", function=key, area=area,
                prompt="Someone makes this change. Which test fails?", options=options,
                difficulty=clip(0.3 + 0.1 * min(ev.fn.branches, 6) + (0.0 if failed else 0.5)),
                edit=edit_of(mutant), mark=[mutant.line])


def mine_only(test: str, wrong: list[Option], key: str) -> bool:
    mine = name_overlap(test, key)
    return mine > 0 and all(name_overlap(o.text, key) < mine for o in wrong)


# ---------------------------------------------------------------------- putting it together


def name_areas(project: Project, keys: set[str]) -> dict[str, str]:
    """Group functions the way a reader would: by file, or by class when there is one file."""
    files = {k.split("::")[0] for k in keys}
    if len(files) > 1:
        return {k: k.split("::")[0] for k in project.functions}
    return {k: f.qualname.split(".")[0] if "." in f.qualname else k.split("::")[0]
            for k, f in project.functions.items()}


def importance(project: Project, seen: dict[str, Any], key: str) -> float:
    """How much rests on a function: what depends on it, and how much it decides."""
    return (1 + len(seen["callers"].get(key, {}))) * (1 + project.functions[key].branches)


def spread(mutants: list[Mutant], limit: int, rng: random.Random) -> list[Mutant]:
    """A sample that covers every line before it returns to any."""
    by_line: dict[int, list[Mutant]] = {}
    for m in mutants:
        by_line.setdefault(m.line, []).append(m)
    for group in by_line.values():
        rng.shuffle(group)
    rounds = itertools.zip_longest(*by_line.values())
    return [m for r in rounds for m in r if m is not None][:limit]


def build(project: Project, engine: Engine, *, focus: set[str] | None = None,
          seconds: float = 60, progress: Progress = lambda stage, detail: None) -> Bank:
    started = time.monotonic()
    progress("record", "Running your tests and watching what the code does")
    seen = engine.record()
    executed = set(seen["tests"])
    wanted = (set(project.functions) if focus is None else focus) & executed
    ranked = sorted(wanted, key=lambda k: (-importance(project, seen, k), k))[:MAX_FUNCTIONS]
    areas = name_areas(project, set(ranked))
    recorded = time.monotonic()
    deadline = recorded + seconds

    # 1. Prove the originals: replay each recorded call and keep the ones that reproduce exactly.
    jobs, recorded_as = [], {}
    for key in ranked:
        for i, call in enumerate(seen["calls"].get(key, [])[:MAX_CALLS]):
            jid = f"{key}#{i}"
            recorded_as[jid] = (key, call)
            jobs.append(job(project.functions[key], seen["modules"][key], call["args"], jid,
                            describe=True))
            jobs += [job(project.functions[key], seen["modules"][key], call["args"],
                         f"{jid}+{n}", nearby=n, describe=True) for n in range(MAX_NEARBY)]
    # And once more after all the rest, to expose results that depend on what ran before.
    jobs += [job(project.functions[key], seen["modules"][key], call["args"], f"{jid}~again",
                 describe=True) for jid, (key, call) in recorded_as.items()]
    progress("replay", f"Replaying {len(recorded_as)} real calls to confirm what they do")
    originals = engine.replay(jobs, {}, seconds=max(5.0, seconds * 0.2))

    def reproduces(jid: str, r: Replay) -> bool:
        was = recorded_as[jid][1]["outcome"]
        now = {"raise": f"raise {r.outcome['value']}", "state": "None"}.get(
            r.outcome["kind"], r.outcome["value"])
        return was == now

    calls: dict[str, list[tuple[str, Replay]]] = {}
    near: dict[str, list[Replay]] = {}
    for jid, r in originals.items():
        if jid.endswith("~again"):
            continue
        if jid not in recorded_as:
            near.setdefault(jid.rsplit("+", 1)[0], []).append(r)
        elif reproduces(jid, r) and originals.get(f"{jid}~again") == r:
            calls.setdefault(recorded_as[jid][0], []).append((jid, r))

    # 2. Misread each function one token at a time, and see what it would have done.
    by_file: dict[str, list[Function]] = {}
    for key in ranked:
        if key in calls:
            by_file.setdefault(project.functions[key].path, []).append(project.functions[key])
    mutants: dict[str, dict[str, Mutant]] = {}
    for path, fns in by_file.items():
        for key, found in mutate.for_functions(fns, project.texts[path]).items():
            picked = spread(found, MAX_MUTANTS, seeded("mutants", key))
            mutants[key] = {m.id: m for m in picked}
    jobs, meaning = [], {}
    for key in (k for k in ranked if k in mutants):
        for mid in mutants[key]:
            for i, (jid, _) in enumerate(calls[key]):
                new = f"{jid}~{mid}"
                meaning[new] = (key, mid, i)
                jobs.append(job(project.functions[key], seen["modules"][key],
                                recorded_as[jid][1]["args"], new, mutant=mid))
        # A canary: if edited code left state behind that changes the original, trust none of it.
        for jid, _ in calls[key]:
            jobs.append(job(project.functions[key], seen["modules"][key],
                            recorded_as[jid][1]["args"], f"{jid}~canary"))
    progress("mutate", f"Trying {sum(map(len, mutants.values()))} one-token edits")
    results = engine.replay(jobs, {mid: m.text for ms in mutants.values() for mid, m in ms.items()},
                            seconds=max(8.0, seconds * 0.35))

    evidence: dict[str, Evidence] = {}
    tainted = 0
    for key, proven in calls.items():
        canaries = [results.get(f"{jid}~canary") for jid, _ in proven]
        clean = all(c is not None and c.outcome == r.outcome
                    for c, (_, r) in zip(canaries, proven))
        tainted += not clean
        evidence[key] = Evidence(project.functions[key], seen["modules"][key],
                                 [r for _, r in proven], {}, mutants.get(key, {}) if clean else {},
                                 {i: near.get(jid, []) for i, (jid, _) in enumerate(proven)})
    for new, r in results.items():
        if new in meaning:
            key, mid, i = meaning[new]
            ev = evidence[key]
            before = ev.calls[i]
            if mid in ev.mutants and (r.outcome, r.hits) != (before.outcome, before.hits):
                ev.changed.setdefault(mid, {})[i] = r

    # 3. Ask the tests which of those edits they would catch.
    progress("tests", "Finding out which edits your tests would catch")
    broken, gaps, checked = _breakage(project, engine, seen, evidence, areas, deadline)

    items: list[Item] = list(broken)
    ledger, about = predict_ledger()
    for key in ranked:
        if key in evidence:
            ev = evidence[key]
            items += predict_items(ev, areas[key], ledger, about)
            items += exit_items(ev, areas[key]) or count_items(ev, areas[key])
    items += connect_items(project, seen, areas, set(ranked))

    rests = {key: round(importance(project, seen, key), 1) for key in ranked}
    weights: dict[str, float] = {}
    for key, value in rests.items():
        weights[areas[key]] = weights.get(areas[key], 0) + value
    kinds: dict[str, int] = {}
    for item in items:
        kinds[item.kind] = kinds.get(item.kind, 0) + 1
    return Bank(items, gaps, {a: math.sqrt(w) for a, w in weights.items()}, rests, areas, {
        "functions": len(project.functions), "executed": len(executed), "examined": len(ranked),
        "tests": len({base_test(t) for t, o in seen["outcomes"].items() if o == "passed"}),
        "calls_recorded": len(recorded_as),
        "calls_confirmed": sum(map(len, calls.values())),
        "edits": sum(map(len, mutants.values())), "edits_tested": checked,
        "tainted_functions": tainted, "kinds": kinds,
        "record_seconds": round(recorded - started, 1),
        "build_seconds": round(time.monotonic() - started, 1),
    })


def _breakage(project: Project, engine: Engine, seen: dict[str, Any],
              evidence: dict[str, Evidence], areas: dict[str, str], deadline: float
              ) -> tuple[list[Item], list[Gap], int]:
    durations: dict[str, float] = {}
    for nodeid, spent in seen["durations"].items():
        durations[base_test(nodeid)] = durations.get(base_test(nodeid), 0) + spent
    passing = {t for t, o in merge_outcomes(seen["outcomes"]).items() if o == "passed"}

    unowned = set(seen["unowned"])
    plans: list[tuple[str, Mutant, list[str], int]] = []
    for key, ev in evidence.items():
        # Run at import, in a shared fixture or behind a cache, a function affects tests that
        # were never seen calling it. We could not say honestly which tests an edit reaches.
        if key in unowned or ev.fn.cached:
            continue
        covering = sorted({base_test(t) for t in seen["tests"].get(key, ())})
        usable = [t for t in covering if t in passing]
        # "No test fails" is only true if we ran every test that could.
        if usable != covering or not covering or len(covering) > MAX_COVERING_TESTS \
                or sum(durations.get(t, 0) for t in covering) > 5:
            continue
        # Only edits proven to change a result on a real input. An edit that changes nothing
        # observable is not a gap in anybody's tests.
        visible = []
        for mid, results in ev.changed.items():
            shown = [i for i, r in results.items() if r.outcome != ev.calls[i].outcome]
            if shown:
                # Prefer edits that quietly give a wrong result over ones that just blow up.
                quiet = [i for i in shown if results[i].outcome["kind"] != "raise"]
                # And ones that matter to few inputs, which are the ones tests tend to miss.
                visible.append((not quiet, len(shown), ev.mutants[mid], (quiet or shown)[0]))
        rng = seeded("plan", key)
        rng.shuffle(visible)
        visible.sort(key=lambda v: v[:2])
        # Every line gets one edit tested before any line gets two.
        nth: dict[int, int] = {}
        queue = []
        for rank, (_, _, m, witness) in enumerate(visible):
            nth[m.line] = nth.get(m.line, 0) + 1
            queue.append((nth[m.line], rank, (key, m, covering, witness)))
        plans += [plan for *_, plan in sorted(queue, key=lambda q: q[:2])[:MAX_EDITS_TESTED]]
    # Round-robin across functions, so running out of time costs depth rather than breadth.
    turn: dict[str, int] = {}
    order = []
    for plan in plans:
        turn[plan[0]] = turn.get(plan[0], 0) + 1
        order.append((turn[plan[0]], plan))
    order.sort(key=lambda o: o[0])
    plans = [p for _, p in order]
    if not plans:
        return [], [], 0

    # Control: the same tests, same restrictions, no edit. A test that fails here (because it is
    # flaky, or needs the network) cannot testify about an edit.
    whole = sum(durations.get(t, 0) for t in passing)
    full = whole <= 10   # quick enough to confirm every gap against the entire suite
    needed = sorted(passing if full else {t for _, _, tests, _ in plans for t in tests})
    control = engine.check(None, needed, timeout=max(30.0, 10 * whole))
    if control is None:
        return [], [], 0
    steady = {t for t, o in merge_outcomes(control).items() if o == "passed"}

    begun = time.monotonic()
    enough = begun + 0.7 * (deadline - begun)   # the rest is for double-checking the questions

    def attempt(plan: tuple[str, Mutant, list[str], int]) -> dict[str, str] | None:
        if time.monotonic() > enough:
            return None
        _, m, tests, _ = plan
        limit = max(10.0, 8 * sum(durations.get(t, 0) for t in tests))
        got = engine.check(m, tests, timeout=limit)
        merged = merge_outcomes(got) if got else None
        if merged is None or not set(merged) >= set(tests):
            return None
        if full and "failed" not in merged.values():
            # Claiming that nothing notices is a strong claim, so give everything a chance to.
            everything = engine.check(m, sorted(steady), timeout=max(20.0, 8 * whole))
            if everything is None or "failed" in everything.values():
                return None
        return merged

    plans = [p for p in plans if set(p[2]) <= steady]
    with futures.ThreadPoolExecutor(WORKERS) as pool:
        outcomes = list(pool.map(attempt, plans))

    caught: dict[str, list[tuple[Mutant, dict[str, str]]]] = {}
    missed: dict[str, list[tuple[Mutant, dict[str, str]]]] = {}
    gaps, checked = [], 0
    for (key, m, tests, witness), result in zip(plans, outcomes):
        if result is None:
            continue
        checked += 1
        survived = "failed" not in result.values()
        (missed if survived else caught).setdefault(key, []).append((m, result))
        if survived:
            ev = evidence[key]
            call, now = ev.calls[witness], ev.changed[m.id][witness]
            gaps.append(Gap(key, m.line, m.before, m.after, m.summary, call.call, call.receiver,
                            outcome_text(call.outcome), outcome_text(now.outcome),
                            len(steady) if full else len(tests)))

    # One question per function. "No test fails" is always on offer, so keep it right about a
    # quarter of the time: any more often and it becomes the answer to give without looking.
    about = {"function": ""}

    def echo(texts: list[str], i: int) -> float:
        return name_overlap(texts[i], about["function"])

    ledger = Ledger({echo: 1.0, longness: 1.0, centrality: 1.0})
    rng = seeded("balance", *sorted(evidence))

    def questions(found: dict[str, list[tuple[Mutant, dict[str, str]]]]) -> list[Item]:
        made = []
        for key, options in sorted(found.items()):
            about["function"] = key
            for m, result in rng.sample(options, len(options)):
                bystanders = sorted(steady - set(result))
                item = break_item(evidence[key], areas[key], m, result, bystanders, ledger)
                if item:
                    made.append(item)
                    break
        return made

    items = questions(caught)
    spare = questions(missed)
    rng.shuffle(spare)
    items += spare[:max(1, round(len(items) / 3))]

    # Tests can lean on each other: one that passes in the full run, thanks to a cache an earlier
    # test filled, may fail alone. So each test named in a question has to do what the question
    # says when it runs by itself too.
    def holds(item: Item) -> bool:
        m = evidence[item.function].mutants[item.id.removeprefix("break:")]
        for option in item.options:
            if option.text == NOTHING_FAILS:
                continue
            if time.monotonic() > deadline + 15:
                return False
            test = option.text.replace(" :: ", "::")
            alone = engine.check(m, [test], timeout=max(10.0, 8 * durations.get(test, 0)))
            expected = "failed" if option.correct else "passed"
            if alone is None or merge_outcomes(alone).get(test) != expected:
                return False
        return True

    with futures.ThreadPoolExecutor(WORKERS) as pool:
        kept = list(pool.map(holds, items))
    return [i for i, ok in zip(items, kept) if ok], gaps, checked
