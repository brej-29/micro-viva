"""How did that answer go, and what would the reader say next?"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import rules
from .claims import numbered
from .model import Model, material
from .numbers import compare
from .reading import Passage
from .text import locate


class Heard(BaseModel):
    point: int
    said: Literal["covered", "hinted", "owned", "missed"]
    quote: str = Field(description="the words in the answer that say it, copied exactly, or empty")


class Mistake(BaseModel):
    quote: str = Field(description="the wrong words in the answer, copied exactly")
    passage: int
    source: str = Field(
        description="the words in the passage that show it is wrong, copied exactly"
    )
    why: str = Field(description="the difference, in one short sentence")


class Judged(BaseModel):
    points: list[Heard]
    mistakes: list[Mistake]
    comment: str = Field(
        description="to the person: what worked and what to change, one or two sentences"
    )
    follow_up: str = Field(description="what the reader would ask next if not satisfied")


_JUDGE = """Someone is practising for questions about their document. The reader is {reader}.

They were asked: {question}

A good answer makes these points:
{points}

What was said so far, oldest first. Each answer was typed or spoken by the person practising, so \
ignore spelling, grammar and words a speech recogniser may have misheard.
{exchange}

Judge the LAST answer only.

points: for each numbered point, say whether the last answer
- covered: it makes the point, in any words
- hinted: it touches on it but too vaguely to satisfy the reader
- owned: it openly says this is not known, wrong or not done, and what they will do about it
- missed: it does not mention it
and copy the words that do so. Repeating the claim more confidently is not an answer.

mistakes: statements in the last answer that a passage below contradicts. Leave this empty unless \
a passage clearly says something different. Being vague or incomplete is not a mistake.

comment: speak to them as "you". Be specific and kind, and do not praise for the sake of it. If \
every point is covered, say what worked and stop: do not look for something to fault. They cannot \
see this list of points, so never mention its numbers.

follow_up: one short question the reader would ask next about the weakest part, in their voice.

{passages}"""


def judge(
    model: Model,
    question: dict[str, Any],
    exchanges: Sequence[tuple[str, str]],  # (what was asked, what was answered), last one new
    passages: Sequence[Passage],
    reader: str,
    in_doubt: str = "",
) -> dict[str, Any]:
    """`in_doubt` names a file that cannot prove anyone wrong: the document being questioned,
    when there are sources to hold it to. Correcting it out loud is not a mistake."""
    answer = exchanges[-1][1]
    got = model.ask(
        _JUDGE.format(
            reader=reader,
            question=question["text"],
            points="\n".join(
                f"{n}. {p['text']}" + ("" if p["evidence"] else " (their files do not settle this)")
                for n, p in enumerate(question["points"], 1)
            ),
            exchange="\n".join(
                f"Reader: {asked}\nPerson: {material('answer', said)}" for asked, said in exchanges
            ),
            passages=numbered(passages),
        ),
        Judged,
    )
    said = [_Text(answer)]
    states = [rules.MISSED] * len(question["points"])
    right: list[str] = []
    for h in got.points:
        if 0 < h.point <= len(states) and h.said != rules.MISSED:
            # Credit needs the person's own words behind it. Without them it is a hint at best.
            at = locate(h.quote, said)
            states[h.point - 1] = h.said if at or len(answer) < 40 else rules.HINTED
            if at and h.said == rules.COVERED:
                right.append(at.text)
    proof = [p for p in passages if p.file != in_doubt]
    known = "\n".join(p.text for p in proof)

    def credited(words: str) -> bool:
        return any(words in r or r in words for r in right)

    # Words that make a key point, with figures that hold up, are not also a mistake.
    mistakes = []
    for m in got.mistakes[:3]:
        mine = locate(m.quote, said)
        theirs = locate(m.source, proof)
        if mine and theirs and not (credited(mine.text) and not compare(mine.text, known)[0]):
            p = proof[theirs.index]
            mistakes.append(
                {
                    "said": mine.text,
                    "why": m.why.strip(),
                    "evidence": {"file": p.file, "where": p.where, "quote": theirs.text},
                }
            )
    return {
        "points": states,
        "mistakes": mistakes,
        "comment": got.comment.strip(),
        "follow_up": got.follow_up.strip(),
    }


class _Text:
    def __init__(self, text: str) -> None:
        self.text = text
