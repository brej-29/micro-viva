"""What will the reader ask, and what would a good answer have to contain?"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import rules
from .claims import Progress, numbered, text_of
from .model import Model, material
from .numbers import compare
from .reading import Passage
from .text import Search, locate, sentences, similar

COUNT = 10
BATCH = 2

READERS: dict[str, tuple[str, str]] = {
    "manager": (
        "Your manager",
        "their manager, who is short of time and will have to defend this to their own boss. They "
        "care whether the figures hold up, what it costs, what could go wrong and what happens next",
    ),
    "client": (
        "A client",
        "a client who is paying for this. They care whether it fits their situation, what they get "
        "for the money, what has been glossed over and why they should believe the promises",
    ),
    "investor": (
        "An investor",
        "an investor who has seen hundreds of these. They care about the size of the market, how "
        "the growth figures were reached, what competitors will do and what has to go right",
    ),
    "examiner": (
        "An examiner",
        "an academic examiner who knows the field. They care about how the method supports the "
        "conclusions, what else could explain the results, what was left out and what is new",
    ),
    "executives": (
        "A board or leadership team",
        "a leadership team deciding between this and other uses of the same money. They care about "
        "the evidence, the risks, the alternatives that were rejected and who is accountable",
    ),
    "engineer": (
        "A technical reviewer",
        "a senior technical reviewer. They care about how it was measured, what breaks at scale, "
        "which assumptions are hidden and why a simpler option was not chosen",
    ),
}

Angle = Literal[
    "evidence", "method", "assumption", "alternative", "risk", "cost", "missing", "next"
]


class Asked(BaseModel):
    question: str = Field(description="one question, as this reader would say it aloud")
    angle: Angle
    claim: int = Field(description="number of the claim it is about, or 0")
    why: str = Field(description="what worries the reader, in one short sentence")
    hard: Literal[1, 2, 3]


class Questions(BaseModel):
    questions: list[Asked]


_ASK = """{text}

The reader is {reader}.{note}

They have read this document and will question the person responsible for it. Write the {n} \
questions they are most likely to ask that would be hardest to answer.

Each question must
- be about something specific in this document: name the figure, decision, method or gap
- be one question, short enough to say aloud, in plain words
- need knowledge or reasoning to answer, not reading a line back

Look for what is claimed without evidence, how each number was arrived at, assumptions nobody \
stated, other explanations for the results, options that were not considered, what it costs, what \
happens if it goes wrong, and important things the document never mentions. Use a mix of angles. \
Do not ask two questions about the same thing.

These are its main claims, with what checking them against the person's files showed:
{claims}"""

_FOUND = {
    rules.BACKED: "backed up by their files",
    rules.PARTLY: "only partly backed up",
    rules.CONFLICT: "CONTRADICTED by their files",
    rules.ABSENT: "nothing in their files supports it",
    rules.UNCHECKED: "not checked",
}


def describe(claims: Sequence[dict[str, Any]]) -> str:
    return (
        "\n".join(
            f"{n}. {c['text']} ({_FOUND[c['verdict']]}{': ' + c['reason'] if c['reason'] else ''})"
            for n, c in enumerate(claims, 1)
        )
        or "(none found)"
    )


def write(
    model: Model,
    document: Sequence[Passage],
    claims: Sequence[dict[str, Any]],
    reader: str,
    note: str,
    window: int,
    count: int = COUNT,
) -> list[dict[str, Any]]:
    got = model.ask(
        _ASK.format(
            reader=reader,
            note=f" The person adds: {material('note', note)}" if note else "",
            n=count + 5,
            claims=describe(claims),
            text=material("document", text_of(document, window)),
        ),
        Questions,
    )
    pool = [
        {
            "text": q.question.strip(),
            "angle": q.angle,
            "claim": q.claim - 1 if 0 < q.claim <= len(claims) else None,
            "why": q.why.strip(),
            "hard": q.hard,
        }
        for q in got.questions
        if len(q.question.strip()) > 10
    ]
    return [pool[i] for i in rules.choose(pool, claims, count, similar)]


# ---------------------------------------------------------------------------- what to say


class Point(BaseModel):
    text: str = Field(description="one thing a good answer must say, in under 20 words")
    passage: int = Field(description="the passage that shows it, or 0 if none does")
    quote: str = Field(description="the words that show it, copied exactly, or empty")


class Prepared(BaseModel):
    question: int
    points: list[Point]
    answer: str = Field(description="the answer to give, two to four spoken sentences")


class Preparations(BaseModel):
    prepared: list[Prepared]


_PREPARE = """Someone will be asked the questions below about a document they wrote. For each question, \
work out from the passages what a good answer must say.

- points: one to three separate things that answer the question itself. Do not add facts that are \
merely related. Quote the passage that shows each one. If the passages do not answer the question, \
give one point, with passage 0 and no quote, saying what the person has to find out or admit.
- answer: what the person could say aloud to the reader, two to four sentences, as "I" or "we". \
Never "the document states". If a passage shows the document is wrong, say so and give the right \
figure. If the passages do not settle it, say that it is not known yet and how to find out. Never \
invent a fact, a figure or a source.

The document cannot prove itself. A sentence from it that makes the claim being questioned is not \
evidence for that claim.

{questions}

{passages}"""

# When the model has nothing honest to offer.
_OPEN = "Say what you know about this, and what you still have to find out"
_NO_ANSWER = "I cannot show you that yet. I will find where it comes from and get back to you."


def prepare(
    model: Model,
    questions: list[dict[str, Any]],
    claims: Sequence[dict[str, Any]],
    passages: Sequence[Passage],
    progress: Progress = lambda _: None,
    parallel: int = 3,
) -> list[dict[str, Any]]:
    """Give each question its key points, each tied to a real place in the files or to a gap."""
    search = Search(passages)
    done = 0

    def one(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal done
        out = _prepare_batch(model, batch, claims, passages, search)
        done += len(batch)
        progress(f"Working out good answers: {min(done, len(questions))} of {len(questions)}")
        return out

    batches = [questions[i : i + BATCH] for i in range(0, len(questions), BATCH)]
    with ThreadPoolExecutor(max(1, parallel)) as pool:
        return [q for batch in pool.map(one, batches) for q in batch]


def _prepare_batch(
    model: Model,
    batch: list[dict[str, Any]],
    claims: Sequence[dict[str, Any]],
    passages: Sequence[Passage],
    search: Search,
) -> list[dict[str, Any]]:
    wanted: list[list[int]] = []
    for q in batch:
        claim = claims[q["claim"]] if q["claim"] is not None else None
        cited = [
            i
            for i, p in enumerate(passages)
            if claim
            for e in claim["evidence"]
            if e["file"] == p.file
            and e["where"] == p.where
            and e["quote"][:40] in " ".join(p.text.split())
        ]
        near = search.top(f"{q['text']} {q['why']} {claim['text'] if claim else ''}", 7)
        wanted.append(list(dict.fromkeys(cited[:2] + near))[:8])
    shown = list(dict.fromkeys(i for w in wanted for i in w))
    lines = []
    for n, q in enumerate(batch, 1):
        lines.append(f"Question {n}: {q['text']}")
        if q["claim"] is not None:
            lines.append(f"  It is about this claim: {describe([claims[q['claim']]])[3:]}")
    places = [passages[i] for i in shown]
    got = model.ask(
        _PREPARE.format(
            questions="\n".join(lines),
            passages=numbered(places),
        ),
        Preparations,
    )
    by_number = {p.question: p for p in got.prepared}
    out = []
    for n, q in enumerate(batch, 1):
        p = by_number.get(n)
        claim = claims[q["claim"]] if q["claim"] is not None else None
        points = [
            point
            for point in (_ground(x, places) for x in (p.points[:4] if p else []))
            if not _circular(point, claim, document=passages[0].file)
        ]
        if not points:
            what = f"Show where this comes from: {claim['text']}" if claim else _OPEN
            points = [{"text": what, "evidence": None}]
        out.append(
            {
                **q,
                "points": points,
                "answer": _honest(p.answer if p else "", claim, points, places),
                "passages": wanted[n - 1],
            }
        )
    return out


def _ground(point: Point, places: Sequence[Passage]) -> dict[str, Any]:
    evidence = None
    if point.quote.strip():
        first = [places[point.passage - 1]] if 0 < point.passage <= len(places) else []
        for place in (first, places):
            at = locate(point.quote, place)
            if at:
                p = place[at.index]
                evidence = {"file": p.file, "where": p.where, "quote": at.text}
                break
    return {"text": point.text.strip(), "evidence": evidence}


def _circular(point: dict[str, Any], claim: dict[str, Any] | None, document: str) -> bool:
    """Does it offer the shaky claim itself as the proof of the claim?"""
    e = point["evidence"]
    if e and e["file"] != document:
        return False
    return _restates(e["quote"] if e else point["text"], claim)


def _restates(text: str, claim: dict[str, Any] | None) -> bool:
    """Is this just the claim again? Saying it twice does not make it true."""
    if claim is None or claim["verdict"] == rules.BACKED:
        return False
    return similar(text, claim["text"]) > 0.75 and not compare(text, claim["text"])[0]


def _honest(
    answer: str,
    claim: dict[str, Any] | None,
    points: Sequence[dict[str, Any]],
    places: Sequence[Passage],
) -> str:
    """A suggested answer without figures that are in no file, or the shaky claim repeated."""
    if claim and claim["verdict"] == rules.ABSENT and not any(p["evidence"] for p in points):
        return _NO_ANSWER  # there is nothing to answer with, however confident the model sounds
    known = "\n".join(p.text for p in places)
    kept = [s for s in sentences(answer) if not compare(s, known)[0] and not _restates(s, claim)]
    return " ".join(kept) or _NO_ANSWER
