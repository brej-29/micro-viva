import type { Artifact, DraftArtifact } from "./api";
import { HOW_IT_WORKS } from "./copy";
import { Intake } from "./Intake";
import { StagedProgress, START_STAGES } from "./Progress";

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

export function Home({
  artifacts,
  busy,
  setBusy,
  onStartArtifact,
  onStartDraft,
}: {
  artifacts: Artifact[];
  busy: boolean;
  setBusy: (b: boolean) => void;
  onStartArtifact: (a: Artifact) => void;
  onStartDraft: (d: DraftArtifact) => void;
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

      <Intake
        artifacts={artifacts}
        busy={busy}
        setBusy={setBusy}
        onStartArtifact={onStartArtifact}
        onStartDraft={onStartDraft}
      />

      {busy && (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t border-[var(--color-hairline)] bg-[var(--color-surface)]">
          <div className="mx-auto max-w-5xl px-6 py-4">
            <StagedProgress stages={START_STAGES} />
          </div>
        </div>
      )}

    </div>
  );
}
