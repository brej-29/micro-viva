"""Environment-driven config. One place so the routing table and the version stamps are visible."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[2]


def _f(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def _i(name: str, default: int) -> int:
    return int(os.getenv(name, default))


def _b(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes")


PROVIDER = os.getenv("LLM_PROVIDER", "fake").strip().lower()

# Ordered fallback chain, e.g. LLM_PROVIDER_FALLBACK=anthropic,groq
# Empty by default: falling back silently is only acceptable when it was asked for.
FALLBACK_PROVIDERS = [
    p.strip().lower()
    for p in os.getenv("LLM_PROVIDER_FALLBACK", "").split(",")
    if p.strip()
]

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()

# Sensible defaults per provider so switching LLM_PROVIDER is genuinely one line. MODEL_FAST /
# MODEL_STRONG still override, but they are provider-specific — set them only if you mean to
# pin a particular model, and remember to change them when you change provider.
_DEFAULT_MODELS: dict[str, tuple[str, str]] = {
    "gemini": ("gemini-2.5-flash", "gemini-2.5-pro"),
    "groq": ("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
    "anthropic": ("claude-haiku-4-5-20251001", "claude-sonnet-5"),
    "fake": ("fake-fast", "fake-strong"),
}
_fast_default, _strong_default = _DEFAULT_MODELS.get(PROVIDER, _DEFAULT_MODELS["fake"])

MODEL_FAST = os.getenv("MODEL_FAST", "").strip() or _fast_default
MODEL_STRONG = os.getenv("MODEL_STRONG", "").strip() or _strong_default

# Per-role model routing (D21/R5). Same provider, different tiers: one key, no extra setup.
# Wording a question is a cheap language task; judging an answer is the one that needs the
# stronger model. Cross-provider routing is a config change from here — see README.
ROLE_MODELS = {
    # Extraction is a long-context reading task, not a judgement call: the fast tier is fine.
    "extractor": MODEL_FAST,
    "analyzer": MODEL_FAST,
    "question_generator": MODEL_FAST,
    "answer_evaluator": MODEL_STRONG,
    "reporter": MODEL_FAST,
}

LLM_TIMEOUT_S = _f("LLM_TIMEOUT_S", 20.0)
LLM_MAX_REPAIR_RETRIES = _i("LLM_MAX_REPAIR_RETRIES", 1)
# Separate from repair retries. A malformed response and an overloaded provider are different
# problems: one is fixed by re-prompting, the other only by waiting.
LLM_MAX_TRANSIENT_RETRIES = _i("LLM_MAX_TRANSIENT_RETRIES", 2)
LLM_RETRY_BACKOFF_S = _f("LLM_RETRY_BACKOFF_S", 0.6)

MIN_QUESTIONS = _i("MIN_QUESTIONS", 3)
MAX_QUESTIONS = _i("MAX_QUESTIONS", 5)
CONFIDENCE_EARLY_STOP = _f("CONFIDENCE_EARLY_STOP", 0.85)

# Evidence alignment cascade tier 3 (D6/R4). Off by default; tiers 1-2 always run.
ALIGNMENT_SEMANTIC = _b("ALIGNMENT_SEMANTIC", False)
ALIGNMENT_SEMANTIC_THRESHOLD = _f("ALIGNMENT_SEMANTIC_THRESHOLD", 0.72)
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")

DB_PATH = ROOT / os.getenv("DB_PATH", "data/microviva.sqlite")


def models_for(provider: str) -> tuple[str, str]:
    """The (fast, strong) pair for a provider. MODEL_FAST/MODEL_STRONG override the ACTIVE
    provider only — they are provider-specific ids, so applying them to a fallback would ask
    Anthropic for a Gemini model."""
    if provider == PROVIDER:
        return MODEL_FAST, MODEL_STRONG
    return _DEFAULT_MODELS.get(provider, _DEFAULT_MODELS["fake"])


def model_version() -> str:
    """Stamped into every stored result. The brief lists model version as part of the record."""
    if PROVIDER == "fake":
        return "fake/scripted"
    chain = "+".join([PROVIDER, *FALLBACK_PROVIDERS])
    return f"{chain}:fast={MODEL_FAST},strong={MODEL_STRONG}"
