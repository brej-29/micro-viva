"""Anthropic adapter — the Messages API over plain httpx.

The production answer for the evaluator role (see README): judging a nuanced technical answer
against a rubric is the one job in this system where model quality changes the output that
matters, and the cost is trivial next to the consequence of a wrong verification.

Note for the reliability story: this provider frequently wraps JSON in markdown fences even when
told not to. `client.extract_json` handles it — which is a real example of why prompt-and-parse
(D2) needs its own parsing layer rather than trusting the model to obey.
"""

from __future__ import annotations

import httpx

from .. import settings
from .client import classify_http_error

ENDPOINT = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"


class AnthropicClient:
    def __init__(self) -> None:
        if not settings.ANTHROPIC_API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY is not set (LLM_PROVIDER=anthropic)")
        self._key = settings.ANTHROPIC_API_KEY

    # Newer models reject `temperature` outright rather than ignoring it. Remembered per model
    # so the discovery costs one request, not one per call.
    _no_temperature: set[str] = set()

    def _post(self, prompt: str, *, model: str, timeout_s: float, role: str,
              with_temperature: bool) -> httpx.Response:
        body: dict = {
            "model": model,
            "max_tokens": 2048,
            "messages": [{"role": "user", "content": prompt}],
        }
        if with_temperature:
            # A judge should be as close to deterministic as the provider allows; the wordsmith
            # roles can breathe a little.
            body["temperature"] = 0.1 if role == "answer_evaluator" else 0.6
        return httpx.post(
            ENDPOINT,
            headers={
                "x-api-key": self._key,
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            },
            json=body,
            timeout=timeout_s,
        )

    def complete(self, prompt: str, *, model: str, timeout_s: float, role: str) -> str:
        try:
            resp = self._post(prompt, model=model, timeout_s=timeout_s, role=role,
                              with_temperature=model not in self._no_temperature)

            # Discovered the hard way: claude-sonnet-5 returns 400 "`temperature` is deprecated
            # for this model". Degrading the whole turn over a parameter we do not need would be
            # a self-inflicted outage, so drop it and retry.
            if resp.status_code == 400 and "temperature" in resp.text:
                self._no_temperature.add(model)
                resp = self._post(prompt, model=model, timeout_s=timeout_s, role=role,
                                  with_temperature=False)
        except httpx.TimeoutException as exc:
            raise classify_http_error(None, f"request timed out: {exc}", role) from exc

        if resp.status_code != 200:
            raise classify_http_error(resp.status_code, resp.text, role)

        blocks = resp.json().get("content", [])
        return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
