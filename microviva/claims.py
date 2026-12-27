"""What does the document claim, and do the person's own files back it up?"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import rules
from .model import Model, material
from .numbers import compare
from .reading import Passage
from .text import Search, locate, similar

MAX_CLAIMS = 12
PER_CLAIM = 6  # passages shown to the model for one claim
BATCH = 3

Progress = Callable[[str], None]


class ClaimFound(BaseModel):
    quote: str = Field(description="the sentence, copied exactly from the document")
    weight: Literal[1, 2, 3] = Field(description="3 if the document falls apart without it")


class Understood(BaseModel):
    about: str = Field(description="what the document says and asks for, in one plain sentence")
    claims: list[ClaimFound]


# The document comes first in every prompt that has all of it, word for word the same, so that
# endpoints which cache the start of a prompt read it once.
_READ = """{text}

Read this document. The person responsible for it will soon be questioned about it by \
{reader}.

Pick out up to {n} claims it depends on: figures, comparisons, causes, forecasts and promises that \
the reader could challenge. Choose single sentences that say something checkable. Leave out \
headings, definitions, background everyone accepts, and descriptions of what the document contains.

Copy each one exactly as written, including its numbers."""


def text_of(passages: Sequence[Passage], limit: int) -> str:
    out, where, size = [], None, 0
    for p in passages:
        mark = f"\n[{p.where}]\n" if p.where != where else ""
        size += len(mark) + len(p.text) + 1
        if size > limit:
            break
        out.append(f"{mark}{p.text}")
        where = p.where
    return "\n".join(out).strip()


def numbered(passages: Sequence[Passage]) -> str:
    return material(
        "passages",
        "\n\n".join(f"[{n}] {p.file}, {p.where}\n{p.text}" for n, p in enumerate(passages, 1)),
    )


def windows(passages: Sequence[Passage], limit: int) -> list[Sequence[Passage]]:
    out, start, size = [], 0, 0
    for i, p in enumerate(passages):
        size += len(p.text) + 40
        if size > limit and i > start:
            out.append(passages[start:i])
            start, size = i, len(p.text)
    out.append(passages[start:])
    return out


def find(model: Model, document: Sequence[Passage], reader: str, window: int) -> dict[str, Any]:
    """The document in a sentence, and its main claims in the order they appear."""
    parts = windows(document, window)
    per = MAX_CLAIMS if len(parts) == 1 else max(5, 2 * MAX_CLAIMS // len(parts))
    about = ""
    found: list[dict[str, Any]] = []
    for part in parts:
        got = model.ask(
            _READ.format(
                reader=reader, n=per, text=material("document", text_of(part, window * 2))
            ),
            Understood,
        )
        about = about or got.about.strip()
        for c in got.claims[: per + 4]:
            at = locate(c.quote, document)
            if at is None or any(similar(at.text, f["text"]) > 0.85 for f in found):
                continue
            place = document[at.index]
            found.append(
                {"text": at.text, "where": place.where, "weight": c.weight, "_at": at.index}
            )
    keep = sorted(range(len(found)), key=lambda i: (-found[i]["weight"], i))[:MAX_CLAIMS]
    chosen = sorted((found[i] for i in keep), key=lambda c: c["_at"])
    return {"about": about, "claims": [{k: v for k, v in c.items() if k != "_at"} for c in chosen]}


# ---------------------------------------------------------------------------------- checking


class Quoted(BaseModel):
    passage: int = Field(description="the number of the passage")
    quote: str = Field(description="the words that settle it, copied exactly")


class Checked(BaseModel):
    claim: int
    reason: str = Field(description="what the passages say about this claim, in one sentence")
    verdict: Literal["supported", "partly", "contradicted", "absent"]
    quotes: list[Quoted]


class Checks(BaseModel):
    checks: list[Checked]


_CHECK = """Check each claim against the passages, which come from the claimant's own files.

- supported: a passage says the same thing, or the claim follows from its figures.
- partly: passages back some of it, or a weaker version of it.
- contradicted: a passage says something different about the same thing: another figure, the \
opposite direction, another cause.
- absent: no passage is about this. Say absent rather than guess. Do not use your own knowledge.

Compare names, dates, directions and figures one by one. If a claim gives a change, a share or a \
total, work it out from the figures in the passages, say what you get, and if it differs the claim \
is contradicted. Quote the passages you relied on, copied \
exactly. For absent, give no quotes.

{claims}

{passages}"""


def check(
    model: Model,
    claims: list[dict[str, Any]],
    sources: Sequence[Passage],
    progress: Progress = lambda _: None,
    parallel: int = 3,
) -> list[dict[str, Any]]:
    """Each claim with a verdict, the evidence for it and a note on its numbers."""
    if not sources:
        return [{**c, "verdict": rules.UNCHECKED, "reason": "", "evidence": []} for c in claims]
    search = Search(sources)
    done = 0

    def one(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal done
        out = _check_batch(model, batch, sources, search)
        done += len(batch)
        progress(f"Checking claims against your files: {min(done, len(claims))} of {len(claims)}")
        return out

    batches = [claims[i : i + BATCH] for i in range(0, len(claims), BATCH)]
    with ThreadPoolExecutor(max(1, parallel)) as pool:
        return [c for batch in pool.map(one, batches) for c in batch]


def _check_batch(
    model: Model, batch: list[dict[str, Any]], sources: Sequence[Passage], search: Search
) -> list[dict[str, Any]]:
    shown, answers = ask(model, [c["text"] for c in batch], sources, search)
    return [{**c, **settle(c["text"], answers.get(n), shown)} for n, c in enumerate(batch, 1)]


def ask(
    model: Model, claims: list[str], sources: Sequence[Passage], search: Search
) -> tuple[list[Passage], dict[int, Checked]]:
    """What the model makes of a few claims, by number, and the passages it was shown."""
    shown = [sources[i] for i in dict.fromkeys(i for c in claims for i in search.top(c, PER_CLAIM))]
    if not shown:
        return [], {}
    listed = "\n".join(f"Claim {n}: {c}" for n, c in enumerate(claims, 1))
    got = model.ask(_CHECK.format(claims=listed, passages=numbered(shown)), Checks)
    return shown, {a.claim: a for a in got.checks}


def settle(claim: str, a: Checked | None, shown: list[Passage]) -> dict[str, Any]:
    if a is None or a.verdict == "absent":
        return {"verdict": rules.ABSENT, "reason": "", "evidence": [], "numbers": []}
    evidence: list[dict[str, str]] = []
    cited: list[Passage] = []
    for q in a.quotes[:4]:
        # Look where the model pointed first, then anywhere it was shown.
        first = [shown[q.passage - 1]] if 0 < q.passage <= len(shown) else []
        for place in (first, shown):
            at = locate(q.quote, place)
            if at:
                p = place[at.index]
                cited.append(p)
                if all(at.text != e["quote"] for e in evidence):
                    evidence.append({"file": p.file, "where": p.where, "quote": at.text})
                break
    quotes = "\n".join(e["quote"] for e in evidence)
    missing, derived = compare(claim, quotes, "\n".join(p.text for p in cited))
    # A figure must stand in the passage that was cited. Small counts written as words ("two
    # queues") are often spread over several, so for those anywhere the model looked will do.
    anywhere, _ = compare(claim, quotes, "\n".join(p.text for p in shown))
    missing = [m for m in missing if not m.isalpha() or m in anywhere]
    verdict = rules.verdict(a.verdict, len(evidence), missing)
    notes = derived
    if verdict == rules.PARTLY and missing:
        notes = [f"Not found in the source: {', '.join(missing)}", *derived]
    return {
        "verdict": verdict,
        "reason": a.reason.strip() if evidence else "",
        "evidence": evidence,
        "numbers": notes if verdict != rules.ABSENT else [],
    }
