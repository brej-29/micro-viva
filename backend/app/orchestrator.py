"""Ties the graph to HTTP and to durable storage.

The API surface is three calls, and each maps onto one graph operation:

    POST /start           → invoke the graph until it interrupts (or terminates immediately)
    POST /{id}/answer     → resume the interrupted graph with the answer
    GET  /{id}/result     → read the completed verification record

Session continuity is the checkpointer's job (thread_id == session_id). This module's job is
translating between that and the domain records in SQLite, and never letting a graph exception
reach the client as a stack trace.
"""

from __future__ import annotations

import sqlite3
import uuid

from langgraph.checkpoint.sqlite import SqliteSaver

from . import settings, store
from .graph import build_graph
from .llm.client import build_client
from .models import (
    AlignmentResult,
    AnswerResponse,
    Artifact,
    EvaluationSummary,
    Progress,
    Question,
    QuestionSpec,
    SessionStatus,
    StartResponse,
    TopicMap,
    VivaResult,
)


class SessionNotFound(LookupError):
    pass


class SessionComplete(RuntimeError):
    pass


class SessionActive(RuntimeError):
    pass


class Engine:
    def __init__(self, conn: sqlite3.Connection | None = None, client=None) -> None:
        self.conn = conn or store.connect()
        store.init(self.conn)
        self.client = client or build_client()
        # The checkpointer shares the SQLite file but owns its own tables — LangGraph creates
        # them on first use. In production this becomes a Redis saver; see README.
        self.graph = build_graph(self.client, SqliteSaver(self.conn))

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _cfg(session_id: str) -> dict:
        return {"configurable": {"thread_id": session_id}}

    def _values(self, session_id: str) -> dict:
        snapshot = self.graph.get_state(self._cfg(session_id))
        if not snapshot.values:
            raise SessionNotFound(session_id)
        return snapshot.values

    def _persist(self, session_id: str, values: dict, status: SessionStatus) -> None:
        store.update_session(
            self.conn, session_id,
            status=status.value,
            questions_asked=len(values.get("turns") or []),
            difficulty=max(
                (t["spec"]["difficulty"] for t in values.get("turns") or []), default=2
            ),
            transcript=values.get("turns") or [],
        )

    @staticmethod
    def _pending(out: dict) -> dict | None:
        """The interrupt payload, if the graph paused for an answer."""
        interrupts = out.get("__interrupt__") or []
        return interrupts[0].value if interrupts else None

    def _finish(self, session_id: str, values: dict) -> VivaResult:
        result = VivaResult.model_validate(values["result"])
        status = (
            SessionStatus.TERMINATED_EARLY
            if result.terminated_reason == "insufficient_artifact_detail"
            else SessionStatus.COMPLETE
        )
        store.save_result(self.conn, result)
        self._persist(session_id, values, status)
        return result

    # ------------------------------------------------------------------ API

    def start(self, artifact: Artifact) -> StartResponse:
        session_id = f"viva_{uuid.uuid4().hex[:12]}"
        store.upsert_artifact(self.conn, artifact)
        store.create_session(self.conn, session_id, artifact.id, settings.model_version())

        out = self.graph.invoke(
            {"session_id": session_id, "artifact": artifact.model_dump(mode="json")},
            self._cfg(session_id),
        )
        values = self._values(session_id)
        topic_map = TopicMap.model_validate(values["topic_map"])
        pending = self._pending(out)

        if pending is None:
            # The graph ran to completion without asking anything — the artifact was too thin
            # to question. That is a legitimate outcome, not an error (brief §16).
            result = self._finish(session_id, values)
            return StartResponse(
                session_id=session_id, artifact=artifact, topic_map=topic_map,
                status=SessionStatus.TERMINATED_EARLY, result=result,
                terminated_reason=result.terminated_reason,
            )

        self._persist(session_id, values, SessionStatus.ACTIVE)
        return StartResponse(
            session_id=session_id, artifact=artifact, topic_map=topic_map,
            status=SessionStatus.ACTIVE,
            spec=QuestionSpec.model_validate(pending["spec"]),
            question=Question.model_validate(pending["question"]),
            progress=Progress(index=pending["index"], max=settings.MAX_QUESTIONS),
        )

    def answer(self, session_id: str, text: str) -> AnswerResponse:
        from langgraph.types import Command

        row = store.get_session(self.conn, session_id)
        if row is None:
            raise SessionNotFound(session_id)
        if row["status"] != SessionStatus.ACTIVE.value:
            raise SessionComplete(session_id)

        out = self.graph.invoke(Command(resume=text), self._cfg(session_id))
        values = self._values(session_id)

        turns = values.get("turns") or []
        summary = None
        if turns:
            last = turns[-1]
            evaluation = last.get("evaluation") or {}
            align = AlignmentResult.model_validate(last["alignment"]) if last.get("alignment") \
                else None
            flags = list(align.discrepancies) if align else []
            if evaluation.get("failed"):
                flags.append("evaluation unavailable for this answer")
            summary = EvaluationSummary(
                understanding=evaluation.get("understanding", "weak"),
                alignment=align.level if align else "medium",
                answer_quality=evaluation.get("answer_quality", 0.0),
                flags=flags,
                no_answer=evaluation.get("no_answer", False),
            )

        pending = self._pending(out)
        if pending is None:
            result = self._finish(session_id, values)
            return AnswerResponse(
                session_id=session_id, status=SessionStatus.COMPLETE,
                evaluation=summary, result=result,
            )

        self._persist(session_id, values, SessionStatus.ACTIVE)
        return AnswerResponse(
            session_id=session_id, status=SessionStatus.ACTIVE, evaluation=summary,
            spec=QuestionSpec.model_validate(pending["spec"]),
            question=Question.model_validate(pending["question"]),
            progress=Progress(index=pending["index"], max=settings.MAX_QUESTIONS),
        )

    def result(self, session_id: str) -> VivaResult:
        row = store.get_session(self.conn, session_id)
        if row is None:
            raise SessionNotFound(session_id)
        saved = store.get_result(self.conn, session_id)
        if saved is None:
            raise SessionActive(session_id)
        return saved
