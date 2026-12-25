"""HTTP. Each route parses a request, calls the service and returns what it says."""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import Settings
from .ingest import ImportProblem
from .languages import LANGUAGES
from .questions import NotEnoughCode
from .service import Busy, Forbidden, NotFound, Service
from .store import Conflict
from .viva import MAX_WRITTEN, OutOfStep

log = logging.getLogger("microviva")

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    # Viva and results links work like passwords, so they must never travel in a Referer.
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
}


class Limiter:
    """A sliding window per visitor, in memory. Enough for one process; see docs/deploy.md."""

    def __init__(self, clock=time.monotonic) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._clock = clock

    def allow(self, who: str, what: str, limit: int, window_s: float = 3600) -> bool:
        now = self._clock()
        with self._lock:
            if len(self._hits) > 10_000:
                self._hits = defaultdict(
                    deque, {k: d for k, d in self._hits.items() if d and now - d[-1] < window_s}
                )
            hits = self._hits[(who, what)]
            while hits and now - hits[0] >= window_s:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True


# ------------------------------------------------------------------------------ requests


class GitHubImport(BaseModel):
    url: str = Field(min_length=3, max_length=400)


Questions = Annotated[int, Field(ge=6, le=20)]
Seconds = Annotated[int, Field(ge=0, le=600)]


class StartViva(BaseModel):
    snapshot_id: str = Field(max_length=64)
    questions: Questions = 10
    seconds: Seconds = 0


class Answer(BaseModel):
    number: int = Field(ge=1, le=100)
    choice: int | None = Field(default=None, ge=0, le=10_000_000)


class WrittenAnswer(BaseModel):
    text: str | None = Field(default=None, max_length=MAX_WRITTEN)


class CreateExam(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    snapshot_id: str | None = Field(default=None, max_length=64)
    questions: Questions = 12
    seconds: Seconds = 120
    written: bool = True
    show_report: bool = False

    @field_validator("title")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Give the exam a title.")
        return v


class JoinExam(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    snapshot_id: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Enter your name.")
        return v


# -------------------------------------------------------------------------------- routes


def service(request: Request) -> Service:
    return request.app.state.service


Svc = Annotated[Service, Depends(service)]
Key = Annotated[str, Header(alias="X-Exam-Key", max_length=100)]


def limited(what: str, per_hour: int | None = None):
    def check(request: Request) -> None:
        state = request.app.state
        limit = per_hour or state.service.settings.imports_per_hour
        who = request.client.host if request.client else "unknown"
        if not state.limiter.allow(who, what, limit):
            raise HTTPException(429, "You have done that many times in the last hour. Try later.")

    return Depends(check)


api = APIRouter(prefix="/api")


@api.head("/health", include_in_schema=False)
@api.get("/health")
def health(svc: Svc) -> dict[str, str]:
    svc.snapshot(svc.sample_id)  # proves the database answers
    return {"status": "ok", "version": __version__}


@api.get("/about")
def about(svc: Svc) -> dict[str, Any]:
    return {
        "version": __version__,
        "sample": svc.snapshot(svc.sample_id),
        "languages": [lang.name for lang in LANGUAGES if lang.name != "tsx"],
        "retention_days": svc.settings.retention_days,
        "comments_on_written": svc.commenter.enabled,
        "max_archive_mb": svc.settings.max_archive_mb,
    }


@api.post("/imports/github", dependencies=[limited("import")])
def import_github(body: GitHubImport, svc: Svc) -> dict[str, Any]:
    return svc.import_github(body.url)


@api.post("/imports/zip", dependencies=[limited("import")])
def import_zip(svc: Svc, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    cap = svc.settings.max_archive_mb * 1024 * 1024
    data = file.file.read(cap + 1)
    if len(data) > cap:
        raise ImportProblem(
            f"That zip is over {svc.settings.max_archive_mb} MB. Leave out folders such as "
            "node_modules and .git and try again."
        )
    return svc.import_zip(data, file.filename or "project.zip")


@api.get("/snapshots/{id}")
def snapshot(id: str, svc: Svc) -> dict[str, Any]:
    return svc.snapshot(id)


@api.post("/vivas", status_code=201, dependencies=[limited("viva", 120)])
def start(body: StartViva, svc: Svc) -> dict[str, str]:
    return {"id": svc.start_practice(body.snapshot_id, limit=body.questions, seconds=body.seconds)}


@api.get("/vivas/{id}")
def viva(id: str, svc: Svc) -> dict[str, Any]:
    return svc.viva(id)


@api.post("/vivas/{id}/next")
def next_question(id: str, svc: Svc) -> dict[str, Any]:
    return svc.next(id)


@api.post("/vivas/{id}/answer")
def answer(id: str, body: Answer, svc: Svc) -> dict[str, Any]:
    return svc.answer(id, body.number, body.choice)


@api.post("/vivas/{id}/written")
def written(id: str, body: WrittenAnswer, svc: Svc) -> dict[str, Any]:
    return svc.write(id, body.text)


@api.get("/vivas/{id}/report")
def report(id: str, svc: Svc) -> dict[str, Any]:
    return svc.report(id)


@api.delete("/vivas/{id}", status_code=204)
def delete_viva(id: str, svc: Svc) -> None:
    svc.delete_viva(id)


@api.post("/exams", status_code=201, dependencies=[limited("exam", 30)])
def create_exam(body: CreateExam, svc: Svc) -> dict[str, str]:
    return svc.create_exam(
        title=body.title,
        snapshot_id=body.snapshot_id,
        limit=body.questions,
        seconds=body.seconds,
        written=body.written,
        show_report=body.show_report,
    )


@api.get("/exams/{code}")
def exam(code: str, svc: Svc) -> dict[str, Any]:
    return svc.exam(code)


@api.post("/exams/{code}/join", status_code=201, dependencies=[limited("viva", 120)])
def join(code: str, body: JoinExam, svc: Svc) -> dict[str, str]:
    return {"id": svc.join(code, body.name, body.snapshot_id)}


@api.get("/exams/{code}/results")
def results(code: str, svc: Svc, key: Key) -> dict[str, Any]:
    return svc.results(code, key)


@api.get("/exams/{code}/results/{viva_id}")
def result(code: str, viva_id: str, svc: Svc, key: Key) -> dict[str, Any]:
    return svc.result(code, key, viva_id)


@api.delete("/exams/{code}", status_code=204)
def delete_exam(code: str, svc: Svc, key: Key) -> None:
    svc.delete_exam(code, key)


# ----------------------------------------------------------------------------------- app

_STATUS: dict[type[Exception], int] = {
    ImportProblem: 422,
    NotEnoughCode: 422,
    ValueError: 422,
    NotFound: 404,
    Forbidden: 403,
    OutOfStep: 409,
    Conflict: 409,
    Busy: 503,
}


def create_app(settings: Settings | None = None, svc: Service | None = None) -> FastAPI:
    settings = settings or (svc.settings if svc else Settings())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = threading.Event()

        def sweep() -> None:
            while True:
                try:
                    if n := app.state.service.purge():
                        log.info("deleted %d expired records", n)
                except Exception:
                    log.exception("the retention sweep failed")
                if stop.wait(3600):
                    return

        thread = threading.Thread(target=sweep, daemon=True)
        thread.start()
        yield
        stop.set()

    app = FastAPI(
        title="micro-viva", version=__version__, lifespan=lifespan,
        docs_url=None, redoc_url=None, openapi_url="/api/openapi.json",
    )  # fmt: skip
    app.state.service = svc or Service(settings)
    app.state.limiter = Limiter()
    app.include_router(api)

    for kind, status in _STATUS.items():
        app.add_exception_handler(kind, _problem(status))

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"] if p != "body")
        message = first["msg"].removeprefix("Value error, ")
        return JSONResponse({"detail": f"{where}: {message}" if where else message}, 422)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in HEADERS.items():
            response.headers.setdefault(k, v)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    _serve_web(app, settings)
    return app


def _problem(status: int):
    async def handler(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status)

    return handler


def _serve_web(app: FastAPI, settings: Settings) -> None:
    """The built web app, with every unknown path answered by its index page."""
    dist = settings.web_dist.resolve()
    index = dist / "index.html"

    @app.head("/{path:path}", include_in_schema=False)
    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        if path.startswith("api/") or path == "api":
            raise StarletteHTTPException(404, "No such endpoint.")
        file = (dist / path).resolve()
        if path and file.is_relative_to(dist) and file.is_file():
            hashed = path.startswith("assets/")
            cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        if not index.is_file():
            raise StarletteHTTPException(
                404, "The web app has not been built. Run `npm run build` in web/."
            )
        extra = {} if path in ("", "exams/new") else {"X-Robots-Tag": "noindex"}
        return FileResponse(index, headers={"Cache-Control": "no-cache", **extra})
