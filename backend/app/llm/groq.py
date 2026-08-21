"""Groq adapter — OpenAI-compatible chat completions over plain httpx.

Written to prove the portability claim in the README rather than to assert it: adding a provider
is one file implementing `complete()`, plus one line in `build_client`. No SDK, because httpx is
already a dependency and the request is a single POST.

Groq is the useful third option here: a genuinely generous free tier and very low latency, which
matters when a viva makes two model calls per submitted answer.
"""

from __future__ import annotations

import httpx

from .. import settings
from .client import classify_http_error

ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"


class GroqClient:
    def __init__(self) -> None:
        if not settings.GROQ_API_KEY:
            raise RuntimeError("GROQ_API_KEY is not set (LLM_PROVIDER=groq)")
        self._key = settings.GROQ_API_KEY

    def complete(self, prompt: str, *, model: str, timeout_s: float, role: str) -> str:
        try:
            resp = httpx.post(
                ENDPOINT,
                headers={"Authorization": f"Bearer {self._key}"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    # The evaluator is a judge: it should be as close to deterministic as the
                    # provider allows. The wordsmith roles can breathe a little.
                    "temperature": 0.1 if role == "answer_evaluator" else 0.6,
                },
                timeout=timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise classify_http_error(None, f"request timed out: {exc}", role) from exc

        if resp.status_code != 200:
            raise classify_http_error(resp.status_code, resp.text, role)
        return resp.json()["choices"][0]["message"]["content"] or ""
