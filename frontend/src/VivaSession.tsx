import { useState } from "react";
import type {
  Artifact, EvaluationSummary, Question, QuestionSpec, TopicMap,
} from "./api";

const MODE_COPY: Record<string, string> = {
  PIVOT: "Opening a new area",
  PROBE: "Drilling into your own words",
  ESCALATE: "Going harder — that was strong",
  CLARIFY: "Easing off to find the floor",
  CHALLENGE: "Checking a claim against the artifact",
};

const ALIGNMENT_TONE: Record<string, string> = {
  high: "text-emerald-300",
  medium: "text-amber-300",
  low: "text-red-300",
};

export function VivaSession({
  artifact, topicMap, question, spec, evaluation, progress, busy, demoAnswers, onAnswer,
}: {
  artifact: Artifact;
  topicMap: TopicMap | null;
  question: Question;
  spec: QuestionSpec | null;
  evaluation: EvaluationSummary | null;
  progress: { index: number; max: number } | null;
  busy: boolean;
  demoAnswers: { label: string; hint: string; text: string }[];
  onAnswer: (text: string) => void;
}) {
  const [text, setText] = useState("");

  function submit() {
    onAnswer(text);
    setText("");
  }

  return (
    <div className="grid gap-6 md:grid-cols-[1fr_260px]">
      <div>
        {/* What the previous answer was judged to be. Shown before the next question so the
            cause and the effect sit next to each other. */}
        {evaluation && (
          <div className="mb-5 rounded border border-edge bg-panel/60 px-4 py-3 text-sm">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
              <span className="text-xs uppercase tracking-wider text-muted">Previous answer</span>
              {evaluation.no_answer ? (
                <span className="text-muted">
                  no answer — recorded as absent, not as wrong
                </span>
              ) : (
                <>
                  <span>
                    understanding <b>{evaluation.understanding}</b>
                  </span>
                  <span>
                    artifact alignment{" "}
                    <b className={ALIGNMENT_TONE[evaluation.alignment]}>{evaluation.alignment}</b>
                  </span>
                  <span className="text-muted">
                    quality {evaluation.answer_quality.toFixed(2)}
                  </span>
                </>
              )}
            </div>
            {evaluation.flags.length > 0 && (
              <p className="mt-2 text-red-300">
                Not found in the artifact: <b>{evaluation.flags.join(", ")}</b>
                <span className="ml-1 text-xs text-red-200/60">
                  — flagged for review, not treated as proof of anything
                </span>
              </p>
            )}
          </div>
        )}

        <div className="flex items-baseline justify-between">
          <span className="text-xs uppercase tracking-wider text-muted">
            Question {progress?.index ?? 1} of up to {progress?.max ?? 5}
          </span>
          <span className="text-xs text-muted">
            {question.topic} · L{question.difficulty}
          </span>
        </div>

        <p className="mt-3 text-lg leading-relaxed">{question.text}</p>

        {question.degraded && (
          <p className="mt-2 text-xs text-amber-300/80">
            Generated from a template — the model call failed for this turn. The viva continues,
            and the final confidence is reduced to reflect it.
          </p>
        )}

        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
          }}
          disabled={busy}
          rows={7}
          placeholder="Answer in your own words…"
          className="mt-4 w-full resize-y rounded border border-edge bg-panel p-3 text-sm
                     outline-none transition focus:border-accent/60 disabled:opacity-50"
        />

        <div className="mt-3 flex items-center gap-3">
          <button
            onClick={submit}
            disabled={busy}
            className="rounded bg-accent px-4 py-2 text-sm font-medium text-ink transition
                       hover:brightness-110 disabled:opacity-40"
          >
            {busy ? "Evaluating…" : "Submit answer"}
          </button>
          <span className="text-xs text-muted">Ctrl/Cmd + Enter</span>
        </div>

        {/* D20: a reviewer should be able to feel the adaptivity without inventing technical
            answers first. Labelled as demo input rather than disguised. */}
        <div className="mt-6 rounded border border-dashed border-edge p-3">
          <p className="text-xs uppercase tracking-wider text-muted">
            Demo answers — for trying the engine, not real input
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {demoAnswers.map((d) => (
              <button
                key={d.label}
                disabled={busy}
                title={d.hint}
                onClick={() => setText(d.text)}
                className="rounded border border-edge px-2.5 py-1 text-xs text-muted transition
                           hover:border-accent hover:text-accent disabled:opacity-40"
              >
                {d.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <aside className="space-y-4 text-sm">
        <section className="rounded border border-edge bg-panel p-3">
          <h3 className="text-xs uppercase tracking-wider text-muted">Artifact</h3>
          <p className="mt-1.5 font-medium">{artifact.title}</p>
          <p className="mt-1 text-xs text-muted">{artifact.skills.join(" · ")}</p>
        </section>

        {/* The engine's reasoning, made visible. Adaptivity nobody can see is indistinguishable
            from five pre-generated questions. */}
        {spec && (
          <section className="rounded border border-accent/30 bg-accent/5 p-3">
            <h3 className="text-xs uppercase tracking-wider text-accent/80">
              Why this question?
            </h3>
            <p className="mt-1.5 font-medium">{MODE_COPY[spec.mode] ?? spec.mode}</p>
            <p className="mt-1 text-xs leading-relaxed text-muted">{spec.reason}</p>
            <p className="mt-2 font-mono text-[10px] text-muted">
              policy → {spec.mode} · {spec.topic} · L{spec.difficulty}
            </p>
          </section>
        )}

        {topicMap && (
          <section className="rounded border border-edge bg-panel p-3">
            <h3 className="text-xs uppercase tracking-wider text-muted">Areas found</h3>
            <ul className="mt-1.5 space-y-1 text-xs">
              {topicMap.areas.map((a) => (
                <li key={a.name} className="flex justify-between gap-2">
                  <span className={a.name === question.topic ? "text-accent" : ""}>{a.name}</span>
                  <span className="text-muted">{a.testability}</span>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-[11px] text-muted">
              Artifact detail: {(topicMap.detail_sufficiency * 100).toFixed(0)}%
            </p>
          </section>
        )}
      </aside>
    </div>
  );
}
