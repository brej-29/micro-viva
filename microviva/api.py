"""HTTP. Each route parses a request, calls the service and returns what it says."""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import Settings
from .model import ModelError
from .questions import READERS
from .reading import READERS as FILE_TYPES
from .reading import Unreadable
from .service import MAX_ANSWER, NotFound, NotReady, Service, UsedUp
from .store import Conflict

log = logging.getLogger("microviva")

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    # A link to someone's document works like a password, so it must never travel in a Referer.
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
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


# -------------------------------------------------------------------------------- routes


class Rehearse(BaseModel):
    count: int = Field(default=5, ge=1, le=20)
    only: list[int] | None = Field(default=None, max_length=20)


class Answer(BaseModel):
    turn: int = Field(ge=0, le=100)
    round: int = Field(ge=1, le=10)
    text: str | None = Field(default=None, max_length=MAX_ANSWER)


def service(request: Request) -> Service:
    return request.app.state.service


Svc = Annotated[Service, Depends(service)]


def allow(request: Request, what: str, per_hour: int) -> None:
    who = request.client.host if request.client else "unknown"
    if not request.app.state.limiter.allow(who, what, per_hour):
        raise HTTPException(429, "You have done that many times in the last hour. Try later.")


api = APIRouter(prefix="/api")


@api.head("/health", include_in_schema=False)
@api.get("/health")
def health(svc: Svc) -> dict[str, str]:
    svc.store.brief("example")  # proves the database answers
    return {"status": "ok", "version": __version__}


@api.get("/about")
def about(svc: Svc) -> dict[str, Any]:
    s = svc.settings
    return {
        "version": __version__,
        "model": s.model if s.model_ready else None,
        "model_host": s.model_host,
        "model_is_local": s.model_is_local,
        "readers": [{"id": k, "name": v[0]} for k, v in READERS.items()],
        "file_types": [f".{t}" for t in FILE_TYPES],
        "max_file_mb": s.max_file_mb,
        "max_files": s.max_files,
        "retention_days": s.retention_days,
        "example": svc.example_id,
    }


def _bytes(file: UploadFile, svc: Service) -> tuple[str, bytes]:
    cap = svc.settings.max_file_mb * 1024 * 1024
    data = file.file.read(cap + 1)
    name = file.filename or "document"
    if len(data) > cap:
        raise Unreadable(f"{name} is over {svc.settings.max_file_mb} MB.")
    return name, data


@api.post("/briefs", status_code=201)
def create(
    request: Request,
    svc: Svc,
    reader: Annotated[str, Form(max_length=40)],
    document: Annotated[UploadFile | None, File()] = None,
    text: Annotated[str, Form(max_length=400_000)] = "",
    sources: Annotated[list[UploadFile] | None, File()] = None,
    other_reader: Annotated[str, Form(max_length=300)] = "",
    note: Annotated[str, Form(max_length=1000)] = "",
) -> dict[str, str]:
    if reader not in READERS and not (reader == "other" and other_reader.strip()):
        raise Unreadable("Say who will be asking the questions.")
    files = sources or []
    if len(files) > svc.settings.max_files:
        raise Unreadable(f"Add at most {svc.settings.max_files} files.")
    if document is not None and document.filename:
        main = _bytes(document, svc)
    elif text.strip():
        main = ("Pasted text.md", text.encode())
    else:
        raise Unreadable("Add the document you will be asked about.")
    allow(request, "document", svc.settings.documents_per_hour)
    id = svc.start(
        main,
        [_bytes(f, svc) for f in files if f.filename],
        reader=reader,
        other_reader=other_reader if reader == "other" else "",
        note=note,
    )
    return {"id": id}


@api.get("/briefs/{id}")
def brief(id: str, svc: Svc) -> dict[str, Any]:
    return svc.brief(id)


@api.post("/briefs/{id}/retry", status_code=202)
def retry(id: str, request: Request, svc: Svc) -> None:
    allow(request, "document", svc.settings.documents_per_hour)
    svc.retry(id)


@api.delete("/briefs/{id}", status_code=204)
def delete(id: str, svc: Svc) -> None:
    svc.delete(id)


@api.post("/briefs/{id}/rehearsals", status_code=201)
def rehearse(id: str, body: Rehearse, request: Request, svc: Svc) -> dict[str, str]:
    allow(request, "rehearsal", svc.settings.answers_per_hour)
    return {"id": svc.rehearse(id, body.count, body.only)}


@api.get("/rehearsals/{id}")
def rehearsal(id: str, svc: Svc) -> dict[str, Any]:
    return svc.rehearsal(id)


@api.post("/rehearsals/{id}/answer")
def answer(id: str, body: Answer, request: Request, svc: Svc) -> dict[str, Any]:
    if body.text and body.text.strip():
        allow(request, "answer", svc.settings.answers_per_hour)
    return svc.answer(id, body.turn, body.round, body.text)


@api.get("/rehearsals/{id}/sheet")
def sheet(id: str, svc: Svc) -> dict[str, Any]:
    return svc.sheet(id)


# ----------------------------------------------------------------------------------- app

_STATUS: dict[type[Exception], int] = {
    Unreadable: 422,
    NotFound: 404,
    Conflict: 409,
    NotReady: 503,
    UsedUp: 429,
    ModelError: 502,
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
        app.state.service.close()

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
        # Refused before any of it is read. Browsers always say how much they are sending.
        size = request.headers.get("content-length", "")
        most = (settings.max_files + 1) * (settings.max_file_mb + 1) * 1024 * 1024
        response: Response
        if request.method == "POST" and not (size.isdigit() and int(size) <= most):
            response = JSONResponse({"detail": "That is too much to upload at once."}, 413)
        else:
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
        extra = {} if path == "" else {"X-Robots-Tag": "noindex"}
        return FileResponse(index, headers={"Cache-Control": "no-cache", **extra})
