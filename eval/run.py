"""Scenario runner — tier 2 of the evaluation strategy (D13).

The unit tests prove the parts work. This proves the *system* behaves correctly on the five
scenarios the brief names, end to end, by driving the real engine with scripted candidates and
checking machine-readable expectations.

Two things make this an eval harness rather than a demo script:

  * **Expectations are assertions, not prose.** Each scenario declares bands and required flags
    in JSON. The runner checks them and reports pass/fail per expectation.
  * **It runs against either provider.** `--provider fake` is deterministic, free and offline —
    that is what CI would use. `--provider gemini` runs the same scenarios against the real
    model, which is the run that tells you whether the *prompts* work, not just the plumbing.

Expectations are deliberately coarse — bands, not exact numbers. Asserting `score == 0.83` on a
non-deterministic system produces a suite that flaps and gets ignored. The honest version of
"how do you evaluate a stochastic system" is: assert the properties that must hold, and be
explicit that a production system would run each scenario N times and assert on the median.

    python eval/run.py                      # all scenarios, fake provider
    python eval/run.py --provider groq      # against a real model (also: gemini, anthropic)
    python eval/run.py --scenario d         # just one
    python eval/run.py --write              # regenerate the results table in evaluation.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SCENARIOS = ROOT / "eval" / "scenarios"


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class Outcome:
    scenario: str
    title: str
    checks: list[Check] = field(default_factory=list)
    result: dict | None = None
    modes: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and all(c.passed for c in self.checks)


def _between(value, bounds, name) -> Check:
    lo, hi = bounds
    ok = lo <= value <= hi
    return Check(name, ok, f"{value:.2f} {'in' if ok else 'outside'} [{lo}, {hi}]")


def run_scenario(path: Path, provider: str) -> Outcome:
    from backend.app import seed as seed_mod
    from backend.app import settings
    from backend.app.llm.client import build_client
    from backend.app.models import Artifact, SessionStatus
    from backend.app.orchestrator import Engine

    spec = json.loads(path.read_text(encoding="utf-8"))
    outcome = Outcome(scenario=spec["id"], title=spec["title"])

    # Each scenario gets its own database so runs never contaminate each other.
    settings.DB_PATH = ROOT / "eval" / ".cache" / f"{spec['id']}.sqlite"
    settings.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    settings.DB_PATH.unlink(missing_ok=True)

    engine = Engine(client=build_client(provider))
    seed_mod.seed(engine.conn)

    if spec.get("artifact_id"):
        from backend.app import store

        artifact = store.get_artifact(engine.conn, spec["artifact_id"])
    else:
        artifact = Artifact.model_validate(spec["artifact"])

    try:
        start = engine.start(artifact)
        answers = spec["answers"]
        if start.status is SessionStatus.ACTIVE:
            topic = start.question.topic if start.question else ""
            for _ in range(settings.MAX_QUESTIONS + 1):
                resp = engine.answer(start.session_id, pick_answer(answers, topic))
                if resp.spec:
                    outcome.modes.append(resp.spec.mode.value)
                if resp.status is not SessionStatus.ACTIVE:
                    break
                topic = resp.question.topic if resp.question else topic
            result = engine.result(start.session_id)
        else:
            result = start.result
        outcome.result = result.model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001 - the runner reports failures, it does not raise
        outcome.error = f"{type(exc).__name__}: {exc}"
        return outcome
    finally:
        engine.conn.close()

    # The fake provider is a test double, not a calibrated model: its absolute answer_quality
    # numbers are meaningless in isolation. Scenarios may therefore relax specific bands for the
    # offline run while keeping the real-model expectations as the ones that count.
    expect = dict(spec["expect"])
    if provider == "fake":
        expect.update(spec.get("expect_fake", {}))
    outcome.checks = check(expect, outcome)
    return outcome


def pick_answer(answers, topic: str) -> str:
    """Choose the scripted answer that fits the topic actually being asked about.

    The first version fed answers in list order, which quietly broke the whole harness against a
    real model: the interviewer is *adaptive*, so it might open on Deployment while answer #1 was
    written about JWT. A strict grader then scores a perfectly good answer 0 — correctly, because
    it does not answer the question — and the scenario reports the engine as broken when the
    harness is what is broken.

    Keying answers by topic keeps the candidate coherent under adaptation without introducing an
    LLM into the harness. The realistic alternative, an LLM-simulated candidate persona, would be
    more faithful but adds cost and non-determinism to the thing that is supposed to be the
    stable reference.
    """
    if isinstance(answers, list):
        return answers[0] if answers else ""
    low = (topic or "").lower()
    for key, text in answers.items():
        if key != "default" and key.lower() in low:
            return text
    return answers.get("default", "")


def check(expect: dict, outcome: Outcome) -> list[Check]:
    r = outcome.result or {}
    checks: list[Check] = []

    if "score_between" in expect:
        checks.append(_between(r["score"], expect["score_between"], "score"))
    if "confidence_between" in expect:
        checks.append(_between(r["confidence"], expect["confidence_between"], "confidence"))
    if "evidence_alignment_in" in expect:
        v = r["evidence_alignment"]
        checks.append(Check("alignment", v in expect["evidence_alignment_in"],
                            f"{v} (allowed: {'/'.join(expect['evidence_alignment_in'])})"))
    if "recommendation_in" in expect:
        v = r["recommendation"]
        checks.append(Check("recommendation", v in expect["recommendation_in"],
                            f"{v} (allowed: {'/'.join(expect['recommendation_in'])})"))
    if "ai_fluency_in" in expect:
        v = r["ai_fluency_signal"]
        checks.append(Check("ai_fluency", v in expect["ai_fluency_in"],
                            f"{v} (allowed: {'/'.join(expect['ai_fluency_in'])})"))
    if "min_difficulty_reached" in expect:
        v, want = r["max_difficulty_reached"], expect["min_difficulty_reached"]
        checks.append(Check("difficulty", v >= want, f"reached L{v}, wanted >= L{want}"))
    if "max_difficulty_reached" in expect:
        v, want = r["max_difficulty_reached"], expect["max_difficulty_reached"]
        checks.append(Check("difficulty ceiling", v <= want, f"reached L{v}, wanted <= L{want}"))
    if "must_flag_containing" in expect:
        needle = expect["must_flag_containing"].lower()
        found = [d for d in r["discrepancies"] if needle in d.lower()]
        checks.append(Check(f"flags '{needle}'", bool(found),
                            f"discrepancies={r['discrepancies']}"))
    if "must_not_flag" in expect:
        clean = not r["discrepancies"]
        checks.append(Check("no false discrepancies", clean,
                            f"discrepancies={r['discrepancies']}"))
    if "must_use_modes" in expect:
        for mode in expect["must_use_modes"]:
            checks.append(Check(f"issued {mode}", mode in outcome.modes,
                                f"modes={' -> '.join(outcome.modes) or '(none)'}"))
    if "must_not_be_empty" in expect:
        for key in expect["must_not_be_empty"]:
            checks.append(Check(f"{key} populated", bool(r.get(key)), f"{r.get(key)}"))
    if "terminated_reason" in expect:
        v = r.get("terminated_reason")
        checks.append(Check("termination", v == expect["terminated_reason"],
                            f"{v} (wanted {expect['terminated_reason']})"))
    if "max_questions_asked" in expect:
        v, want = r["questions_asked"], expect["max_questions_asked"]
        checks.append(Check("questions asked", v <= want, f"{v}, wanted <= {want}"))
    return checks


def render(outcomes: list[Outcome], provider: str) -> str:
    lines = [
        f"_Generated by `python eval/run.py --provider {provider}` at "
        f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}._",
        "",
        "| Scenario | Result | Score | Confidence | Alignment | Recommendation | Checks |",
        "|---|---|---|---|---|---|---|",
    ]
    for o in outcomes:
        if o.error:
            lines.append(f"| {o.scenario}. {o.title} | ERROR | - | - | - | - | {o.error} |")
            continue
        r = o.result or {}
        passed = sum(1 for c in o.checks if c.passed)
        lines.append(
            f"| {o.scenario}. {o.title} | {'PASS' if o.passed else 'FAIL'} | "
            f"{r['score']:.2f} | {r['confidence']:.2f} | {r['evidence_alignment']} | "
            f"{r['recommendation']} | {passed}/{len(o.checks)} |"
        )

    lines += ["", "### Per-check detail", ""]
    for o in outcomes:
        lines.append(f"**{o.scenario}. {o.title}** — modes: `{' → '.join(o.modes) or 'n/a'}`")
        lines.append("")
        if o.error:
            lines += [f"> Runner error: `{o.error}`", ""]
            continue
        for c in o.checks:
            lines.append(f"- {'PASS' if c.passed else 'FAIL'} · {c.name}: {c.detail}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the micro-viva evaluation scenarios.")
    ap.add_argument("--provider", default="fake",
                    choices=["fake", "gemini", "groq", "anthropic"])
    ap.add_argument("--scenario", help="run only this scenario id (a-e)")
    ap.add_argument("--write", action="store_true",
                    help="write the results table into evaluation.md between the markers")
    args = ap.parse_args()

    os.environ["LLM_PROVIDER"] = args.provider

    paths = sorted(SCENARIOS.glob("*.json"))
    if args.scenario:
        paths = [p for p in paths if p.name.startswith(args.scenario.lower())]
    if not paths:
        print("no scenarios found", file=sys.stderr)
        return 2

    outcomes = []
    for path in paths:
        outcome = run_scenario(path, args.provider)
        outcomes.append(outcome)
        status = "ERROR" if outcome.error else ("PASS" if outcome.passed else "FAIL")
        print(f"[{status}] {outcome.scenario}. {outcome.title}")
        for c in outcome.checks:
            print(f"        {'ok  ' if c.passed else 'FAIL'} {c.name}: {c.detail}")
        if outcome.error:
            print(f"        {outcome.error}")

    table = render(outcomes, args.provider)
    if args.write:
        target = ROOT / "evaluation.md"
        text = target.read_text(encoding="utf-8")
        start, end = "<!-- RESULTS:START -->", "<!-- RESULTS:END -->"
        head, _, rest = text.partition(start)
        _, _, tail = rest.partition(end)
        target.write_text(f"{head}{start}\n\n{table}\n\n{end}{tail}", encoding="utf-8")
        print(f"\nwrote results into {target.name}")

    failed = [o for o in outcomes if not o.passed]
    print(f"\n{len(outcomes) - len(failed)}/{len(outcomes)} scenarios passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
