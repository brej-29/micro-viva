"""Tier 3 of the evidence-alignment cascade (D6/R4) — optional, off by default.

Tiers 1 and 2 (exact match, alias table) are deterministic and offline. They miss genuine
paraphrase: a candidate saying "Memcached" about an artifact that says "Redis" is describing
something adjacent, not something absent. This tier catches that.

It is deliberately the *last* tier and never the first:

  * It can only ever RESCUE a would-be discrepancy. It cannot create one. So the worst case for
    a failure here is the behaviour we already had without it.
  * A semantic match is reported as `indirect` support with its score recorded, never as `direct`.
    The weaker evidence stays visible in the output.
  * If the flag is off, the key is missing, or the call fails, `align()` runs tiers 1-2 and the
    system behaves exactly as it does today.

Enable with ALIGNMENT_SEMANTIC=true. The threshold is a tunable, not a truth — it is recorded in
the output next to every match it makes, precisely because "why 0.72?" is a fair question and the
honest answer is "it was chosen by hand and would need calibrating against labelled pairs before
anyone's result depended on it."
"""

from __future__ import annotations

import math

from .. import settings


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class GeminiSemanticMatcher:
    """Callable matching `alignment.SemanticMatcher`.

    Embeddings are cached per process and keyed by term. An artifact index is small (tens of
    terms) and stable for a whole session, so this is a handful of calls per viva, not per turn.
    """

    def __init__(self) -> None:
        if not settings.GEMINI_API_KEY:
            raise RuntimeError("semantic alignment enabled but GEMINI_API_KEY is not set")
        from google import genai

        self._client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self._cache: dict[str, list[float]] = {}

    def _embed(self, text: str) -> list[float] | None:
        if text in self._cache:
            return self._cache[text]
        try:
            resp = self._client.models.embed_content(
                model=settings.EMBEDDING_MODEL, contents=text
            )
            vector = list(resp.embeddings[0].values)
        except Exception:
            # Degrade to tiers 1-2 rather than failing the turn (D14).
            return None
        self._cache[text] = vector
        return vector

    def __call__(self, entity: str, index: set[str]) -> tuple[str, float] | None:
        target = self._embed(entity)
        if target is None:
            return None

        best: tuple[str, float] | None = None
        for term in index:
            vector = self._embed(term)
            if vector is None:
                continue
            score = _cosine(target, vector)
            if best is None or score > best[1]:
                best = (term, score)

        if best and best[1] >= settings.ALIGNMENT_SEMANTIC_THRESHOLD:
            return best
        return None
