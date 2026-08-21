"""The model boundary.

Everything the system knows about LLMs lives behind this file. Two deliberate choices:

D2 — we prompt-and-parse rather than using a provider's native JSON-schema mode. That costs a
higher malformed-output rate and buys provider portability: swapping Gemini for Claude or a local
model touches one adapter and nothing else. It also means the repair-retry path below is a live
code path exercised by real traffic, not a contrived test case.

R1/R2 — LangGraph orchestrates the graph but model calls do NOT go through langchain. A node is
an ordinary function that calls `call_structured`.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from .. import settings

_log = logging.getLogger("microviva.llm")

T = TypeVar("T", bound=BaseModel)


class LLMTimeout(RuntimeError):
    """Provider did not respond within settings.LLM_TIMEOUT_S."""


class LLMUnavailable(RuntimeError):
    """The provider cannot serve this request and retrying will not help.

    Kept separate from LLMTimeout on purpose. A timeout is transient and degrading quietly is the
    right response; a bad key, a revoked project or an exhausted billing account is an operator
    problem, and silently serving templated questions hides it. Both still degrade rather than
    crash a live viva — but this one says why, loudly, and shows up in /api/health.
    """


class LLMInvalidOutput(RuntimeError):
    """Output still failed schema validation after the repair retry was spent."""

    def __init__(self, message: str, raw: str = "") -> None:
        super().__init__(message)
        self.raw = raw


class LLMClient(Protocol):
    """One method. Adapters implement raw text in, raw text out; parsing is our job.

    `role` is passed through for telemetry and so the fake adapter can script per-role
    responses. Real adapters ignore it beyond logging.
    """

    def complete(self, prompt: str, *, model: str, timeout_s: float, role: str) -> str: ...


@dataclass
class CallMeta:
    """Per-call telemetry. Aggregated into the result so cost/latency is visible (D21/R5)."""

    role: str
    model: str
    latency_ms: int = 0
    attempts: int = 1
    repaired: bool = False
    transient_retries: int = 0
    prompt_chars: int = 0
    response_chars: int = 0


@dataclass
class CallLog:
    calls: list[CallMeta] = field(default_factory=list)

    def add(self, m: CallMeta) -> None:
        self.calls.append(m)

    @property
    def total_ms(self) -> int:
        return sum(c.latency_ms for c in self.calls)

    @property
    def repairs(self) -> int:
        return sum(1 for c in self.calls if c.repaired)


_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def extract_json(text: str) -> str:
    """Pull a JSON object out of a model response.

    Models wrap JSON in markdown fences, prepend "Here is the JSON:", and append commentary.
    This is the tax for prompt-and-parse (D2) and it is cheaper than it looks: fenced block
    first, then the outermost brace pair.
    """
    if not text or not text.strip():
        raise LLMInvalidOutput("empty response from model", raw=text or "")

    m = _FENCE.search(text)
    if m:
        return m.group(1).strip()

    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise LLMInvalidOutput("no JSON object found in response", raw=text)
    return text[start : end + 1]


_REPAIR_TEMPLATE = """Your previous response could not be parsed.

Previous response:
{previous}

Error:
{error}

Return ONLY a valid JSON object matching the required schema. No prose, no markdown fences.
"""


def call_structured(
    client: LLMClient,
    *,
    role: str,
    prompt: str,
    schema: type[T],
    log: CallLog | None = None,
) -> T:
    """Call the model and return a validated domain object, or raise.

        prompt  →  raw text  →  extract JSON  →  Pydantic  ──valid──►  domain object
                                                     │
                                                  invalid
                                                     ▼
                                          repair retry (error fed back), once
                                                     │
                                              still invalid
                                                     ▼
                                              LLMInvalidOutput
                                       (caller degrades gracefully — D14)

    Raising here is correct: this layer does not know what a sensible fallback is. The callers in
    llm/roles.py do, and each one degrades differently.
    """
    model = settings.ROLE_MODELS.get(role, settings.MODEL_FAST)
    meta = CallMeta(role=role, model=model, prompt_chars=len(prompt))
    attempt_prompt = prompt
    last_error = ""
    last_raw = ""

    started = time.perf_counter()
    try:
        for attempt in range(settings.LLM_MAX_REPAIR_RETRIES + 1):
            meta.attempts = attempt + 1
            raw = _complete_with_backoff(client, attempt_prompt, model=model, role=role, meta=meta)
            last_raw = raw
            meta.response_chars = len(raw)
            try:
                return schema.model_validate_json(extract_json(raw))
            except (ValidationError, ValueError, json.JSONDecodeError, LLMInvalidOutput) as exc:
                last_error = str(exc)[:800]
                meta.repaired = True
                attempt_prompt = (
                    prompt
                    + "\n\n"
                    + _REPAIR_TEMPLATE.format(previous=raw[:2000], error=last_error)
                )
        raise LLMInvalidOutput(
            f"{role}: schema validation failed after {meta.attempts} attempts: {last_error}",
            raw=last_raw,
        )
    finally:
        meta.latency_ms = int((time.perf_counter() - started) * 1000)
        if log is not None:
            log.add(meta)


# Substrings that mark a 429 as "you have no money" rather than "you are going too fast".
_BILLING = ("credits are depleted", "billing", "quota exceeded", "exceeded your current quota",
            "insufficient_quota", "credit balance is too low")


def classify_http_error(status: int | None, message: str, role: str) -> Exception:
    """Shared by every provider adapter: is this worth retrying, or is it an operator problem?

    Getting this wrong is how a misconfigured deployment looks healthy — every call fails, every
    role falls back to a template, and the viva still returns a plausible result.
    """
    low = message.lower()
    if status in (401, 403) or "api key not valid" in low or "invalid_api_key" in low:
        return LLMUnavailable(f"{role}: provider rejected the API key ({status}). Check your key.")
    if status in (400, 422):
        return LLMUnavailable(
            f"{role}: the provider rejected the request as invalid ({status}). This is a "
            f"configuration problem, not a transient one: {message[:200]}"
        )
    if status == 404:
        return LLMUnavailable(
            f"{role}: model not found ({status}). Check MODEL_FAST / MODEL_STRONG — the "
            f"configured id does not exist on this account."
        )
    if status == 429 and any(m in low for m in _BILLING):
        return LLMUnavailable(
            f"{role}: the provider account is out of credit or over its billing quota. "
            f"This is not a transient error; add credit or switch provider."
        )
    # 429 rate limits, 500s, 503s and genuine timeouts: transient, worth retrying.
    return LLMTimeout(f"{role}: transient provider failure ({status}): {message[:200]}")


def _complete_with_backoff(client: LLMClient, prompt: str, *, model: str, role: str,
                           meta: CallMeta) -> str:
    """Retry transient provider failures; give up immediately on permanent ones.

    Classifying a 503 as transient is only useful if something acts on it. Without this, a
    provider hiccup during a live viva costs a real turn: the role degrades to a template and the
    candidate's confidence takes a permanent hit for a problem that would have cleared in a
    second.

    LLMUnavailable is deliberately NOT retried — a bad key or an empty account will still be bad
    on the third attempt, and retrying just adds latency to an error the operator has to fix.
    """
    delay = settings.LLM_RETRY_BACKOFF_S
    for attempt in range(settings.LLM_MAX_TRANSIENT_RETRIES + 1):
        try:
            return client.complete(
                prompt, model=model, timeout_s=settings.LLM_TIMEOUT_S, role=role
            )
        except LLMTimeout:
            if attempt >= settings.LLM_MAX_TRANSIENT_RETRIES:
                raise
            meta.transient_retries += 1
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


class FallbackClient:
    """Tries providers in order, and remembers which ones are dead.

    Motivated by an actual outage during development: a Gemini account ran out of credit
    mid-session, and because every role degrades gracefully the app kept serving templated
    questions and looked healthy. Degrading is the right behaviour when there is nothing else to
    try — but when a second provider is configured, trying it is obviously better than falling
    back to a template.

    Two rules make this safe rather than just hopeful:

      * Only PERMANENT failures retire a provider. A timeout is transient; the primary may well
        answer the next call, and retiring it over one blip would silently move the whole session
        onto a different model mid-viva.
      * A retired provider is skipped for the rest of the process. Re-probing a dead account on
        every call adds a round trip to every single request to learn nothing new.

    If the whole chain is exhausted the last error propagates, and the roles degrade as before.
    """

    def __init__(self, chain: list[tuple[str, LLMClient]]) -> None:
        if not chain:
            raise ValueError("fallback chain is empty")
        self._chain = chain
        self._retired: set[str] = set()

    @property
    def active(self) -> str:
        for name, _ in self._chain:
            if name not in self._retired:
                return name
        return self._chain[-1][0]

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self._chain]

    def complete(self, prompt: str, *, model: str, timeout_s: float, role: str) -> str:
        last: Exception | None = None
        for name, client in self._chain:
            if name in self._retired:
                continue
            # `model` was resolved for the primary; each provider needs its own id.
            fast, strong = settings.models_for(name)
            resolved = strong if role == "answer_evaluator" else fast
            try:
                return client.complete(prompt, model=resolved, timeout_s=timeout_s, role=role)
            except LLMUnavailable as exc:
                _log.warning(
                    "provider %r is unusable (%s); retiring it and failing over", name, exc
                )
                self._retired.add(name)
                last = exc
            except LLMTimeout as exc:
                _log.warning("provider %r failed transiently (%s); trying the next one", name, exc)
                last = exc
        raise last or LLMUnavailable("no providers left in the chain")


def _single(provider: str) -> LLMClient:
    if provider == "fake":
        from .fake import FakeLLM

        return FakeLLM()
    if provider == "gemini":
        from .gemini import GeminiClient

        return GeminiClient()
    if provider == "groq":
        from .groq import GroqClient

        return GroqClient()
    if provider == "anthropic":
        from .anthropic import AnthropicClient

        return AnthropicClient()
    raise ValueError(
        f"unknown provider: {provider!r} (expected 'fake', 'gemini', 'groq' or 'anthropic')"
    )


def build_client(provider: str | None = None) -> LLMClient:
    """Provider selection is one env var; the fallback chain is a second one."""
    provider = (provider or settings.PROVIDER).lower()

    chain: list[tuple[str, LLMClient]] = []
    for name in [provider, *settings.FALLBACK_PROVIDERS]:
        if name == provider and chain:
            continue
        try:
            chain.append((name, _single(name)))
        except Exception as exc:  # noqa: BLE001 — a misconfigured fallback must not break startup
            if name == provider:
                raise
            _log.warning("fallback provider %r is not usable, skipping it: %s", name, exc)

    return chain[0][1] if len(chain) == 1 else FallbackClient(chain)
