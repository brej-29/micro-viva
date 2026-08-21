"""Seeded artifacts (D9/D20).

Four presets so a reviewer reaches a working viva without inventing a project first. Chosen to
cover the interesting cases rather than to flatter the engine:

  expense_tracker   rich, from the brief's own example — the happy path
  data_pipeline     rich, different domain, to show the questions are not hardcoded to one stack
  ai_built_dashboard declared `ai_generated` — exercises the AI-provenance path (D16)
  thin_portfolio    deliberately too thin to question — the engine should refuse, not improvise

The last one matters most. A demo set where everything works is a demo set that proves nothing.
"""

from __future__ import annotations

from .models import AIUsageMode, Artifact

ARTIFACTS: list[Artifact] = [
    Artifact(
        id="expense_tracker",
        title="Expense Tracker API",
        description=(
            "Built an expense tracking application using FastAPI and PostgreSQL. Implemented JWT "
            "authentication with refresh tokens, CRUD APIs for transactions and categories, and a "
            "React frontend with a monthly summary view. Transactions are linked to categories "
            "with a foreign key, and I added an index on (user_id, created_at) after noticing the "
            "monthly summary query was doing a sequential scan. Dockerised the application with "
            "docker-compose and deployed it to a small VPS behind nginx."
        ),
        skills=["Python", "FastAPI", "PostgreSQL", "React", "Docker", "JWT"],
        repository_url="https://github.com/example/expense-tracker",
        files=["app/main.py", "app/auth.py", "app/models.py", "docker-compose.yml", "web/src/App.tsx"],
        ai_usage_mode=AIUsageMode.ASSISTED,
    ),
    Artifact(
        id="data_pipeline",
        title="Retail Sales ETL Pipeline",
        description=(
            "Built a nightly ETL pipeline that ingests point-of-sale CSV exports from 40 stores, "
            "validates and deduplicates them, and loads them into a star schema in PostgreSQL for "
            "reporting. Orchestrated with Airflow; each store is a separate task so one bad file "
            "does not fail the whole run. Wrote pandas transformations for currency normalisation "
            "and late-arriving records, and added Great Expectations checks on row counts and null "
            "rates. Failed batches are quarantined to S3 for manual review rather than dropped."
        ),
        skills=["Python", "pandas", "Airflow", "PostgreSQL", "S3", "SQL"],
        repository_url="https://github.com/example/retail-etl",
        files=["dags/nightly_load.py", "transforms/normalise.py", "tests/test_transforms.py"],
        ai_usage_mode=AIUsageMode.UNSPECIFIED,
    ),
    Artifact(
        id="ai_built_dashboard",
        title="Support Ticket Analytics Dashboard",
        description=(
            "A dashboard that clusters incoming support tickets by topic and tracks resolution "
            "time per cluster. Backend is FastAPI serving aggregate endpoints; embeddings are "
            "generated with sentence-transformers and clustered with HDBSCAN, with results cached "
            "in Redis because re-clustering on every request took around eight seconds. Frontend "
            "is React with Recharts. Most of the code was generated with an AI assistant and then "
            "reworked — the original clustering step recomputed embeddings on every request, which "
            "I replaced with a nightly batch job."
        ),
        skills=["Python", "FastAPI", "Redis", "React", "Machine Learning"],
        repository_url="https://github.com/example/ticket-analytics",
        files=["api/main.py", "api/clustering.py", "web/src/Dashboard.tsx"],
        ai_usage_mode=AIUsageMode.GENERATED,
    ),
    Artifact(
        id="thin_portfolio",
        title="Portfolio Website",
        description="A personal portfolio website. Built with modern web technologies.",
        skills=["HTML", "CSS"],
        repository_url=None,
        files=[],
        ai_usage_mode=AIUsageMode.UNSPECIFIED,
    ),
]


def seed(conn) -> int:
    from . import store

    for artifact in ARTIFACTS:
        store.upsert_artifact(conn, artifact)
    return len(ARTIFACTS)
