"""Gemini adapter. Raw text in, raw text out — parsing and validation stay in client.py (D2).

Only imported when LLM_PROVIDER=gemini, so the package is not a hard dependency for tests.
"""

from __future__ import annotations

from .. import settings
from .client import classify_http_error


class GeminiClient:
    def __init__(self) -> None:
        if not settings.GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Either add it to .env or run with LLM_PROVIDER=fake "
                "(everything except the real-model eval runner works offline)."
            )
        from google import genai

        self._genai = genai
        self._client = genai.Client(api_key=settings.GEMINI_API_KEY)

    def complete(self, prompt: str, *, model: str, timeout_s: float, role: str) -> str:
        from google.genai import errors, types

        try:
            resp = self._client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2 if role == "answer_evaluator" else 0.6,
                    http_options=types.HttpOptions(timeout=int(timeout_s * 1000)),
                ),
            )
        except errors.APIError as exc:
            status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            raise classify_http_error(status, str(exc), role) from exc
        return resp.text or ""

