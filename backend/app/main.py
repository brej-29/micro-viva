"""FastAPI app. Deliberately thin: routes translate HTTP to Engine calls and back.

No business logic lives here. If a route grows an `if` that decides something about the viva,
it belongs in policy.py instead.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from . import seed, settings, store
from .models import (
    AnswerRequest,
    AnswerResponse,
    Artifact,
    ExtractRequest,
    ExtractResponse,
    StartRequest,
    StartResponse,
    VivaResult,
)
from .orchestrator import Engine, SessionActive, SessionComplete, SessionNotFound

app = FastAPI(
    title="micro-viva",
    version="1.0.0",
    description="Artifact-grounded adaptive technical verification (Gurukul Code — VERIFY track).",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

engine = Engine()
seed.seed(engine.conn)

log = logging.getLogger("microviva")


def _preflight() -> dict[str, object]:
    """Ask the provider one trivial question at startup and remember what happened.

    Without this, a misconfigured deployment is indistinguishable from a working one: every LLM
    call fails, every role falls back to a template, and the viva still returns a plausible
    result. One cheap call at boot turns that into an obvious red flag in /api/health and a
    warning in the server log.
    """
    if settings.PROVIDER == "fake":
        return {"ok": True, "detail": "scripted provider — no network calls"}
    try:
        client = engine.client
        text = client.complete(
            'Reply with exactly: {"ok": true}',
            model=settings.MODEL_FAST, timeout_s=settings.LLM_TIMEOUT_S, role="analyzer",
        )
        return {"ok": bool(text and text.strip()), "detail": "provider reachable"}
    except Exception as exc:  # noqa: BLE001 — startup must never be fatal on a provider problem
        log.warning(
            "LLM provider preflight FAILED: %s\n"
            "  The app will still run, but every question will be a template and every answer "
            "will be ungradeable.\n"
            "  Set LLM_PROVIDER=fake in .env for a fully working offline demo.",
            exc,
        )
        return {"ok": False, "detail": str(exc)[:300]}


PROVIDER_STATUS = _preflight()


@app.get("/api/health")
def health() -> dict[str, object]:
    return {
        # "degraded" means the API is up but every LLM call will fall back to a template.
        # Reporting "ok" here would be exactly the silent failure this endpoint exists to catch.
        "status": "ok" if PROVIDER_STATUS["ok"] else "degraded",
        "provider": getattr(engine.client, "active", settings.PROVIDER),
        "provider_chain": getattr(engine.client, "names", [settings.PROVIDER]),
        "provider_ok": PROVIDER_STATUS["ok"],
        "provider_detail": PROVIDER_STATUS["detail"],
        "model_version": settings.model_version(),
        "artifacts": len(store.list_artifacts(engine.conn)),
    }


@app.get("/api/artifacts", response_model=list[Artifact])
def artifacts() -> list[Artifact]:
    return store.list_artifacts(engine.conn)


@app.post("/api/artifacts/extract", response_model=ExtractResponse)
def extract(req: ExtractRequest) -> ExtractResponse:
    """Turn a pasted CV or project write-up into candidate projects to be examined.

    Intake, not verification: the results are drafts the user confirms and edits. Nothing here
    decides anything about anybody.
    """
    from .llm.roles import extract_projects

    projects, degraded = extract_projects(engine.client, req.text)
    if degraded:
        note = "The extractor was unavailable, so nothing could be read out of that text."
    elif not projects:
        note = (
            "No projects with enough implementation detail to examine. A viva needs decisions and "
            "a stack, not a list of job titles — try describing one project directly instead."
        )
    else:
        note = ""
    return ExtractResponse(projects=projects, degraded=degraded, note=note)


@app.post("/api/artifacts/upload", response_model=ExtractResponse)
async def upload(file: UploadFile = File(...)) -> ExtractResponse:
    """Same intake as /extract, but the text arrives inside a file.

    Format handling lives in documents.py rather than here: which container the words came in is
    a file problem, and the extractor role should never have to know about it.
    """
    from .documents import UnsupportedDocument, extract_text
    from .llm.roles import extract_projects

    try:
        text = extract_text(file.filename or "", await file.read())
    except UnsupportedDocument as exc:
        # 422, not 500: the file is the problem and the message tells the user how to fix it.
        raise HTTPException(422, str(exc)) from None

    projects, degraded = extract_projects(engine.client, text)
    if degraded:
        note = "The extractor was unavailable, so nothing could be read out of that file."
    elif not projects:
        note = (
            "That file parsed, but no project in it had enough implementation detail to examine. "
            "A viva needs decisions and a stack, not a list of job titles."
        )
    else:
        note = ""
    return ExtractResponse(projects=projects, degraded=degraded, note=note)


@app.post("/api/viva/start", response_model=StartResponse)
def start(req: StartRequest) -> StartResponse:
    artifact = req.artifact
    if artifact is None:
        artifact = store.get_artifact(engine.conn, req.artifact_id or "")
        if artifact is None:
            raise HTTPException(404, f"unknown artifact_id: {req.artifact_id!r}")
    return engine.start(artifact)


@app.post("/api/viva/{session_id}/answer", response_model=AnswerResponse)
def answer(session_id: str, req: AnswerRequest) -> AnswerResponse:
    try:
        return engine.answer(session_id, req.answer)
    except SessionNotFound:
        raise HTTPException(404, f"unknown session: {session_id}") from None
    except SessionComplete:
        raise HTTPException(409, "this viva is already complete") from None


@app.get("/api/viva/{session_id}/result", response_model=VivaResult)
def result(session_id: str) -> VivaResult:
    try:
        return engine.result(session_id)
    except SessionNotFound:
        raise HTTPException(404, f"unknown session: {session_id}") from None
    except SessionActive:
        row = store.get_session(engine.conn, session_id)
        raise HTTPException(
            409,
            {
                "message": "viva still in progress",
                "questions_asked": row["questions_asked"] if row else 0,
            },
        ) from None
