import type { Artifact, VivaResult } from "./api";

const RECOMMENDATION_COPY: Record<string, { label: string; tone: string; blurb: string }> = {
  V3_candidate: {
    label: "V3 candidate", tone: "text-emerald-300 border-emerald-800/60 bg-emerald-950/30",
    blurb: "Demonstrated ownership at depth, with enough coverage to be confident about it.",
  },
  V2_candidate: {
    label: "V2 candidate", tone: "text-teal-300 border-teal-800/60 bg-teal-950/30",
    blurb: "Solid understanding shown, but not yet at the depth or breadth for the top band.",
  },
  needs_review: {
    label: "Needs review", tone: "text-amber-300 border-amber-800/60 bg-amber-950/30",
    blurb: "Something here needs a human: either the depth was not shown, or a claim did not " +
           "match the artifact.",
  },
  insufficient_evidence: {
    label: "Insufficient evidence", tone: "text-slate-300 border-slate-700 bg-slate-900/50",
    blurb: "Not enough was measured to say anything. This is a statement about the viva, not " +
           "about the candidate.",
  },
};

function Meter({ label, value, hint }: { label: string; value: number; hint: string }) {
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="text-xs uppercase tracking-wider text-muted">{label}</span>
        <span className="font-mono text-lg">{value.toFixed(2)}</span>
      </div>
      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-edge">
        <div className="h-full rounded-full bg-accent" style={{ width: `${value * 100}%` }} />
      </div>
      <p className="mt-1.5 text-[11px] leading-snug text-muted">{hint}</p>
    </div>
  );
}

export function ResultReport({
  result, artifact, onRestart,
}: {
  result: VivaResult;
  artifact: Artifact | null;
  onRestart: () => void;
}) {
  const reco = RECOMMENDATION_COPY[result.recommendation];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xs uppercase tracking-wider text-muted">Verification summary</h2>
        <p className="mt-1 text-xl font-medium">{result.capability}</p>
        {artifact && <p className="text-sm text-muted">{artifact.title}</p>}
      </div>

      <div className={`rounded-lg border px-4 py-3 ${reco.tone}`}>
        <p className="font-medium">{reco.label}</p>
        <p className="mt-1 text-sm opacity-80">{reco.blurb}</p>
      </div>

      {result.terminated_reason === "insufficient_artifact_detail" && (
        <div className="rounded border border-edge bg-panel p-4 text-sm">
          <p className="font-medium">No viva was conducted.</p>
          <p className="mt-1 text-muted">
            The artifact did not contain enough implementation detail to generate questions that
            test ownership. Asking generic questions and scoring the answers would have produced
            a number that means nothing, so the engine stopped instead.
          </p>
        </div>
      )}

      {/* The two numbers, side by side, with the distinction spelled out. This separation is the
          central design decision of the scoring model. */}
      <div className="grid gap-5 rounded-lg border border-edge bg-panel p-4 sm:grid-cols-2">
        <Meter label="Viva score" value={result.score}
               hint="How well the capability was demonstrated." />
        <Meter label="Confidence" value={result.confidence}
               hint="How sure we are that we measured it. Computed from coverage, depth of
                     answers and artifact detail — never from the score." />
      </div>

      <div className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
        {[
          ["Evidence alignment", result.evidence_alignment],
          ["Difficulty reached", `L${result.max_difficulty_reached}`],
          ["Technical reasoning", result.technical_reasoning],
          ["Artifact understanding", result.artifact_understanding],
        ].map(([label, value]) => (
          <div key={label} className="rounded border border-edge bg-panel px-3 py-2">
            <p className="text-[11px] uppercase tracking-wider text-muted">{label}</p>
            <p className="mt-0.5 font-medium">{value}</p>
          </div>
        ))}
      </div>

      {result.explanation && (
        <p className="rounded border border-edge bg-panel p-4 text-sm leading-relaxed">
          {result.explanation}
        </p>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <section>
          <h3 className="text-xs uppercase tracking-wider text-muted">Skills examined</h3>
          <ul className="mt-2 space-y-1 text-sm">
            {(result.skills_verified.length ? result.skills_verified : ["—"]).map((s) => (
              <li key={s}>{result.skills_verified.length ? `✓ ${s}` : s}</li>
            ))}
          </ul>
        </section>
        <section>
          <h3 className="text-xs uppercase tracking-wider text-muted">Needs further evidence</h3>
          <ul className="mt-2 space-y-1 text-sm text-muted">
            {(result.areas_needing_evidence.length ? result.areas_needing_evidence : ["—"])
              .map((s) => <li key={s}>{s}</li>)}
          </ul>
        </section>
      </div>

      {result.discrepancies.length > 0 && (
        <section className="rounded border border-amber-900/50 bg-amber-950/20 p-4 text-sm">
          <h3 className="text-xs uppercase tracking-wider text-amber-300">
            Claims not found in the artifact
          </h3>
          <p className="mt-2">{result.discrepancies.join(", ")}</p>
          <p className="mt-2 text-xs text-amber-200/60">
            These were described in the answers but do not appear in the artifact. That can be a
            legitimate omission from the artifact summary — it is a flag for a human, not a
            verdict.
          </p>
        </section>
      )}

      {result.ai_fluency_signal !== "not_applicable" && (
        <section className="rounded border border-edge bg-panel p-4 text-sm">
          <h3 className="text-xs uppercase tracking-wider text-muted">AI provenance</h3>
          <p className="mt-2">
            Declared: <b>{result.ai_usage_mode.replace("_", "-")}</b> · AI-fluency signal:{" "}
            <b>{result.ai_fluency_signal}</b>
          </p>
          <p className="mt-1.5 text-xs text-muted">
            Declared AI use never reduces the score. Heavy AI use plus a strong viva is read as
            fluency — the ability to direct a tool and still understand the result.
          </p>
        </section>
      )}

      <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-edge
                         pt-4 text-[11px] text-muted">
        <span className="font-mono">
          {result.questions_asked} questions · {result.duration_s}s ·{" "}
          {result.degraded_turns > 0 && `${result.degraded_turns} degraded · `}
          {result.model_version} ·{" "}
          {Object.entries(result.prompt_versions).map(([, v]) => v).join(" ")}
        </span>
        <button
          onClick={onRestart}
          className="rounded border border-edge px-3 py-1.5 transition hover:border-accent
                     hover:text-accent"
        >
          Run another
        </button>
      </footer>
    </div>
  );
}
