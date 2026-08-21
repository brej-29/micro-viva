import { useEffect, useRef, useState } from "react";
import { demoAnswerFor } from "./api";
import type { Artifact, EvaluationSummary, Question, QuestionSpec, TopicMap } from "./api";
import { DIFFICULTY_COPY, MODE_COPY } from "./copy";
import { ArrowDown, ArrowRight, ArrowUp, Flag, Minus, Warning } from "./icons";
import { QuestionSkeleton, StagedProgress } from "./Progress";

const ALIGN_TONE: Record<string, string> = {
  high: "text-[var(--color-ok)]",
  medium: "text-[var(--color-warn)]",
  low: "text-[var(--color-risk)]",
};

/** Difficulty as five ticks. A number alone ("L3") means nothing to a first-time reader;
 *  the shape shows movement between questions at a glance. */
function DifficultyMeter({ level }: { level: number }) {
  return (
    <span
      className="inline-flex items-center gap-[3px]"
      title={`L${level} — ${DIFFICULTY_COPY[level] ?? ""}`}
    >
      {[1, 2, 3, 4, 5].map((n) => (
        <span
          key={n}
          className={`h-3 w-[3px] rounded-full transition-colors duration-300 ${
            n <= level ? "bg-[var(--color-accent)]" : "bg-[var(--color-hairline-strong)]"
          }`}
        />
      ))}
    </span>
  );
}

function ModeIcon({ mode }: { mode: string }) {
  if (mode === "ESCALATE") return <ArrowUp size={14} />;
  if (mode === "CLARIFY") return <ArrowDown size={14} />;
  if (mode === "CHALLENGE") return <Flag size={14} />;
  if (mode === "PIVOT") return <ArrowRight size={14} />;
  return <Minus size={14} />;
}

/** The engine's reasoning, shown rather than described.
 *
 *  This panel is the most important thing on the screen. Adaptivity that a reviewer cannot see is
 *  indistinguishable from five questions generated up front, so the QuestionSpec the policy
 *  produced — the same object the backend tests assert on — is surfaced verbatim. */
function WhyThisQuestion({ spec }: { spec: QuestionSpec }) {
  const copy = MODE_COPY[spec.mode] ?? { label: spec.mode, blurb: "" };
  const isChallenge = spec.mode === "CHALLENGE";

  return (
    <section
      className={`rise border-l-2 pl-4 ${
        isChallenge ? "border-[var(--color-risk)]" : "border-[var(--color-accent-dim)]"
      }`}
    >
      <p className="eyebrow flex items-center gap-1.5">
        <ModeIcon mode={spec.mode} /> Why this question
      </p>
      <p
        className={`mt-2 text-[14px] font-medium ${
          isChallenge ? "text-[var(--color-risk)]" : "text-[var(--color-accent)]"
        }`}
      >
        {copy.label}
      </p>
      <p className="mt-1 text-[13px] leading-relaxed text-[var(--color-fg-muted)]">{spec.reason}</p>
      <p className="mono mt-3 text-[10.5px] tracking-wide text-[var(--color-fg-faint)]">
        policy → {spec.mode} · {spec.topic} · L{spec.difficulty}
      </p>
    </section>
  );
}

function PreviousAnswer({ evaluation }: { evaluation: EvaluationSummary }) {
  if (evaluation.no_answer) {
    return (
      <div className="rise border border-[var(--color-hairline)] bg-[var(--color-surface)] px-4 py-3">
        <p className="eyebrow">Your last answer</p>
        <p className="mt-1.5 text-[13.5px] text-[var(--color-fg-muted)]">
          Recorded as <span className="text-[var(--color-fg)]">no answer</span> — absent, not wrong.
          It is excluded from the score, and lowers confidence instead.
        </p>
      </div>
    );
  }

  return (
    <div className="rise border border-[var(--color-hairline)] bg-[var(--color-surface)] px-4 py-3">
      <p className="eyebrow">Your last answer</p>
      <dl className="mt-2 flex flex-wrap gap-x-7 gap-y-1.5 text-[13.5px]">
        <div className="flex gap-2">
          <dt className="text-[var(--color-fg-faint)]">Understanding</dt>
          <dd className="font-medium text-[var(--color-fg)]">{evaluation.understanding}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="text-[var(--color-fg-faint)]">Artifact alignment</dt>
          <dd className={`font-medium ${ALIGN_TONE[evaluation.alignment]}`}>
            {evaluation.alignment}
          </dd>
        </div>
        <div className="flex gap-2">
          <dt className="text-[var(--color-fg-faint)]">Quality</dt>
          <dd className="mono text-[var(--color-fg-muted)]">
            {evaluation.answer_quality.toFixed(2)}
          </dd>
        </div>
      </dl>

      {evaluation.flags.length > 0 && (
        <p className="mt-3 flex items-start gap-2 border-t border-[var(--color-hairline)] pt-3 text-[13px]">
          <Flag size={14} className="mt-0.5 shrink-0 text-[var(--color-risk)]" />
          <span>
            <span className="text-[var(--color-risk)]">Not found in the artifact:</span>{" "}
            <span className="mono text-[var(--color-fg)]">{evaluation.flags.join(", ")}</span>
            <span className="mt-0.5 block text-[12px] text-[var(--color-fg-faint)]">
              Flagged for a human to look at. A real project can legitimately contain something its
              one-paragraph summary left out.
            </span>
          </span>
        </p>
      )}
    </div>
  );
}

export function VivaSession({
  artifact,
  topicMap,
  question,
  spec,
  evaluation,
  progress,
  busy,
  pendingAnswer,
  answerStages,
  demoAnswers,
  onAnswer,
}: {
  artifact: Artifact;
  topicMap: TopicMap | null;
  question: Question;
  spec: QuestionSpec | null;
  evaluation: EvaluationSummary | null;
  progress: { index: number; max: number } | null;
  busy: boolean;
  pendingAnswer?: string | null;
  answerStages: string[];
  demoAnswers: { label: string; hint: string; byTopic: Record<string, string>; fallback: string }[];
  onAnswer: (text: string) => void;
}) {
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const index = progress?.index ?? 1;

  // Focus the answer box on each new question: this screen has exactly one job at a time.
  useEffect(() => {
    box.current?.focus();
  }, [question.text]);

  function submit() {
    if (busy) return;
    onAnswer(text);
    setText("");
  }

  const tested = new Set<string>([question.topic]);

  // `!= null` on purpose: it catches undefined too. A stricter `!== null` crashed here when a
  // hot reload handed the component state from before this prop existed.
  if (pendingAnswer != null) {
    return (
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_260px] lg:gap-14">
        <div className="min-w-0">
          <p className="eyebrow">Question {index} · your answer</p>
          <blockquote className="mono mt-3 border-l-2 border-[var(--color-hairline-strong)] pl-4
                                 text-[13.5px] leading-relaxed text-[var(--color-fg-muted)]">
            {pendingAnswer.trim() || "(no answer given)"}
          </blockquote>

          <div className="mt-8 border-l-2 border-[var(--color-accent-dim)] pl-4">
            <StagedProgress stages={answerStages} />
          </div>

          <div className="mt-9">
            <p className="eyebrow">Next question</p>
            <div className="mt-3">
              <QuestionSkeleton />
            </div>
          </div>
        </div>

        <aside className="space-y-7 lg:border-l lg:border-[var(--color-hairline)] lg:pl-8">
          <section>
            <p className="eyebrow">Under examination</p>
            <p className="mt-2 text-[14px] font-medium text-[var(--color-fg)]">{artifact.title}</p>
          </section>
          <p className="text-[12.5px] leading-relaxed text-[var(--color-fg-faint)]">
            Two model calls run per answer — one to grade it, one to write what comes next — so
            this takes a few seconds. Your session is on the server; nothing is lost if you wait.
          </p>
        </aside>
      </div>
    );
  }

  return (
    <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_260px] lg:gap-14">
      <div className="min-w-0">
        {evaluation && <PreviousAnswer evaluation={evaluation} />}

        <div className={evaluation ? "mt-9" : ""}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="eyebrow">
              Question {index} of up to {progress?.max ?? 5}
            </p>
            <div className="flex items-center gap-3">
              <span className="mono text-[11px] tracking-wide text-[var(--color-fg-muted)]">
                {question.topic}
              </span>
              <DifficultyMeter level={question.difficulty} />
              <span className="mono text-[11px] text-[var(--color-fg-faint)]">
                {DIFFICULTY_COPY[question.difficulty]}
              </span>
            </div>
          </div>

          <h2
            key={question.text}
            className="rise display mt-5 text-[clamp(1.5rem,3.4vw,2.05rem)] leading-[1.25] text-[var(--color-fg)]"
          >
            {question.text}
          </h2>

          {question.degraded && (
            <p className="mt-3 flex items-start gap-2 text-[12.5px] text-[var(--color-warn)]">
              <Warning size={14} className="mt-0.5 shrink-0" />
              <span>
                Templated fallback — the model call failed for this turn. The viva continues, and
                the final confidence is reduced to reflect it.
              </span>
            </p>
          )}
        </div>

        <div className="mt-7">
          <label htmlFor="answer" className="eyebrow">
            Your answer
          </label>
          <textarea
            id="answer"
            ref={box}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
            }}
            disabled={busy}
            rows={8}
            placeholder="Explain it the way you would to a colleague who is about to work on this code."
            /* 16px on mobile: anything smaller makes iOS zoom the viewport on focus. */
            className="mono mt-2 w-full resize-y rounded-sm border border-[var(--color-hairline)]
                       bg-[var(--color-surface)] p-4 text-[16px] leading-relaxed sm:text-[13.5px]
                       text-[var(--color-fg)] placeholder:text-[var(--color-fg-faint)]
                       transition-colors duration-200 outline-none
                       focus:border-[var(--color-accent-dim)] disabled:opacity-50"
          />

          <div className="mt-3 flex flex-wrap items-center gap-4">
            <button
              onClick={submit}
              disabled={busy}
              className="mono inline-flex min-h-11 items-center gap-2 rounded-sm bg-[var(--color-accent)]
                         px-4 py-2.5 text-[12px] tracking-wide text-[var(--color-accent-ink)]
                         uppercase transition-all duration-200 hover:brightness-110
                         active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-40"
            >
              {busy ? <span className="pulse-soft">Evaluating…</span> : "Submit answer"}
              {!busy && <ArrowRight size={14} />}
            </button>
            <span className="mono text-[11px] text-[var(--color-fg-faint)]">⌘/Ctrl + Enter</span>
          </div>
        </div>

        {/* Demo affordances, labelled as such. A reviewer should be able to feel the adaptivity
            without first inventing plausible technical answers — but disguising them as real
            input would cost more than it earned. */}
        <div className="mt-9 border-t border-dashed border-[var(--color-hairline)] pt-5">
          <p className="eyebrow">Demo answers — for trying the engine, not real input</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {demoAnswers.map((d) => (
              <button
                key={d.label}
                disabled={busy}
                title={d.hint}
                onClick={() => {
                  setText(demoAnswerFor(d, question.topic));
                  box.current?.focus();
                }}
                className="mono min-h-11 rounded-sm border border-[var(--color-hairline-strong)] px-3 py-1.5
                           text-[11.5px] text-[var(--color-fg-muted)] transition-colors duration-200
                           hover:border-[var(--color-accent-dim)] hover:text-[var(--color-accent)]
                           disabled:opacity-40"
              >
                {d.label}
              </button>
            ))}
          </div>
          <p className="mt-2 text-[12px] text-[var(--color-fg-faint)]">
            Try <span className="text-[var(--color-fg-muted)]">Unsupported claim</span> — it names
            Kafka, which is not in this project.
          </p>
        </div>
      </div>

      {/* ── Rail ─────────────────────────────────────────────────────────── */}
      <aside className="space-y-7 lg:border-l lg:border-[var(--color-hairline)] lg:pl-8">
        {spec && <WhyThisQuestion spec={spec} />}

        <section>
          <p className="eyebrow">Under examination</p>
          <p className="mt-2 text-[14px] font-medium text-[var(--color-fg)]">{artifact.title}</p>
          <ul className="mono mt-2 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-[var(--color-fg-faint)]">
            {artifact.skills.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </section>

        {topicMap && (
          <section>
            <p className="eyebrow">Areas found in the artifact</p>
            <ul className="mt-2.5 space-y-1.5">
              {topicMap.areas.map((a) => {
                const active = tested.has(a.name);
                return (
                  <li key={a.name} className="flex items-baseline justify-between gap-3 text-[12.5px]">
                    <span
                      className={
                        active
                          ? "text-[var(--color-accent)]"
                          : "text-[var(--color-fg-muted)]"
                      }
                    >
                      {active && <span className="mono mr-1 text-[10px]">▸</span>}
                      {a.name}
                    </span>
                    <span className="mono shrink-0 text-[10.5px] text-[var(--color-fg-faint)]">
                      {a.testability}
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="mono mt-3 text-[10.5px] text-[var(--color-fg-faint)]">
              artifact detail {(topicMap.detail_sufficiency * 100).toFixed(0)}%
            </p>
          </section>
        )}
      </aside>
    </div>
  );
}
