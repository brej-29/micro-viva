"""Scripted provider — tier 1 of the evaluation strategy (D13).

Everything in this system is verifiable with no API key, no network and no cost, because the
whole engine runs against this adapter. Two modes:

* **Scripted** — push exact raw strings per role. This is how the mandated failure tests work:
  malformed JSON and timeouts are things you cannot reliably provoke from a real provider.
* **Heuristic** — when nothing is scripted, produce a plausible, *content-aware* response. This
  matters: it means the end-to-end API test exercises real adaptive branching (a specific answer
  escalates, a vague one triggers a clarification) rather than replaying a fixed script.

The heuristics here are deliberately crude. They are a test double, not a model.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict

from .client import LLMTimeout

# Small vocabulary the fake uses to pretend it can spot technical entities.
_VOCAB = [
    "python", "fastapi", "flask", "django", "postgresql", "postgres", "mysql", "sqlite",
    "mongodb", "redis", "kafka", "rabbitmq", "docker", "kubernetes", "react", "vue", "angular",
    "typescript", "javascript", "jwt", "oauth", "celery", "nginx", "graphql", "rest", "s3",
    "aws", "gcp", "azure", "pytest", "sqlalchemy", "pydantic", "websocket", "grpc", "elasticsearch",
    # The JVM and a few other common stacks. Absent at first, which meant the double judged a
    # perfectly rich Spring Boot artifact too thin to examine — a limitation of the stand-in,
    # not of the engine.
    "java", "spring", "spring boot", "junit", "maven", "gradle", "hibernate", "kotlin",
    "airflow", "pandas", "numpy", "sentence-transformers", "hdbscan", "recharts", "nextjs",
]

_WEAK_MARKERS = (
    "i don't know", "i dont know", "not sure", "i think", "maybe", "best practices",
    "it just works", "standard stuff", "the usual", "can't remember", "cannot remember",
)

# Crude proxies for "this answer contains real engineering specifics". Two families: concrete
# implementation nouns, and comparative phrasing, which is what distinguishes someone explaining
# a decision from someone describing a feature. Kept general on purpose — tuning these per
# scenario would make the eval harness measure the double instead of the engine.
_SPECIFIC_MARKERS = (
    "because", "middleware", "index", "transaction", "migration", "foreign key", "cascade",
    "expire", "refresh", "connection pool", "n+1", "race condition", "idempotent", "rollback",
    "cache", "invalidat", "batch", "queue", "retry", "timeout", "partition", "replica",
    "schema", "latency", "throughput", "sequential scan", "composite",
    "rather than", "instead of", "trade-off", "tradeoff", "falls back", "fall back",
)


def _entities(text: str) -> list[str]:
    low = text.lower()
    return sorted({v for v in _VOCAB if re.search(rf"\b{re.escape(v)}\b", low)})


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if len(s.strip()) > 12]


class FakeLLM:
    """Deterministic stand-in for a provider.

    >>> f = FakeLLM()
    >>> f.script("answer_evaluator", '{"bad json')      # doctest: +ELLIPSIS
    <...FakeLLM...>
    """

    def __init__(self, *, timeout_roles: set[str] | None = None) -> None:
        self._scripts: dict[str, list[str]] = defaultdict(list)
        self._timeout_roles = timeout_roles or set()
        self.calls: list[tuple[str, str]] = []  # (role, prompt) — assertable in tests

    # ------------------------------------------------------------------ scripting API

    def script(self, role: str, *responses: str) -> "FakeLLM":
        """Queue raw responses for a role. Returned in order, then heuristics take over."""
        self._scripts[role].extend(responses)
        return self

    def time_out(self, *roles: str) -> "FakeLLM":
        self._timeout_roles.update(roles)
        return self

    # ------------------------------------------------------------------ LLMClient

    def complete(self, prompt: str, *, model: str, timeout_s: float, role: str) -> str:
        self.calls.append((role, prompt))
        if role in self._timeout_roles:
            raise LLMTimeout(f"fake timeout for role={role} after {timeout_s}s")
        if self._scripts[role]:
            return self._scripts[role].pop(0)
        return self._heuristic(role, prompt)

    # ------------------------------------------------------------------ heuristics

    def _heuristic(self, role: str, prompt: str) -> str:
        handler = {
            "analyzer": self._analyze,
            "question_generator": self._generate,
            "answer_evaluator": self._evaluate,
            "reporter": self._report,
        }.get(role)
        if handler is None:
            return json.dumps({"error": f"no fake handler for role {role}"})
        return json.dumps(handler(prompt))

    def _analyze(self, prompt: str) -> dict:
        ents = _entities(prompt)
        # Map detected entities onto coarse areas, mirroring what a real analyzer would return.
        buckets = {
            "API Architecture": {"fastapi", "flask", "django", "rest", "graphql", "grpc",
                                "spring", "spring boot", "java"},
            "Authentication": {"jwt", "oauth"},
            "Database": {"postgresql", "postgres", "mysql", "sqlite", "mongodb", "sqlalchemy",
                         "hibernate"},
            "Frontend": {"react", "vue", "angular", "typescript", "javascript"},
            "Deployment": {"docker", "kubernetes", "nginx", "aws", "gcp", "azure", "s3"},
            "Caching & Messaging": {"redis", "kafka", "rabbitmq", "celery"},
        }
        areas = [
            {
                "name": name,
                "skills": sorted(hits),
                "evidence_in_artifact": sorted(hits),
                "testability": "high" if len(hits) > 1 else "medium",
            }
            for name, members in buckets.items()
            if (hits := members & set(ents))
        ]
        if not areas:
            areas = [{
                "name": "General Implementation",
                "skills": [],
                "evidence_in_artifact": [],
                "testability": "low",
            }]
        # Thin artifacts must be detectable — this is what triggers scenario E (brief §16).
        body = prompt.split("ARTIFACT", 1)[-1]
        sufficiency = min(1.0, round(len(ents) / 6.0, 2)) if len(body) > 200 else 0.2
        return {
            "areas": areas,
            "detail_sufficiency": sufficiency,
            "testable_claims": _sentences(body)[:5],
            "entities": ents,
        }

    def _generate(self, prompt: str) -> dict:
        topic = self._field(prompt, "TOPIC") or "Implementation"
        difficulty = int(self._field(prompt, "DIFFICULTY") or 2)
        mode = self._field(prompt, "MODE") or "PIVOT"
        anchor = self._field(prompt, "ANCHOR")
        stem = {
            "PROBE": f'You said "{anchor}". Walk me through exactly how that works in your code.',
            "ESCALATE": f"In {topic}, what breaks first if load increases tenfold, and why?",
            "CLARIFY": f"Let's take a step back — in your own words, what does {topic} do here?",
            "PIVOT": f"Tell me about {topic} in this project. What did you build and why that way?",
            "CHALLENGE": f'You mentioned "{anchor}", which I could not find in the artifact. '
                         f"Where does it live in your project?",
        }.get(mode, f"Tell me about {topic}.")
        return {
            "text": stem,
            "topic": topic,
            "difficulty": difficulty,
            "targets_skill": topic,
            "rationale": f"fake:{mode}@L{difficulty}",
        }

    def _evaluate(self, prompt: str) -> dict:
        m = re.search(r"<<<CANDIDATE_ANSWER\n(.*?)\nCANDIDATE_ANSWER>>>", prompt, re.DOTALL)
        answer = (m.group(1) if m else prompt.split("CANDIDATE ANSWER", 1)[-1]).strip()
        low = answer.lower()
        words = len(answer.split())

        if words < 3 or any(m in low for m in ("i don't know", "i dont know", "no idea")):
            return {
                "answer_quality": 0.0, "understanding": "weak", "reasoning_quality": "weak",
                "claims": [], "vague_spans": [], "key_span": None,
                "follow_up_required": False, "no_answer": True,
            }

        specifics = sum(1 for m in _SPECIFIC_MARKERS if m in low)
        vagueness = sum(1 for m in _WEAK_MARKERS if m in low)
        ents = _entities(answer)

        quality = 0.25 + 0.10 * specifics + 0.05 * len(ents) + min(words, 80) / 400
        quality = round(max(0.0, min(1.0, quality - 0.18 * vagueness)), 2)

        band = "strong" if quality >= 0.66 else "partial" if quality >= 0.4 else "weak"
        sents = _sentences(answer)
        return {
            "answer_quality": quality,
            "understanding": band,
            "reasoning_quality": "strong" if specifics >= 2 else band,
            # artifact_support is intentionally omitted: alignment.py decides it, not the model.
            "claims": [{"text": s, "entities": _entities(s)} for s in sents[:4]] or
                      [{"text": answer[:200], "entities": ents}],
            "vague_spans": [m for m in _WEAK_MARKERS if m in low],
            "key_span": sents[0][:120] if sents else answer[:120],
            "follow_up_required": band != "strong",
            "no_answer": False,
        }

    def _report(self, prompt: str) -> dict:
        return {
            "explanation": "Scripted summary produced by the fake provider for offline testing.",
            "areas_needing_evidence": [],
        }

    @staticmethod
    def _field(prompt: str, key: str) -> str | None:
        m = re.search(rf"^{key}:\s*(.+)$", prompt, re.MULTILINE)
        return m.group(1).strip() if m else None
