"""End-to-end through the real graph, the real policy and the real store — fake model only.

This file is the proof that the machine works. It runs offline in about a second.
"""

import pytest

from backend.app.models import QuestionMode, Recommendation, SessionStatus
from backend.app.orchestrator import SessionActive, SessionComplete, SessionNotFound
from tests.conftest import MISMATCH_ANSWER, STRONG_ANSWER, WEAK_ANSWER


def run_viva(engine, artifact, answers, limit=10):
    """Drive a viva to completion. Returns (start_response, [answer_responses])."""
    start = engine.start(artifact)
    responses = []
    if start.status is not SessionStatus.ACTIVE:
        return start, responses
    for i in range(limit):
        resp = engine.answer(start.session_id, answers[i % len(answers)])
        responses.append(resp)
        if resp.status is not SessionStatus.ACTIVE:
            break
    return start, responses


class TestStart:
    def test_start_returns_a_question_and_a_topic_map(self, engine, artifact):
        start = engine.start(artifact)
        assert start.status is SessionStatus.ACTIVE
        assert start.question is not None and len(start.question.text) > 10
        assert start.topic_map.areas
        assert start.progress.index == 1

    def test_question_is_grounded_in_the_artifact(self, engine, artifact):
        """A question that mentions nothing from the artifact is the failure mode in brief §3."""
        start = engine.start(artifact)
        topics = {a.name for a in start.topic_map.areas}
        assert start.question.topic in topics

    def test_thin_artifact_is_refused_not_improvised(self, engine, thin_artifact):
        """Brief §16: the system must identify when the artifact cannot support a viva."""
        start = engine.start(thin_artifact)
        assert start.status is SessionStatus.TERMINATED_EARLY
        assert start.terminated_reason == "insufficient_artifact_detail"
        assert start.result.recommendation is Recommendation.INSUFFICIENT
        assert start.question is None

    def test_sessions_are_isolated(self, engine, artifact):
        a, b = engine.start(artifact), engine.start(artifact)
        assert a.session_id != b.session_id


class TestSessionState:
    def test_state_survives_between_separate_calls(self, engine, artifact):
        """Brief §14: the API must maintain viva state between requests."""
        start = engine.start(artifact)
        engine.answer(start.session_id, STRONG_ANSWER)
        second = engine.answer(start.session_id, STRONG_ANSWER)
        assert second.progress is None or second.progress.index == 3

    def test_transcript_accumulates_in_the_store(self, engine, artifact):
        from backend.app import store

        start = engine.start(artifact)
        engine.answer(start.session_id, STRONG_ANSWER)
        row = store.get_session(engine.conn, start.session_id)
        assert row["questions_asked"] == 1

    def test_a_reconstructed_engine_can_resume_a_session(self, engine, artifact):
        """State lives in SQLite, not in process memory — a restart does not lose a viva."""
        from backend.app.llm.fake import FakeLLM
        from backend.app.orchestrator import Engine

        start = engine.start(artifact)
        engine.answer(start.session_id, STRONG_ANSWER)

        resumed = Engine(conn=engine.conn, client=FakeLLM())
        follow_up = resumed.answer(start.session_id, STRONG_ANSWER)
        assert follow_up.session_id == start.session_id

    def test_unknown_session_raises(self, engine):
        with pytest.raises(SessionNotFound):
            engine.answer("viva_does_not_exist", "hello")

    def test_answering_a_finished_viva_raises(self, engine, artifact):
        start, _ = run_viva(engine, artifact, [STRONG_ANSWER])
        with pytest.raises(SessionComplete):
            engine.answer(start.session_id, "one more")

    def test_result_before_completion_raises(self, engine, artifact):
        start = engine.start(artifact)
        with pytest.raises(SessionActive):
            engine.result(start.session_id)


class TestAdaptivity:
    def test_a_strong_answer_raises_difficulty(self, engine, artifact):
        start = engine.start(artifact)
        nxt = engine.answer(start.session_id, STRONG_ANSWER)
        assert nxt.spec.difficulty > start.question.difficulty
        assert nxt.spec.mode is QuestionMode.ESCALATE

    def test_a_weak_answer_does_not_raise_difficulty(self, engine, artifact):
        start = engine.start(artifact)
        nxt = engine.answer(start.session_id, WEAK_ANSWER)
        assert nxt.spec.difficulty <= start.question.difficulty

    def test_the_same_artifact_diverges_on_different_answers(self, engine, artifact):
        """The proof that questions are not five independent pre-generated items."""
        a = engine.answer(engine.start(artifact).session_id, STRONG_ANSWER)
        b = engine.answer(engine.start(artifact).session_id, WEAK_ANSWER)
        assert (a.spec.mode, a.spec.difficulty) != (b.spec.mode, b.spec.difficulty)

    def test_an_unsupported_claim_triggers_a_challenge(self, engine, artifact):
        start = engine.start(artifact)
        nxt = engine.answer(start.session_id, MISMATCH_ANSWER)
        assert "kafka" in [d.lower() for d in nxt.evaluation.flags]
        assert nxt.spec.mode is QuestionMode.CHALLENGE

    def test_every_next_question_explains_itself(self, engine, artifact):
        start = engine.start(artifact)
        nxt = engine.answer(start.session_id, STRONG_ANSWER)
        assert nxt.spec.reason


class TestFullRun:
    def test_completes_and_produces_a_structured_result(self, engine, artifact):
        start, responses = run_viva(engine, artifact, [STRONG_ANSWER])
        final = responses[-1]
        assert final.status is SessionStatus.COMPLETE

        result = engine.result(start.session_id)
        assert 0.0 <= result.score <= 1.0
        assert 0.0 <= result.confidence <= 1.0
        assert result.questions_asked >= 3
        assert result.explanation
        assert result.model_version and result.prompt_versions

    def test_never_exceeds_the_question_budget(self, engine, artifact):
        from backend.app import settings

        start, _ = run_viva(engine, artifact, [STRONG_ANSWER], limit=12)
        assert engine.result(start.session_id).questions_asked <= settings.MAX_QUESTIONS

    def test_result_is_not_a_pass_fail(self, engine, artifact):
        """Brief §11: a richer verification picture, not a binary."""
        start, _ = run_viva(engine, artifact, [STRONG_ANSWER])
        result = engine.result(start.session_id)
        assert {"score", "confidence", "evidence_alignment", "max_difficulty_reached",
                "recommendation", "areas_needing_evidence"} <= set(result.model_dump())

    def test_a_mismatching_candidate_ends_in_needs_review(self, engine, artifact):
        start, _ = run_viva(engine, artifact, [MISMATCH_ANSWER])
        result = engine.result(start.session_id)
        assert result.recommendation is Recommendation.NEEDS_REVIEW
        assert result.discrepancies

    def test_empty_answers_do_not_crash_the_viva(self, engine, artifact):
        """Brief §17: an empty answer must be handled, not raised."""
        start, responses = run_viva(engine, artifact, ["", "   ", ""])
        assert responses and responses[0].evaluation.no_answer
        result = engine.result(start.session_id)
        assert result.confidence < 0.5

    def test_result_is_persisted_and_re_readable(self, engine, artifact):
        start, _ = run_viva(engine, artifact, [STRONG_ANSWER])
        assert engine.result(start.session_id).session_id == start.session_id


class TestDegradation:
    def test_a_failing_generator_still_produces_a_question(self, engine, artifact):
        """The viva continues on a templated fallback rather than 500-ing (D14)."""
        from backend.app.llm.fake import FakeLLM
        from backend.app.orchestrator import Engine

        broken = Engine(conn=engine.conn, client=FakeLLM().time_out("question_generator"))
        start = broken.start(artifact)
        assert start.question is not None
        assert start.question.degraded is True

    def test_a_failing_evaluator_does_not_invent_a_score(self, engine, artifact):
        from backend.app.llm.fake import FakeLLM
        from backend.app.orchestrator import Engine

        start = engine.start(artifact)
        broken = Engine(conn=engine.conn, client=FakeLLM().time_out("answer_evaluator"))
        resp = broken.answer(start.session_id, STRONG_ANSWER)
        assert "evaluation unavailable for this answer" in resp.evaluation.flags

    def test_degradation_lowers_confidence(self, engine, artifact):
        from backend.app.llm.fake import FakeLLM
        from backend.app.orchestrator import Engine

        clean_start, _ = run_viva(engine, artifact, [STRONG_ANSWER])
        clean = engine.result(clean_start.session_id).confidence

        broken = Engine(conn=engine.conn, client=FakeLLM().time_out("answer_evaluator"))
        broken_start, _ = run_viva(broken, artifact, [STRONG_ANSWER])
        assert engine.result(broken_start.session_id).confidence < clean


class TestHTTP:
    """The routes themselves — validation, status codes, and the contract the frontend uses."""

    @pytest.fixture
    def client(self, engine, monkeypatch):
        from fastapi.testclient import TestClient

        from backend.app import main

        monkeypatch.setattr(main, "engine", engine)
        return TestClient(main.app)

    def test_health(self, client):
        assert client.get("/api/health").json()["status"] == "ok"

    def test_artifacts_are_listed(self, client):
        assert len(client.get("/api/artifacts").json()) == 4

    def test_unknown_artifact_is_404(self, client):
        assert client.post("/api/viva/start", json={"artifact_id": "nope"}).status_code == 404

    def test_start_requires_an_artifact(self, client):
        assert client.post("/api/viva/start", json={}).status_code == 422

    def test_unknown_session_is_404(self, client):
        r = client.post("/api/viva/viva_nope/answer", json={"answer": "hi"})
        assert r.status_code == 404

    def test_result_while_active_is_409(self, client):
        sid = client.post("/api/viva/start", json={"artifact_id": "expense_tracker"}) \
            .json()["session_id"]
        assert client.get(f"/api/viva/{sid}/result").status_code == 409

    def test_full_http_round_trip(self, client):
        start = client.post("/api/viva/start", json={"artifact_id": "expense_tracker"}).json()
        sid = start["session_id"]
        for _ in range(6):
            resp = client.post(f"/api/viva/{sid}/answer", json={"answer": STRONG_ANSWER}).json()
            if resp["status"] != "active":
                break
        result = client.get(f"/api/viva/{sid}/result")
        assert result.status_code == 200
        assert result.json()["session_id"] == sid

    def test_an_inline_artifact_is_accepted(self, client):
        """A reviewer can paste their own project rather than picking a preset (D9)."""
        r = client.post("/api/viva/start", json={"artifact": {
            "id": "custom_1", "title": "Chat Service",
            "description": "A websocket chat service in Go with Redis pub/sub for fan-out "
                           "across instances, and Postgres for message history. " * 3,
            "skills": ["Go", "Redis", "PostgreSQL", "WebSocket"],
        }})
        assert r.status_code == 200
        assert r.json()["artifact"]["title"] == "Chat Service"


class TestGuaranteesHoldOnDegradedPaths:
    """Regression: a guarantee that only holds when the model succeeds is not a guarantee.

    The thin-artifact refusal was capped only on the analyzer's success path. Whenever the
    analyzer degraded, the fallback's optimistic detail_sufficiency went through unchecked and a
    two-line artifact got a full viva — the exact behaviour the guard exists to prevent.
    """

    def test_thin_artifact_is_refused_even_when_the_analyzer_fails(self, engine, thin_artifact):
        from backend.app.llm.fake import FakeLLM
        from backend.app.orchestrator import Engine

        broken = Engine(conn=engine.conn, client=FakeLLM().time_out("analyzer"))
        start = broken.start(thin_artifact)
        assert start.status is SessionStatus.TERMINATED_EARLY
        assert start.terminated_reason == "insufficient_artifact_detail"

    def test_artifact_prose_is_indexed_not_just_declared_skills(self, engine):
        """A technology named in the description is in the artifact, whether or not the
        analyzer bothered to extract it into `entities`."""
        from backend.app.models import Artifact

        artifact = Artifact(
            id="prose_index_check",
            title="Ticket Clustering Service",
            description=(
                "A FastAPI service that clusters support tickets and stores results in "
                "PostgreSQL. Embeddings are generated with sentence-transformers and clustered "
                "with HDBSCAN, then cached in Redis so the endpoint only reads. The React "
                "dashboard renders the clusters, and the whole thing runs in Docker behind "
                "nginx. HDBSCAN appears only in this description, never in the skills list — "
                "which is the point of this test."
            ),
            # Deliberately minimal: HDBSCAN is named in the prose and nowhere else.
            skills=["Python", "FastAPI", "PostgreSQL", "Redis", "React", "Docker"],
        )
        start = engine.start(artifact)
        resp = engine.answer(
            start.session_id,
            "I chose HDBSCAN over k-means because the number of ticket topics is not known "
            "up front and HDBSCAN can leave outliers unassigned.",
        )
        assert "HDBSCAN" not in (resp.evaluation.flags if resp.evaluation else [])


class TestIntake:
    """Getting an artifact from a real candidate, rather than from a seeded demo list.

    The four sample artifacts were the only way in, which is fine for a demo and wrong for a
    product: in a hiring flow the artifact comes from the person being examined.
    """

    def test_extraction_finds_projects_and_skips_the_rest(self, engine):
        """A CV is mostly not projects. Job titles, skill lists and education have nothing to
        ask about, and extracting them would seed a viva with no substance."""
        import json

        from backend.app.llm.fake import FakeLLM
        from backend.app.llm.roles import extract_projects

        fake = FakeLLM().script("extractor", json.dumps({"projects": [
            {"title": "Claims Reconciliation",
             "description": "Spring Boot service backed by PostgreSQL that ingests settlement "
                            "files, matches them against ledger entries and flags mismatches. "
                            "Added a composite index when the matching query timed out.",
             "skills": ["Java", "Spring Boot", "PostgreSQL"], "confidence": 0.9},
            {"title": "Education", "description": "B.E. Anna University",
             "skills": [], "confidence": 0.1},
        ]}))
        projects, degraded = extract_projects(fake, "a cv " * 40)
        assert not degraded
        assert [p.title for p in projects] == ["Claims Reconciliation"]

    def test_extraction_failure_returns_nothing_rather_than_guessing(self, engine):
        """Every other role has a fallback. This one must not: inventing projects would seed a
        viva with work the candidate never did, which is the failure the system exists to stop."""
        from backend.app.llm.fake import FakeLLM
        from backend.app.llm.roles import extract_projects

        projects, degraded = extract_projects(FakeLLM().time_out("extractor"), "a cv " * 40)
        assert projects == [] and degraded is True

    def test_a_submitted_project_can_be_examined(self, engine):
        """The end of the real intake path: an artifact that was never in the seed list."""
        from backend.app.models import Artifact

        start = engine.start(Artifact(
            id="custom_claims",
            title="Claims Reconciliation Service",
            description=(
                "A Spring Boot service backed by PostgreSQL that ingests daily settlement files "
                "from three upstream banks, matches rows against ledger entries and pushes "
                "mismatches into an ops review queue. Added a composite index on account_id and "
                "settled_on when the matching query began timing out, and moved the file parse "
                "out of the request path into a scheduled batch job. JUnit covers the rules."
            ),
            skills=["Java", "Spring Boot", "PostgreSQL", "JUnit"],
        ))
        assert start.status is SessionStatus.ACTIVE
        assert start.question is not None
        assert start.spec is not None, "the opening decision must be explainable too"


class TestSqlKeywordsAreNotTechnologies:
    """Uppercase SQL is conventional, which defeats a proper-noun shape test. Found live:
    `EXPLAIN` was reported as an unsupported claim against a project that uses a database."""

    def test_sql_verbs_are_never_flagged(self):
        from backend.app.alignment import looks_like_named_technology

        for term in ["EXPLAIN", "EXPLAIN ANALYZE", "SELECT", "GROUP BY", "COMMIT", "index scan"]:
            assert not looks_like_named_technology(term), term

    def test_real_technologies_still_are(self):
        from backend.app.alignment import looks_like_named_technology

        for term in ["PostgreSQL", "Kafka", "JUnit", "Spring Boot", "Redis"]:
            assert looks_like_named_technology(term), term


class TestDocumentIntake:
    """Uploading a real CV. Format handling is deliberately separate from the LLM layer — which
    container the words arrived in is a file problem, not a language one."""

    def test_plain_text_passes_through(self):
        from backend.app.documents import extract_text

        assert "hello" in extract_text("cv.txt", b"hello world")

    def test_an_unsupported_format_says_what_to_do(self):
        """This runs on an intake path where the fix is almost always 'send a different file',
        so the message has to be actionable rather than generic."""
        from backend.app.documents import UnsupportedDocument, extract_text

        with pytest.raises(UnsupportedDocument) as exc:
            extract_text("cv.docx", b"zzz")
        assert "paste" in str(exc.value).lower()

    def test_an_oversized_file_is_refused_before_parsing(self):
        from backend.app.documents import MAX_BYTES, UnsupportedDocument, extract_text

        with pytest.raises(UnsupportedDocument):
            extract_text("cv.pdf", b"x" * (MAX_BYTES + 1))

    def test_a_pdf_with_no_text_layer_is_explained_not_crashed(self):
        """A scanned CV is the common real failure: the pages are images, so pypdf returns
        nothing. Silently extracting an empty string would send the extractor a blank document."""
        from backend.app.documents import UnsupportedDocument, extract_text

        # A structurally valid but text-free PDF stands in for a scan.
        blank = b"\n".join([
            b"%PDF-1.4",
            b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj",
            b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj",
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj",
            b"trailer<</Root 1 0 R>>",
        ])
        with pytest.raises(UnsupportedDocument) as exc:
            extract_text("scan.pdf", blank)
        assert "scanned" in str(exc.value).lower() or "could not be read" in str(exc.value).lower()

    def test_upload_route_rejects_a_bad_file_with_422(self, engine, monkeypatch):
        from fastapi.testclient import TestClient

        from backend.app import main

        monkeypatch.setattr(main, "engine", engine)
        r = TestClient(main.app).post(
            "/api/artifacts/upload", files={"file": ("cv.docx", b"zzz", "application/msword")}
        )
        assert r.status_code == 422
