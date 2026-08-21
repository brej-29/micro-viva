import type { Artifact } from "./api";
import { ARTIFACT_NOTES, FALLBACK_NOTE, HOW_IT_WORKS } from "./copy";
import { ArrowRight, Layers, Target, Warning } from "./icons";

const AI_LABEL: Record<string, string> = {
  ai_assisted: "AI-assisted",
  ai_generated: "AI-generated",
  ai_dependent: "AI-dependent",
  not_specified: "",
};

const TONE_RING: Record<string, string> = {
  accent: "text-[var(--color-accent)] border-[var(--color-accent-dim)]",
  warn: "text-[var(--color-warn)] border-[color-mix(in_srgb,var(--color-warn)_35%,transparent)]",
  neutral: "text-[var(--color-fg-faint)] border-[var(--color-hairline-strong)]",
};

/** The loop, drawn. It is the whole product in six words, and a diagram lands faster than a
 *  paragraph — especially for the part people do not expect (the branch back). */
function LoopDiagram() {
  return (
    <svg
      viewBox="0 0 320 132"
      className="w-full max-w-[340px] text-[var(--color-fg-faint)]"
      role="img"
      aria-label="Read the artifact, ask a question, grade the answer, then either ask a harder question or finish."
    >
      <defs>
        <marker id="ar" markerWidth="7" markerHeight="7" refX="5.4" refY="3" orient="auto">
          <path d="M0,0 L6,3 L0,6 z" fill="currentColor" />
        </marker>
      </defs>
      {[
        { x: 4, label: "READ", sub: "artifact" },
        { x: 90, label: "ASK", sub: "question" },
        { x: 176, label: "GRADE", sub: "answer" },
      ].map((n) => (
        <g key={n.label}>
          <rect
            x={n.x}
            y={18}
            width={72}
            height={36}
            rx={3}
            fill="var(--color-raised)"
            stroke="var(--color-hairline-strong)"
          />
          <text
            x={n.x + 36}
            y={34}
            textAnchor="middle"
            className="mono"
            fontSize="9.5"
            fill="var(--color-fg)"
            letterSpacing="1.4"
          >
            {n.label}
          </text>
          <text
            x={n.x + 36}
            y={46}
            textAnchor="middle"
            className="mono"
            fontSize="8"
            fill="var(--color-fg-faint)"
          >
            {n.sub}
          </text>
        </g>
      ))}
      <path d="M78 36 H86" stroke="currentColor" markerEnd="url(#ar)" />
      <path d="M164 36 H172" stroke="currentColor" markerEnd="url(#ar)" />

      {/* the branch: this is the part worth drawing */}
      <path
        d="M248 36 H300 V96 H126 V60"
        stroke="var(--color-accent)"
        strokeDasharray="3 3"
        fill="none"
        markerEnd="url(#ar)"
        opacity={0.75}
      />
      <text
        x={214}
        y={110}
        textAnchor="middle"
        className="mono"
        fontSize="8.5"
        fill="var(--color-accent)"
        opacity={0.9}
      >
        policy decides what is next
      </text>

      <rect
        x={248}
        y={18}
        width={68}
        height={36}
        rx={3}
        fill="none"
        stroke="var(--color-hairline)"
        strokeDasharray="3 3"
      />
      <text
        x={282}
        y={40}
        textAnchor="middle"
        className="mono"
        fontSize="9.5"
        fill="var(--color-fg-muted)"
        letterSpacing="1.4"
      >
        REPORT
      </text>
    </svg>
  );
}

function ArtifactCard({
  artifact,
  busy,
  onStart,
}: {
  artifact: Artifact;
  busy: boolean;
  onStart: (a: Artifact) => void;
}) {
  const note = ARTIFACT_NOTES[artifact.id] ?? FALLBACK_NOTE;
  const ai = AI_LABEL[artifact.ai_usage_mode];

  return (
    <article className="group relative border-t border-[var(--color-hairline)] pt-6">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="display text-[26px] text-[var(--color-fg)]">{artifact.title}</h3>
        <span
          className={`mono rounded-sm border px-1.5 py-0.5 text-[10px] tracking-wider uppercase ${
            TONE_RING[note.tone]
          }`}
        >
          {note.tag}
        </span>
        {ai && (
          <span className="mono text-[10px] tracking-wider text-[var(--color-fg-faint)] uppercase">
            · {ai}
          </span>
        )}
      </div>

      <p className="mt-2 max-w-[62ch] text-[15px] text-[var(--color-fg-muted)]">{note.gist}</p>

      <dl className="mt-5 grid gap-x-8 gap-y-4 sm:grid-cols-2">
        <div>
          <dt className="eyebrow flex items-center gap-1.5">
            <Target size={12} /> Why it is here
          </dt>
          <dd className="mt-1.5 text-[13.5px] leading-relaxed text-[var(--color-fg-muted)]">
            {note.purpose}
          </dd>
        </div>
        <div>
          <dt className="eyebrow flex items-center gap-1.5">
            <Layers size={12} /> What to watch
          </dt>
          <dd className="mt-1.5 text-[13.5px] leading-relaxed text-[var(--color-fg-muted)]">
            {note.watchFor}
          </dd>
        </div>
      </dl>

      <div className="mt-5 flex flex-wrap items-center justify-between gap-4">
        <ul className="flex flex-wrap gap-1.5">
          {artifact.skills.map((s) => (
            <li
              key={s}
              className="mono rounded-sm bg-[var(--color-raised)] px-2 py-0.5 text-[11px] text-[var(--color-fg-muted)]"
            >
              {s}
            </li>
          ))}
        </ul>

        <button
          onClick={() => onStart(artifact)}
          disabled={busy}
          className="mono inline-flex min-h-11 shrink-0 items-center gap-2 rounded-sm border border-[var(--color-hairline-strong)]
                     px-4 text-[12px] tracking-wide text-[var(--color-fg)] uppercase
                     transition-colors duration-200 hover:border-[var(--color-accent-dim)]
                     hover:bg-[var(--color-raised)] hover:text-[var(--color-accent)]
                     disabled:cursor-not-allowed disabled:opacity-40"
        >
          Start viva
          <ArrowRight size={14} />
        </button>
      </div>
    </article>
  );
}

export function Home({
  artifacts,
  busy,
  onStart,
}: {
  artifacts: Artifact[];
  busy: boolean;
  onStart: (a: Artifact) => void;
}) {
  return (
    <div className="rise">
      {/* ── Hero ─────────────────────────────────────────────────────────── */}
      <section className="grid gap-10 pb-14 lg:grid-cols-[1.35fr_1fr] lg:items-end lg:gap-16">
        <div>
          <p className="eyebrow">Micro-viva · verification engine</p>
          <h1 className="display mt-4 max-w-[16ch] text-[clamp(2.6rem,6.2vw,4.4rem)] text-[var(--color-fg)]">
            It asks about <em className="text-[var(--color-accent)]">your</em> project, not about
            programming.
          </h1>
          <p className="mt-6 max-w-[58ch] text-[17px] leading-relaxed text-[var(--color-fg-muted)]">
            Anyone can say they built something. This is a short, adaptive technical viva that reads
            the artifact first, asks up to five questions that change based on how you answer, and
            checks every claim you make against the project itself.
          </p>
          <p className="mt-4 max-w-[58ch] text-[15px] leading-relaxed text-[var(--color-fg-faint)]">
            Not “what is React?”. More like{" "}
            <span className="text-[var(--color-fg-muted)] italic">
              “you said the token is checked in middleware — what happens when an expired one
              arrives there?”
            </span>
          </p>
        </div>

        <div className="lg:pb-3">
          <LoopDiagram />
        </div>
      </section>

      {/* ── The claim it makes about itself ──────────────────────────────── */}
      <section className="border-y border-[var(--color-hairline)] py-8">
        <p className="display max-w-[30ch] text-[clamp(1.4rem,2.6vw,1.9rem)] leading-snug text-[var(--color-fg)]">
          The model does language. The code makes the decisions.
        </p>
        <p className="mt-3 max-w-[70ch] text-[14.5px] leading-relaxed text-[var(--color-fg-muted)]">
          A language model reads the artifact, words the questions and grades the prose. It never
          chooses what to ask next, never decides whether a claim is supported, and never authors a
          number. Those live in three pure functions with no access to the model at all — enforced
          by a test that fails the build if anyone wires them together.
        </p>
      </section>

      {/* ── How it works ─────────────────────────────────────────────────── */}
      <section className="py-14">
        <h2 className="eyebrow">How a viva runs</h2>
        <div className="mt-7 grid gap-x-10 gap-y-9 sm:grid-cols-2">
          {HOW_IT_WORKS.map((s) => (
            <div key={s.step} className="flex gap-4">
              <span className="mono mt-1 text-[12px] text-[var(--color-accent)]">{s.step}</span>
              <div>
                <h3 className="text-[15px] font-medium text-[var(--color-fg)]">{s.title}</h3>
                <p className="mt-1.5 max-w-[46ch] text-[13.5px] leading-relaxed text-[var(--color-fg-muted)]">
                  {s.body}
                </p>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* ── Artifacts ────────────────────────────────────────────────────── */}
      <section className="pb-16">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="display text-[clamp(1.6rem,3vw,2.1rem)] text-[var(--color-fg)]">
              Pick something to be examined on
            </h2>
            <p className="mt-2 max-w-[64ch] text-[14.5px] text-[var(--color-fg-muted)]">
              Four projects, chosen to cover the interesting cases rather than to flatter the
              engine. You do not need to know them — each screen has demo answers you can fire to
              watch the questions adapt.
            </p>
          </div>
        </div>

        <div className="mt-10 space-y-10">
          {artifacts.map((a) => (
            <ArtifactCard key={a.id} artifact={a} busy={busy} onStart={onStart} />
          ))}
        </div>

        {artifacts.length === 0 && !busy && (
          <div className="mt-10 flex items-start gap-3 border border-[var(--color-hairline)] bg-[var(--color-surface)] p-5">
            <Warning className="mt-0.5 shrink-0 text-[var(--color-warn)]" />
            <div>
              <p className="text-[14px] text-[var(--color-fg)]">No artifacts loaded.</p>
              <p className="mono mt-1 text-[12px] text-[var(--color-fg-muted)]">
                Is the API running on :8000? Try{" "}
                <span className="text-[var(--color-fg)]">curl localhost:8000/api/health</span>
              </p>
            </div>
          </div>
        )}

        {busy && (
          <p className="mono mt-10 text-[12px] tracking-wide text-[var(--color-accent)] uppercase">
            <span className="pulse-soft">Reading the artifact…</span>
          </p>
        )}
      </section>
    </div>
  );
}
