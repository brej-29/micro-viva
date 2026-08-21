import type { Artifact, VivaResult } from "./api";
import { RECOMMENDATION_COPY } from "./copy";
import { Check, Flag, Gauge, Minus, Restart, Target } from "./icons";

const TONE: Record<string, { text: string; border: string; bg: string }> = {
  ok: {
    text: "text-[var(--color-ok)]",
    border: "border-[color-mix(in_srgb,var(--color-ok)_35%,transparent)]",
    bg: "bg-[color-mix(in_srgb,var(--color-ok)_7%,transparent)]",
  },
  warn: {
    text: "text-[var(--color-warn)]",
    border: "border-[color-mix(in_srgb,var(--color-warn)_35%,transparent)]",
    bg: "bg-[color-mix(in_srgb,var(--color-warn)_7%,transparent)]",
  },
  risk: {
    text: "text-[var(--color-risk)]",
    border: "border-[color-mix(in_srgb,var(--color-risk)_35%,transparent)]",
    bg: "bg-[color-mix(in_srgb,var(--color-risk)_7%,transparent)]",
  },
  neutral: {
    text: "text-[var(--color-fg-muted)]",
    border: "border-[var(--color-hairline-strong)]",
    bg: "bg-[var(--color-surface)]",
  },
};

/**
 * Score and confidence, side by side, with the distinction spelled out.
 *
 * They are the two numbers the whole result model rests on, and the interface has to make it
 * obvious they are not the same thing — otherwise a reader averages them in their head, which is
 * exactly the collapse the design exists to prevent.
 */
function Meter({
  label,
  value,
  caption,
  icon,
}: {
  label: string;
  value: number;
  caption: string;
  icon: React.ReactNode;
}) {
  return (
    <div>
      <p className="eyebrow flex items-center gap-1.5">
        {icon} {label}
      </p>
      <p className="display mt-2 text-[2.9rem] leading-none text-[var(--color-fg)]">
        {value.toFixed(2)}
      </p>
      <div className="mt-3 h-[3px] w-full overflow-hidden rounded-full bg-[var(--color-hairline)]">
        <div
          className="h-full rounded-full bg-[var(--color-accent)] transition-[width] duration-700 ease-out"
          style={{ width: `${Math.max(value, 0.015) * 100}%` }}
        />
      </div>
      <p className="mt-2.5 max-w-[34ch] text-[12.5px] leading-relaxed text-[var(--color-fg-muted)]">
        {caption}
      </p>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="border-t border-[var(--color-hairline)] pt-3">
      <p className="eyebrow">{label}</p>
      <p className="mt-1 text-[14px] text-[var(--color-fg)]">{value}</p>
    </div>
  );
}

export function ResultReport({
  result,
  artifact,
  onRestart,
}: {
  result: VivaResult;
  artifact: Artifact | null;
  onRestart: () => void;
}) {
  const reco = RECOMMENDATION_COPY[result.recommendation];
  const tone = TONE[reco.tone];
  const declined = result.terminated_reason === "insufficient_artifact_detail";

  return (
    <div className="rise space-y-12 pb-16">
      {/* ── Verdict ──────────────────────────────────────────────────────── */}
      <header>
        <p className="eyebrow">Verification record</p>
        <h1 className="display mt-3 text-[clamp(2rem,4.5vw,2.9rem)] leading-tight text-[var(--color-fg)]">
          {result.capability}
        </h1>
        {artifact && (
          <p className="mt-1.5 text-[14px] text-[var(--color-fg-muted)]">{artifact.title}</p>
        )}

        <div className={`mt-6 border ${tone.border} ${tone.bg} px-5 py-4`}>
          <p className={`text-[16px] font-medium ${tone.text}`}>{reco.label}</p>
          <p className="mt-1.5 max-w-[70ch] text-[13.5px] leading-relaxed text-[var(--color-fg-muted)]">
            {reco.blurb}
          </p>
        </div>
      </header>

      {declined && (
        <section className="border border-[var(--color-hairline)] bg-[var(--color-surface)] p-5">
          <p className="text-[15px] text-[var(--color-fg)]">No viva was conducted.</p>
          <p className="mt-2 max-w-[72ch] text-[13.5px] leading-relaxed text-[var(--color-fg-muted)]">
            The artifact did not contain enough implementation detail to generate questions that
            test ownership. Asking generic questions and scoring the answers would have produced a
            number that means nothing, so the engine stopped instead. That refusal is the feature.
          </p>
        </section>
      )}

      {/* ── The two numbers ──────────────────────────────────────────────── */}
      {!declined && (
        <section className="grid gap-9 border-y border-[var(--color-hairline)] py-9 sm:grid-cols-2">
          <Meter
            label="Viva score"
            value={result.score}
            icon={<Target size={12} />}
            caption="How well the capability was demonstrated, weighted by the difficulty reached."
          />
          <Meter
            label="Confidence"
            value={result.confidence}
            icon={<Gauge size={12} />}
            caption="How sure we are that we measured it — from coverage, answer substance and artifact detail. Never from the score."
          />
        </section>
      )}

      <section className="grid gap-x-8 gap-y-5 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Evidence alignment" value={result.evidence_alignment} />
        <Stat
          label="Difficulty reached"
          value={result.max_difficulty_reached ? `L${result.max_difficulty_reached}` : "—"}
        />
        <Stat label="Technical reasoning" value={result.technical_reasoning} />
        <Stat label="Artifact understanding" value={result.artifact_understanding} />
      </section>

      {result.explanation && (
        <section>
          <p className="eyebrow">What happened</p>
          <p className="display mt-3 max-w-[62ch] text-[clamp(1.05rem,2vw,1.3rem)] leading-relaxed text-[var(--color-fg)]">
            {result.explanation}
          </p>
        </section>
      )}

      <section className="grid gap-9 sm:grid-cols-2">
        <div>
          <p className="eyebrow flex items-center gap-1.5">
            <Check size={12} /> Skills examined
          </p>
          <ul className="mt-3 space-y-1.5">
            {result.skills_verified.length ? (
              result.skills_verified.map((s) => (
                <li key={s} className="flex items-baseline gap-2 text-[14px]">
                  <Check size={13} className="shrink-0 text-[var(--color-ok)]" />
                  <span className="text-[var(--color-fg)]">{s}</span>
                </li>
              ))
            ) : (
              <li className="flex items-baseline gap-2 text-[13.5px] text-[var(--color-fg-faint)]">
                <Minus size={13} className="shrink-0" />
                Nothing was established firmly enough to list here.
              </li>
            )}
          </ul>
        </div>

        <div>
          <p className="eyebrow">Needs further evidence</p>
          <ul className="mt-3 space-y-1.5">
            {result.areas_needing_evidence.length ? (
              result.areas_needing_evidence.map((s) => (
                <li
                  key={s}
                  className="text-[13.5px] leading-relaxed text-[var(--color-fg-muted)]"
                >
                  {s}
                </li>
              ))
            ) : (
              <li className="text-[13.5px] text-[var(--color-fg-faint)]">—</li>
            )}
          </ul>
        </div>
      </section>

      {result.discrepancies.length > 0 && (
        <section className={`border ${TONE.warn.border} ${TONE.warn.bg} p-5`}>
          <p className="eyebrow flex items-center gap-1.5 text-[var(--color-warn)]">
            <Flag size={12} /> Claims not found in the artifact
          </p>
          <p className="mono mt-3 text-[14px] text-[var(--color-fg)]">
            {result.discrepancies.join(" · ")}
          </p>
          <p className="mt-3 max-w-[72ch] text-[12.5px] leading-relaxed text-[var(--color-fg-muted)]">
            These were described in the answers but do not appear anywhere in the artifact. That can
            be a legitimate omission from a one-paragraph summary — it is a flag for a human, not a
            verdict, and the engine deliberately does not decide which it is.
          </p>
        </section>
      )}

      {result.ai_fluency_signal !== "not_applicable" && (
        <section className="border border-[var(--color-hairline)] bg-[var(--color-surface)] p-5">
          <p className="eyebrow">AI provenance</p>
          <p className="mt-2.5 text-[14px] text-[var(--color-fg)]">
            Declared{" "}
            <span className="mono text-[13px]">{result.ai_usage_mode.replace(/_/g, "-")}</span> · AI
            fluency <span className="mono text-[13px]">{result.ai_fluency_signal}</span>
          </p>
          <p className="mt-2 max-w-[72ch] text-[12.5px] leading-relaxed text-[var(--color-fg-muted)]">
            Declared AI use never reduces the score — the scoring function does not take an AI-usage
            argument, so the penalty is not merely absent, it is unrepresentable. Heavy AI use plus a
            viva you can defend is read as fluency.
          </p>
        </section>
      )}

      <footer className="flex flex-wrap items-center justify-between gap-4 border-t border-[var(--color-hairline)] pt-5">
        <p className="mono max-w-[70ch] text-[10.5px] leading-relaxed text-[var(--color-fg-faint)]">
          {result.questions_asked} questions · {result.duration_s}s
          {result.degraded_turns > 0 && ` · ${result.degraded_turns} degraded`} ·{" "}
          {result.model_version} ·{" "}
          {Object.values(result.prompt_versions).join(" ")}
        </p>
        <button
          onClick={onRestart}
          className="mono inline-flex min-h-11 items-center gap-2 rounded-sm border border-[var(--color-hairline-strong)]
                     px-4 text-[12px] tracking-wide text-[var(--color-fg)] uppercase
                     transition-colors duration-200 hover:border-[var(--color-accent-dim)]
                     hover:text-[var(--color-accent)]"
        >
          <Restart size={14} />
          Run another
        </button>
      </footer>
    </div>
  );
}
