"""The local web app. Binds to loopback, serves one person, forgets nothing on disk but history."""

from __future__ import annotations

import threading
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import report as reports
from .engine import EngineError
from .exam import Exam

STATIC = Path(__file__).parent / "static"


class AnswerBody(BaseModel):
    id: str
    choice: int | None = None


class Sitting:
    """The exam being prepared, taken or finished."""

    def __init__(self, project: str, scope: str,
                 prepare: Callable[[Callable[[str, str], None]], Exam]) -> None:
        self.project, self.scope, self.prepare = project, scope, prepare
        self.exam: Exam | None = None
        self.stage, self.detail, self.error = "start", "Reading the code", ""
        self.lock = threading.Lock()

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        def progress(stage: str, detail: str) -> None:
            self.stage, self.detail = stage, detail

        try:
            exam = self.prepare(progress)
            with self.lock:
                self.exam = exam
        except EngineError as exc:
            self.error = str(exc)
        except Exception:   # shown to the person, who is also the operator
            self.error = "micro-viva hit a bug:\n\n" + traceback.format_exc(limit=-4)

    def state(self) -> dict[str, Any]:
        base = {"project": self.project, "scope": self.scope}
        if self.error:
            return {**base, "phase": "error", "error": self.error}
        if self.exam is None:
            return {**base, "phase": "preparing", "stage": self.stage, "detail": self.detail}
        return {**base, "phase": "done" if self.exam.current is None else "asking",
                "question": self.exam.question(), "areas": self.exam.areas(),
                "stats": self.exam.bank.stats}


def create_app(sitting: Sitting) -> FastAPI:
    app = FastAPI(title="micro-viva", docs_url=None, redoc_url=None, openapi_url=None)
    # Loopback is reachable from any web page the person has open. Checking Host defeats DNS
    # rebinding; the Origin check below defeats cross-site posts.
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=["localhost", "127.0.0.1", "testserver"])

    @app.middleware("http")
    async def same_origin(request: Request, call_next: Callable[[Request], Any]) -> Any:
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and \
                origin.split("://")[-1] != request.headers.get("host"):
            return JSONResponse({"detail": "cross-origin request refused"}, 403)
        return await call_next(request)

    def exam() -> Exam:
        if sitting.exam is None:
            raise HTTPException(409, "the exam is still being prepared")
        return sitting.exam

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return sitting.state()

    @app.post("/api/answer")
    def answer(body: AnswerBody) -> dict[str, Any]:
        with sitting.lock:
            try:
                return exam().answer(body.id, body.choice)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None

    @app.post("/api/finish")
    def finish() -> dict[str, Any]:
        with sitting.lock:
            exam().finish()
        return sitting.state()

    @app.get("/api/report")
    def report() -> dict[str, Any]:
        if exam().current is not None:
            raise HTTPException(409, "the exam is not finished")
        return exam().report()

    @app.get("/api/report.md")
    def report_md() -> PlainTextResponse:
        return PlainTextResponse(
            reports.markdown(sitting.project, report(), sitting.scope), media_type="text/markdown",
            headers={"Content-Disposition": 'attachment; filename="micro-viva.md"'})

    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
