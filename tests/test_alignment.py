"""Evidence alignment — the case the brief singles out as central.

The Kafka example from §10 is a test, not a paragraph in the README.
"""

from backend.app.alignment import align, build_index, match_entity, normalise, resolve_claim
from backend.app.models import AlignmentLevel, Claim, MatchMethod, Support

INDEX = build_index(["Python", "FastAPI", "PostgreSQL", "React", "Docker"], ["JWT", "Redis"])


class TestNormalisation:
    def test_case_and_punctuation(self):
        assert normalise("  FastAPI!  ") == "fastapi"

    def test_alias_resolution(self):
        assert normalise("Postgres") == "postgresql"
        assert normalise("K8s") == "kubernetes"
        assert normalise("JSON Web Token") == "jwt"


class TestCascade:
    def test_tier1_exact(self):
        method, term, score = match_entity("Redis", INDEX)
        assert method is MatchMethod.EXACT and term == "redis" and score == 1.0

    def test_tier2_alias(self):
        """The artifact says PostgreSQL, the candidate says Postgres. Same thing."""
        method, _, _ = match_entity("Postgres", INDEX)
        assert method in (MatchMethod.EXACT, MatchMethod.ALIAS)

    def test_tier4_no_match(self):
        method, term, _ = match_entity("Kafka", INDEX)
        assert method is MatchMethod.NONE and term is None

    def test_tier3_semantic_is_optional_and_injected(self):
        """Tier 3 is off by default and degrades to tiers 1-2 — the core never depends on it."""
        def matcher(entity, index):
            return ("redis", 0.81) if entity == "memcached" else None

        method, term, score = match_entity("Memcached", INDEX, matcher)
        assert method is MatchMethod.SEMANTIC and term == "redis" and score == 0.81
        assert match_entity("Memcached", INDEX)[0] is MatchMethod.NONE

    def test_semantic_match_is_never_reported_as_direct(self):
        """Weaker evidence stays visible instead of being laundered into a confident match."""
        def matcher(entity, index):
            return ("redis", 0.75)

        claim = resolve_claim(Claim(text="I cached it", entities=["Memcached"]), INDEX, matcher)
        assert claim.artifact_support is Support.INDIRECT
        assert claim.match_method is MatchMethod.SEMANTIC


class TestClaimResolution:
    def test_supported_claim(self):
        claim = resolve_claim(
            Claim(text="I used Redis to cache repeated queries", entities=["Redis"]), INDEX
        )
        assert claim.artifact_support is Support.DIRECT
        assert claim.matched_entities == ["Redis"] and not claim.unmatched_entities

    def test_unsupported_claim_is_flagged(self):
        """Brief §10, verbatim: Kafka appears nowhere in the artifact."""
        claim = resolve_claim(
            Claim(text="I used Kafka for async processing", entities=["Kafka"]), INDEX
        )
        assert claim.artifact_support is Support.NOT_FOUND
        assert claim.unmatched_entities == ["Kafka"]

    def test_claim_with_no_entities_is_indirect_not_missing(self):
        """Ordinary reasoning that names no technology must not be flagged as a discrepancy."""
        claim = resolve_claim(Claim(text="I split it by responsibility", entities=[]), INDEX)
        assert claim.artifact_support is Support.INDIRECT
        assert not claim.unmatched_entities

    def test_partially_supported_claim(self):
        claim = resolve_claim(
            Claim(text="Redis in front of Kafka", entities=["Redis", "Kafka"]), INDEX
        )
        assert claim.artifact_support is Support.INDIRECT
        assert claim.matched_entities == ["Redis"] and claim.unmatched_entities == ["Kafka"]


class TestAlignmentSummary:
    def test_all_supported_is_high(self):
        _, result = align(
            [Claim(text="a", entities=["Redis"]), Claim(text="b", entities=["FastAPI"])], INDEX
        )
        assert result.level is AlignmentLevel.HIGH
        assert not result.needs_review

    def test_one_discrepancy_drags_it_low(self):
        _, result = align(
            [Claim(text="a", entities=["Redis"]), Claim(text="b", entities=["Kafka"])], INDEX
        )
        assert result.level is AlignmentLevel.LOW
        assert result.discrepancies == ["Kafka"]
        assert result.needs_review is True

    def test_nothing_checkable_is_not_high_alignment(self):
        """No verifiable content is absence of evidence, not evidence of alignment."""
        _, result = align([Claim(text="It went well", entities=[])], INDEX)
        assert result.level is AlignmentLevel.MEDIUM

    def test_empty_answer_produces_no_discrepancies(self):
        _, result = align([], INDEX)
        assert not result.discrepancies and not result.needs_review

    def test_resolution_does_not_mutate_the_input(self):
        original = Claim(text="a", entities=["Kafka"])
        resolve_claim(original, INDEX)
        assert original.artifact_support is Support.NOT_FOUND or original.match_method is \
            MatchMethod.NONE
        assert original.unmatched_entities == []


class TestIndex:
    def test_index_covers_declared_skills_and_extracted_entities(self):
        assert {"python", "fastapi", "postgresql", "jwt", "redis"} <= INDEX

    def test_multiword_entries_index_their_words(self):
        index = build_index(["GitHub Actions"])
        assert "github actions" in index and "github" in index


class TestEntityGate:
    """Regression tests from the first real-model evaluation run.

    The fake provider only ever extracted technology names, so this whole class of failure was
    invisible offline. A real model, asked for "every technology, service or protocol named",
    also returns `endpoint`, `middleware`, `rows`, `user_id`, `401` and `12ms` — none of which
    are in any artifact index, so every one became a discrepancy. A completely truthful
    candidate came out of scenario A with 32 flagged claims and a `needs_review`.

    Falsely accusing an honest candidate is the worst thing this product can do, so the gate
    biases hard toward precision: when in doubt, do not flag.
    """

    # Verbatim from the failing run.
    NOISE = [
        "12ms", "400ms", "401", "API", "CPU", "ON DELETE RESTRICT", "Transactions",
        "categories", "composite index", "connection pool", "created_at", "decode",
        "dependency", "endpoint", "expired token", "frontend", "health check", "middleware",
        "monthly aggregate", "nightly", "protected routers", "refresh endpoint",
        "refresh token", "rotation column", "rows", "seed data", "summary table",
        "transaction", "uncategorised row", "user", "user_id", "k-means", "embeddings",
        "cluster assignments", "incremental assignment step", "unseen tickets",
    ]
    REAL = [
        "Kafka", "Elasticsearch", "Kubernetes", "MongoDB", "gRPC", "HDBSCAN", "Redis",
        "PostgreSQL", "FastAPI", "JWT", "Docker", "GraphQL", "OAuth", "nginx", "Celery",
    ]

    def test_engineering_vocabulary_is_never_flagged(self):
        from backend.app.alignment import looks_like_named_technology

        assert [t for t in self.NOISE if looks_like_named_technology(t)] == []

    def test_named_technologies_are_still_flagged(self):
        from backend.app.alignment import looks_like_named_technology

        assert [t for t in self.REAL if not looks_like_named_technology(t)] == []

    def test_a_truthful_answer_produces_no_discrepancies(self):
        """The end-to-end version: the exact claim set that produced 32 false flags."""
        claims = [
            Claim(text="Token validated in a dependency", entities=["JWT", "FastAPI",
                                                                    "dependency", "middleware"]),
            Claim(text="Index on user_id and created_at",
                  entities=["PostgreSQL", "composite index", "user_id", "created_at"]),
            Claim(text="Returned 401 in 12ms", entities=["401", "12ms", "endpoint"]),
        ]
        _, result = align(claims, INDEX)
        assert result.discrepancies == []
        assert result.needs_review is False

    def test_a_fabricated_claim_is_still_caught(self):
        """Precision must not have cost us the case the whole feature exists for."""
        claims = [
            Claim(text="Kafka for async processing", entities=["Kafka", "queue", "endpoint"]),
        ]
        _, result = align(claims, INDEX)
        assert result.discrepancies == ["Kafka"]
        assert result.needs_review is True

    def test_code_identifiers_are_not_technologies(self):
        from backend.app.alignment import looks_like_named_technology

        assert not looks_like_named_technology("user_id")
        assert not looks_like_named_technology("created_at")

    def test_long_phrases_are_descriptions_not_names(self):
        from backend.app.alignment import looks_like_named_technology

        assert not looks_like_named_technology("Incremental Assignment Step For Unseen Tickets")

    def test_a_compound_naming_an_artifact_technology_is_not_a_discrepancy(self):
        """Real evaluators return "FastAPI endpoint", not "FastAPI".

        Matching the whole phrase fails — the artifact says FastAPI — and the compound then gets
        reported as an unsupported claim about a technology the artifact obviously contains.
        """
        from backend.app.alignment import strip_generic_words

        assert strip_generic_words("fastapi endpoint") == "fastapi"
        _, result = align(
            [Claim(text="Validated in the FastAPI endpoint", entities=["FastAPI endpoint"])],
            INDEX,
        )
        assert result.discrepancies == []

    def test_stripping_generic_words_does_not_rescue_a_real_fabrication(self):
        """The narrowing must not turn "Kafka consumer" into something the artifact supports."""
        _, result = align(
            [Claim(text="A Kafka consumer writes it", entities=["Kafka consumer"])], INDEX
        )
        assert result.discrepancies == ["Kafka consumer"]
