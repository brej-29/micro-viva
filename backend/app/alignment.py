"""Evidence alignment — does the artifact support what the candidate just claimed?

The brief calls this "a central part of the challenge", and it is where the extract-vs-decide
split is easiest to get wrong. The split used here:

    the model  →  pulls discrete claims and their technical entities out of free text
    this file  →  decides whether the artifact supports them

Asking the model "is this claim supported?" would be a vibe check: non-reproducible, and it hands
the graded decision to the thing being graded. Instead the model does the language task it is
good at, and support is decided by a matching cascade that can be replayed, tested offline and
explained line by line.

The cascade (D6/R4):

    entity → 1. exact match against the artifact index      → direct   (method: exact)
             2. alias table  (postgres ≈ postgresql ≈ pg)   → direct   (method: alias)
             3. embedding similarity ≥ threshold [optional] → indirect (method: semantic + score)
             4. nothing matched                             → not_found → discrepancy

Two properties keep it honest:

  * Every match records which tier matched it and at what score, so "why did it accept that?"
    always has an answer.
  * A semantic-only match is reported as `indirect`, never `direct` — weaker evidence stays
    visible in the output instead of being laundered into a confident match.

And the framing matters as much as the mechanism: an unmatched entity produces `needs_review`,
not an accusation. A real candidate can legitimately mention something a one-paragraph artifact
summary omitted. The system flags it for a human; it does not call anyone a liar.

Pure module: no I/O, no LLM import. The optional semantic tier is injected as a callable, which
is what lets tiers 1-2 stay fully testable offline.
"""

from __future__ import annotations

import re
from typing import Callable, Iterable

from .models import (
    AlignmentLevel,
    AlignmentResult,
    Claim,
    MatchMethod,
    Support,
)

# Aliases exist because candidates and artifacts rarely spell things the same way. This is the
# boring, auditable 90% solution; the semantic tier covers the tail.
ALIASES: dict[str, str] = {
    "postgres": "postgresql", "psql": "postgresql", "pg": "postgresql",
    "mongo": "mongodb",
    "js": "javascript", "node": "nodejs", "node.js": "nodejs",
    "ts": "typescript",
    "k8s": "kubernetes",
    "gh actions": "github actions", "gha": "github actions",
    "json web token": "jwt", "json web tokens": "jwt",
    "restful": "rest", "rest api": "rest",
    "sql alchemy": "sqlalchemy",
    "react.js": "react", "reactjs": "react",
    "fast api": "fastapi",
    "amazon s3": "s3",
    "elastic": "elasticsearch", "es": "elasticsearch",
    "postgre": "postgresql",
}

_PUNCT = re.compile(r"[^a-z0-9+#. ]+")

# --------------------------------------------------------------------------------------
# Entity gating — added after the first real-model evaluation run.
#
# The fake provider extracted only technology names, so this was not needed offline. A real
# model, asked for "every technology, service or protocol named", also returns `endpoint`,
# `middleware`, `rows`, `user`, `401` and `12ms`. None of those are in an artifact's entity
# index, so every one became a discrepancy — and a completely truthful candidate came out of
# scenario A with 32 flagged claims and a `needs_review`.
#
# That is the worst failure this product can have: it accuses honest people. The fix belongs in
# code rather than in the prompt alone, for the same reason as everything else here — a prompt
# is a request, and this decision has to hold even when the model ignores it.
#
# The trade-off is deliberate: this filter biases hard toward PRECISION. Missing a fabricated
# claim is recoverable — a human reviewer may still catch it. Falsely flagging a real one is
# not. A proper fix is a technology gazetteer or an entity linker; this is the honest 90%.
# --------------------------------------------------------------------------------------

# Generic technical vocabulary that is not a product, service or protocol. Anything here is
# ordinary engineering language, not a claim about what was built.
_GENERIC_TERMS = {
    "api", "apis", "rest api", "endpoint", "endpoints", "route", "routes", "router", "routers",
    "middleware", "dependency", "dependencies", "framework", "library", "package", "module",
    "backend", "frontend", "client", "server", "service", "services", "application", "app",
    "database", "db", "table", "tables", "row", "rows", "column", "columns", "schema", "index",
    "indexes", "query", "queries", "transaction", "transactions", "migration", "migrations",
    "foreign key", "primary key", "composite index", "connection pool", "orm",
    "user", "users", "request", "requests", "response", "responses", "session", "sessions",
    "token", "tokens", "access token", "refresh token", "refresh tokens", "expired token",
    "authentication", "authorization", "auth", "login", "logout", "password",
    "cache", "caching", "batch", "job", "jobs", "worker", "workers", "queue", "pipeline",
    "container", "containers", "image", "deployment", "environment", "config", "configuration",
    "cpu", "memory", "ram", "disk", "network", "latency", "throughput", "load",
    "test", "tests", "logging", "monitoring", "error", "errors", "exception",
    "decode", "encode", "hash", "encryption", "validation", "serialization",
    "cluster", "clusters", "clustering", "cluster assignments", "embedding", "embeddings",
    "model", "models", "training", "inference", "dataset", "data", "code", "file", "files",
    "function", "class", "method", "variable", "loop", "algorithm", "logic", "state",
    "health check", "summary table", "seed data", "nightly batch", "nightly run",
    "on delete restrict", "on delete cascade", "gateway", "protocol", "endpoint url",
    "http", "https", "status code", "response code", "header", "headers", "payload", "body",
    "get", "post", "put", "patch", "delete", "url", "uri", "json", "xml", "csv",
    # SQL and ops verbs. Uppercase by convention, which defeats the proper-noun shape test —
    # "EXPLAIN" was reported as an unsupported claim against a project that uses a database.
    "explain", "explain analyze", "select", "insert", "update", "join", "inner join",
    "left join", "group by", "order by", "where", "having", "limit", "offset", "vacuum",
    "sequential scan", "index scan", "index range scan", "query plan", "execution plan",
    "primary", "replica", "shard", "partition", "rollback", "commit", "deadlock",
    # Provenance and process vocabulary — describes how the work was done, not what it uses.
    "ai", "ai-generated", "ai generated", "ai-assisted", "ai assisted", "llm", "chatgpt prompt",
    "code review", "refactor", "refactoring", "unit test", "integration test", "ci", "cd",
}

# Numbers, durations, status codes, sizes: never a technology.
_MEASUREMENT = re.compile(
    r"^\d+(\.\d+)?\s*(ms|s|sec|secs|seconds|m|min|mins|h|hr|hrs|kb|mb|gb|tb|%|x)?$"
)

# Common technologies that are conventionally written lowercase, so the proper-noun shape test
# below would miss them. Short by design — it is a safety net, not a gazetteer.
_LOWERCASE_TECH = {
    "nginx", "redis", "kafka", "postgresql", "mysql", "sqlite", "mongodb", "docker",
    "kubernetes", "django", "flask", "fastapi", "express", "react", "vue", "angular",
    "celery", "rabbitmq", "elasticsearch", "graphql", "grpc", "jwt", "oauth", "s3",
    "airflow", "pandas", "numpy", "pytorch", "tensorflow", "sqlalchemy", "pydantic",
}

MAX_ENTITY_WORDS = 3


def looks_like_named_technology(entity: str) -> bool:
    """Would a human read this as the NAME of a technology, rather than a description of work?

    Applied only when deciding whether an unmatched entity becomes a discrepancy. Matching itself
    is unaffected: if a term is in the artifact index it matches regardless of how it is written.
    This gate exists purely to stop ordinary engineering vocabulary from being reported as an
    unsupported claim.

    The shape test does most of the work. Named technologies carry proper-noun capitalisation —
    Kafka, MongoDB, gRPC, HDBSCAN, PostgreSQL — while descriptions of work do not: "monthly
    aggregate", "protected routers", "rotation column", "incremental assignment step".
    """
    e = entity.strip()
    if len(e) < 2:
        return False
    if "_" in e:
        # user_id, created_at: a code identifier, not a product.
        return False
    term = normalise(e)
    if _MEASUREMENT.match(term):
        return False
    if any(w.isdigit() for w in term.split()):
        # "HTTP 401", "500 error", "port 5432" — a status code or a number with a label, not the
        # name of a technology. Found in a live session, where "HTTP 401" was reported as an
        # unsupported claim about a project that obviously returns 401s.
        # Deliberately also rejects "HTTP/2": precision matters more here than catching a
        # protocol version nobody fabricates.
        return False
    if len(term.split()) > MAX_ENTITY_WORDS:
        return False
    if term in _GENERIC_TERMS:
        # Catches capitalised generics too: "API", "CPU", "Transactions", "ON DELETE RESTRICT".
        return False
    if term in _LOWERCASE_TECH:
        return True
    return e[0].isupper() or any(ch.isupper() for ch in e[1:])


def normalise(term: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace, then resolve through the alias table."""
    t = _PUNCT.sub(" ", term.strip().lower())
    t = re.sub(r"\s+", " ", t).strip()
    return ALIASES.get(t, t)


def build_index(*sources: Iterable[str]) -> set[str]:
    """The set of things the artifact is known to contain.

    Built from the artifact's declared skills, the entities the analyzer extracted from its
    description, and individual words of multi-word entries so "GitHub Actions" also indexes
    "actions".
    """
    index: set[str] = set()
    for source in sources:
        for raw in source:
            if not raw:
                continue
            term = normalise(raw)
            if not term:
                continue
            index.add(term)
            for word in term.split():
                if len(word) > 2:
                    index.add(ALIASES.get(word, word))
    return index


SemanticMatcher = Callable[[str, set[str]], tuple[str, float] | None]
"""(entity, index) -> (matched_term, score) or None. Injected; see llm/semantic.py."""


def strip_generic_words(term: str) -> str:
    """Reduce a compound like "FastAPI endpoint" to its actual subject, "fastapi".

    A real evaluator returns compounds — "FastAPI endpoint", "Redis cache", "PostgreSQL index".
    Matching the whole phrase against the index fails (the artifact says "FastAPI", not "FastAPI
    endpoint"), and the phrase then gets reported as an unsupported claim about a technology the
    artifact plainly contains. Dropping the generic half fixes it without loosening anything:
    what remains still has to match the index on its own.
    """
    words = [w for w in term.split() if w not in _GENERIC_TERMS]
    return " ".join(words)


def match_entity(
    entity: str,
    index: set[str],
    semantic: SemanticMatcher | None = None,
) -> tuple[MatchMethod, str | None, float | None]:
    """Run one entity through the cascade. Returns (method, matched_term, score)."""
    raw = normalise(entity)
    if not raw:
        return MatchMethod.NONE, None, None

    # "FastAPI endpoint" is a claim about FastAPI, which the artifact may well contain.
    core = ALIASES.get(strip_generic_words(raw), strip_generic_words(raw))
    if core and core != raw and core in index:
        return MatchMethod.ALIAS, core, 1.0

    if raw in index:
        return MatchMethod.EXACT, raw, 1.0

    # Tier 2: the alias table already ran inside normalise(), so this catches the reverse
    # direction — the artifact says "postgres", the candidate says "postgresql".
    for term in index:
        if ALIASES.get(term, term) == raw or ALIASES.get(raw, raw) == term:
            return MatchMethod.ALIAS, term, 1.0

    if semantic is not None:
        hit = semantic(raw, index)
        if hit is not None:
            return MatchMethod.SEMANTIC, hit[0], hit[1]

    return MatchMethod.NONE, None, None


def resolve_claim(claim: Claim, index: set[str], semantic: SemanticMatcher | None = None) -> Claim:
    """Decide support for one claim. Returns a new Claim; the input is not mutated."""
    matched, unmatched, methods, scores = [], [], [], []

    ignored: list[str] = []

    for entity in claim.entities:
        method, term, score = match_entity(entity, index, semantic)
        if method is MatchMethod.NONE:
            # Not in the artifact. Only report it if it is actually the name of something —
            # otherwise it is ordinary engineering vocabulary and proves nothing either way.
            (unmatched if looks_like_named_technology(entity) else ignored).append(entity)
        else:
            matched.append(entity)
            methods.append(method)
            if score is not None:
                scores.append(score)

    if not matched and not unmatched:
        # A claim naming no checkable technology cannot be checked against an entity index. Treating that
        # as "not found" would flag every piece of ordinary reasoning as a discrepancy, so it is
        # explicitly indirect — present but unverifiable by this mechanism.
        method, support = MatchMethod.NONE, Support.INDIRECT
    elif unmatched and not matched:
        method, support = MatchMethod.NONE, Support.NOT_FOUND
    elif MatchMethod.SEMANTIC in methods and MatchMethod.EXACT not in methods \
            and MatchMethod.ALIAS not in methods:
        method, support = MatchMethod.SEMANTIC, Support.INDIRECT
    elif unmatched:
        # Partially supported: some of what they described is in the artifact, some is not.
        method, support = MatchMethod.EXACT, Support.INDIRECT
    else:
        method = MatchMethod.ALIAS if MatchMethod.ALIAS in methods else MatchMethod.EXACT
        support = Support.DIRECT

    return claim.model_copy(update={
        "artifact_support": support,
        "match_method": method,
        "match_score": min(scores) if scores else None,
        "matched_entities": matched,
        "unmatched_entities": unmatched,
    })


def align(
    claims: list[Claim],
    index: set[str],
    semantic: SemanticMatcher | None = None,
) -> tuple[list[Claim], AlignmentResult]:
    """Resolve every claim and summarise the answer's alignment with the artifact."""
    resolved = [resolve_claim(c, index, semantic) for c in claims]

    matched = sorted({e for c in resolved for e in c.matched_entities})
    discrepancies = sorted({e for c in resolved for e in c.unmatched_entities})

    checkable = [c for c in resolved if c.matched_entities or c.unmatched_entities]
    if not checkable:
        # Nothing verifiable was said. That is not high alignment — it is no evidence either way,
        # and inflating it to "high" would manufacture the certainty the brief warns against.
        level = AlignmentLevel.MEDIUM
    else:
        direct = sum(1 for c in checkable if c.artifact_support is Support.DIRECT)
        missing = sum(1 for c in checkable if c.artifact_support is Support.NOT_FOUND)
        ratio = direct / len(checkable)
        if missing:
            level = AlignmentLevel.LOW
        elif ratio >= 0.6:
            level = AlignmentLevel.HIGH
        else:
            level = AlignmentLevel.MEDIUM

    return resolved, AlignmentResult(
        level=level,
        matched=matched,
        discrepancies=discrepancies,
        needs_review=bool(discrepancies),
    )
