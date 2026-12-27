"""Finding things in text: sentences, search, and the exact place a quote came from.

A quote from a language model is only a pointer. `locate` turns it into the words that are really
in the file, or into nothing, so invented evidence can never reach the screen.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Protocol

_END = re.compile(
    r"(?<!\b[A-Z])(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bNo)(?<!\bet al)"
    r"(?<!\bFig)(?<!\bapprox)[.!?][\"”’)\]]*\s+(?=[\"“(\[]?[A-Z0-9•])|\n+"
)


def sentences(text: str) -> list[str]:
    out, start = [], 0
    for m in _END.finditer(text):
        out.append(text[start : m.end()].strip())
        start = m.end()
    out.append(text[start:].strip())
    return [s for s in out if s]


# ----------------------------------------------------------------------------------- quotes

_SAME = {
    **dict.fromkeys("‘’‛′`", "'"),
    **dict.fromkeys("“”„″", '"'),
    **dict.fromkeys("‐‑‒–—−", "-"),
    "ﬁ": "fi", "ﬂ": "fl", "…": "...", "\u00ad": "",
}  # fmt: skip


def _plain(text: str) -> tuple[str, list[int]]:
    """Lower case, one kind of quote and dash, single spaces; and where each letter came from."""
    out: list[str] = []
    origin: list[int] = []
    for i, ch in enumerate(text):
        for c in _SAME.get(ch, ch).lower():
            if c.isspace():
                if not out or out[-1] == " ":
                    continue
                c = " "
            out.append(c)
            origin.append(i)
    return "".join(out), origin


class HasText(Protocol):
    @property
    def text(self) -> str: ...


@dataclass(frozen=True)
class Found:
    index: int  # which passage
    text: str  # the words as they are in the file


def locate(quote: str, passages: Sequence[HasText]) -> Found | None:
    wanted = _plain(quote)[0].strip(" \"'.")
    if "..." in wanted:  # the model skipped a stretch: look for the longest piece it kept
        wanted = max(wanted.split("..."), key=len).strip(" \"'.")
    if len(wanted) < 6:
        return None
    for i, p in enumerate(passages):
        body, origin = _plain(p.text)
        at = body.find(wanted)
        if at >= 0:
            return Found(i, _whole_words(p.text, origin[at], origin[at + len(wanted) - 1] + 1))
    return _nearly(wanted, passages)


def _whole_words(text: str, a: int, b: int) -> str:
    while a > 0 and text[a - 1].isalnum() and text[a].isalnum():
        a -= 1
    while b < len(text) and text[b].isalnum() and text[b - 1].isalnum():
        b += 1
    if b < len(text) and text[b] in ".!?%)":
        b += 1
    return " ".join(text[a:b].split())


def _nearly(wanted: str, passages: Sequence[HasText]) -> Found | None:
    """A sentence copied with a slip. Its numbers must still match exactly."""
    digits = re.findall(r"\d+", wanted)
    best, found = 0.88, None
    for i, p in enumerate(passages):
        for s in sentences(p.text):
            plain = _plain(s)[0].strip(" \"'.")
            if re.findall(r"\d+", plain) != digits:
                continue
            matcher = SequenceMatcher(None, wanted, plain, autojunk=False)
            if matcher.real_quick_ratio() > best and matcher.quick_ratio() > best:
                ratio = matcher.ratio()
                if ratio > best:
                    best, found = ratio, Found(i, s)
    return found


# ----------------------------------------------------------------------------------- search

_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "can", "could", "did", "do",
    "does", "for", "from", "had", "has", "have", "how", "if", "in", "into", "is", "it", "its",
    "may", "might", "more", "most", "no", "not", "of", "on", "or", "our", "should", "so",
    "some", "such", "than", "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "those", "to", "was", "we", "were", "what", "when", "where", "which", "who", "why",
    "will", "with", "would", "you", "your",
}  # fmt: skip
_WORD = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")


def words(text: str) -> list[str]:
    out = []
    for w in _WORD.findall(_plain(text)[0]):
        if w[0].isdigit():
            out.append(w.replace(",", ""))
        elif w not in _STOP and len(w) > 1:
            out.append(_stem(w))
    return out


_ENDINGS = ("ations", "ation", "ingly", "ings", "ing", "edly", "ies", "ied", "ed", "es", "ly", "s")  # fmt: skip


def _stem(w: str) -> str:
    for end in _ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3 and not w.endswith("ss"):
            w = w[: -len(end)] + ("y" if end in ("ies", "ied") else "")
            break
    return w[:-1] if w.endswith("e") and len(w) > 4 else w


class Search:
    """BM25. Small, exact about numbers, and it can say why it chose a passage."""

    def __init__(self, passages: Sequence[HasText]) -> None:
        self._docs = [Counter(words(p.text)) for p in passages]
        self._sizes = [sum(d.values()) or 1 for d in self._docs]
        self._mean = sum(self._sizes) / len(self._sizes) if self._sizes else 1
        seen = Counter(w for d in self._docs for w in d)
        n = len(self._docs)
        self._idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in seen.items()}

    def top(self, query: str, k: int) -> list[int]:
        """The best passages, best first. Nothing in common means not returned."""
        wanted = Counter(words(query))
        scored = []
        for i, (doc, size) in enumerate(zip(self._docs, self._sizes, strict=True)):
            score = sum(
                self._idf[w] * doc[w] * 2.2 / (doc[w] + 1.2 * (0.25 + 0.75 * size / self._mean))
                for w in wanted
                if w in doc
            )
            if score > 0:
                scored.append((-score, i))
        return [i for _, i in sorted(scored)[:k]]


def similar(a: str, b: str) -> float:
    """Share of words two sentences have in common, from 0 to 1."""
    x, y = set(words(a)), set(words(b))
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0
