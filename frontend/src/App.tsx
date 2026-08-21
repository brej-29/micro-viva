/**
 * The whole UI. Three screens driven by session status, no router.
 *
 * The one non-obvious design choice: the "why this question?" panel. The engine's adaptivity is
 * its whole point, and adaptivity that a reviewer cannot see is indistinguishable from five
 * pre-generated questions. So every question shows the QuestionSpec the policy produced — mode,
 * difficulty and the reason — which is the same object the backend tests assert on.
 */

import { useEffect, useReducer } from "react";
import {
  api, DEMO_ANSWERS,
  type AnswerResponse, type Artifact, type DraftArtifact, type EvaluationSummary, type Health,
  type Question, type QuestionSpec, type TopicMap, type VivaResult,
} from "./api";
import { Home } from "./Home";
import { ResultReport } from "./ResultReport";
import { ANSWER_STAGES } from "./Progress";
import { VivaSession } from "./VivaSession";

type Phase = "picking" | "viva" | "done";

interface State {
  phase: Phase;
  health: Health | null;
  artifacts: Artifact[];
  artifact: Artifact | null;
  topicMap: TopicMap | null;
  sessionId: string | null;
  question: Question | null;
  spec: QuestionSpec | null;
  lastEvaluation: EvaluationSummary | null;
  progress: { index: number; max: number } | null;
  result: VivaResult | null;
  busy: boolean;
  /** The answer currently being graded. Shown immediately so the click has a visible effect
   *  instead of a spinner appearing over an unchanged screen for ten seconds. */
  pendingAnswer: string | null;
  error: string | null;
}

type Action =
  | { type: "health"; health: Health }
  | { type: "artifacts"; artifacts: Artifact[] }
  | { type: "busy" }
  | { type: "idle" }
  | { type: "error"; message: string }
  | { type: "started"; artifact: Artifact; topicMap: TopicMap; sessionId: string;
      spec: QuestionSpec | null; question: Question | null;
      progress: State["progress"]; result: VivaResult | null }
  | { type: "submitting"; answer: string }
  | { type: "answered"; response: AnswerResponse }
  | { type: "reset" };

const initial: State = {
  phase: "picking", health: null, artifacts: [], artifact: null, topicMap: null, sessionId: null,
  question: null, spec: null, lastEvaluation: null, progress: null, result: null,
  busy: false, pendingAnswer: null, error: null,
};

/** The viva is a state machine on the backend; mirroring that here keeps the two in step. */
function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "health":
      return { ...state, health: action.health };
    case "artifacts":
      return { ...state, artifacts: action.artifacts };
    case "busy":
      return { ...state, busy: true, error: null };
    case "idle":
      return { ...state, busy: false };
    case "error":
      return { ...state, busy: false, pendingAnswer: null, error: action.message };
    case "started":
      return {
        ...state, busy: false, error: null,
        artifact: action.artifact, topicMap: action.topicMap, sessionId: action.sessionId,
        question: action.question, progress: action.progress, result: action.result,
        spec: action.spec, lastEvaluation: null,
        phase: action.question ? "viva" : "done",
      };
    case "submitting":
      return { ...state, busy: true, error: null, pendingAnswer: action.answer };
    case "answered":
      return {
        ...state, busy: false, error: null, pendingAnswer: null,
        lastEvaluation: action.response.evaluation,
        question: action.response.question,
        spec: action.response.spec,
        progress: action.response.progress,
        result: action.response.result,
        phase: action.response.status === "active" ? "viva" : "done",
      };
    case "reset":
      return { ...initial, artifacts: state.artifacts, health: state.health };
  }
}

export default function App() {
  const [state, dispatch] = useReducer(reducer, initial);

  useEffect(() => {
    api.artifacts()
      .then((artifacts) => dispatch({ type: "artifacts", artifacts }))
      .catch((e) => dispatch({ type: "error", message: `Cannot reach the API: ${e.message}` }));
    // Best-effort: a missing health endpoint should not blank the page.
    api.health().then((health) => dispatch({ type: "health", health })).catch(() => {});
  }, []);

  async function start(target: Artifact | DraftArtifact) {
    dispatch({ type: "busy" });
    try {
      // A seeded artifact goes by id; a draft from the CV parser or the form goes inline.
      const r = await api.start("files" in target ? target.id : (target as DraftArtifact));
      dispatch({
        type: "started", artifact: r.artifact, topicMap: r.topic_map, sessionId: r.session_id,
        spec: r.spec, question: r.question, progress: r.progress, result: r.result,
      });
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  }

  async function answer(text: string) {
    if (!state.sessionId) return;
    dispatch({ type: "submitting", answer: text });
    try {
      dispatch({ type: "answered", response: await api.answer(state.sessionId, text) });
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  }

  const degraded = state.health && !state.health.provider_ok;

  return (
    <div className="flex min-h-full flex-1 flex-col">
      <header className="sticky top-0 z-20 border-b border-[var(--color-hairline)] bg-[color-mix(in_srgb,var(--color-ink)_88%,transparent)] backdrop-blur-sm">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-6 py-3.5">
          <a
            href="/"
            onClick={(e) => {
              e.preventDefault();
              dispatch({ type: "reset" });
            }}
            className="group flex items-baseline gap-2.5"
          >
            <span className="display text-[19px] text-[var(--color-fg)]">micro-viva</span>
            <span className="mono hidden text-[10px] tracking-wider text-[var(--color-fg-faint)] uppercase sm:inline">
              verification engine
            </span>
          </a>

          <div className="flex items-center gap-4">
            {state.health && (
              <span
                title={state.health.provider_detail}
                className="mono hidden items-center gap-1.5 text-[10.5px] tracking-wide text-[var(--color-fg-faint)] sm:inline-flex"
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    degraded ? "bg-[var(--color-warn)]" : "bg-[var(--color-ok)]"
                  }`}
                />
                {state.health.provider}
              </span>
            )}
            {state.phase !== "picking" && (
              <button
                onClick={() => dispatch({ type: "reset" })}
                className="mono inline-flex min-h-11 items-center rounded-sm border border-[var(--color-hairline-strong)]
                           px-3 text-[11px] tracking-wide text-[var(--color-fg-muted)] uppercase
                           transition-colors duration-200 hover:border-[var(--color-accent-dim)]
                           hover:text-[var(--color-accent)]"
              >
                New viva
              </button>
            )}
          </div>
        </div>
      </header>

      {degraded && (
        <div className="border-b border-[color-mix(in_srgb,var(--color-warn)_30%,transparent)] bg-[color-mix(in_srgb,var(--color-warn)_8%,transparent)]">
          <p className="mx-auto max-w-5xl px-6 py-2 text-[12.5px] text-[var(--color-warn)]">
            The model provider is unreachable, so every question will be a template and no answer
            can be graded.{" "}
            <span className="mono text-[11.5px] opacity-80">{state.health?.provider_detail}</span>
          </p>
        </div>
      )}

      <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10">
        {state.error && (
          <div className="mb-8 border border-[color-mix(in_srgb,var(--color-risk)_35%,transparent)] bg-[color-mix(in_srgb,var(--color-risk)_7%,transparent)] px-4 py-3">
            <p className="text-[14px] text-[var(--color-risk)]">Something went wrong.</p>
            <p className="mono mt-1 text-[12px] text-[var(--color-fg-muted)]">{state.error}</p>
            <p className="mt-1.5 text-[12px] text-[var(--color-fg-faint)]">
              Session state lives on the server, so retrying the same action is safe.
            </p>
          </div>
        )}

        {state.phase === "picking" && (
          <Home
            artifacts={state.artifacts}
            busy={state.busy}
            setBusy={(b) => dispatch({ type: b ? "busy" : "idle" })}
            onStartArtifact={start}
            onStartDraft={start}
          />
        )}

        {state.phase === "viva" && state.artifact && state.question && (
          <VivaSession
            artifact={state.artifact}
            topicMap={state.topicMap}
            question={state.question}
            spec={state.spec}
            evaluation={state.lastEvaluation}
            progress={state.progress}
            busy={state.busy}
            pendingAnswer={state.pendingAnswer}
            answerStages={ANSWER_STAGES}
            demoAnswers={DEMO_ANSWERS}
            onAnswer={answer}
          />
        )}

        {state.phase === "done" && state.result && (
          <ResultReport
            result={state.result}
            artifact={state.artifact}
            onRestart={() => dispatch({ type: "reset" })}
          />
        )}
      </main>

      <footer className="border-t border-[var(--color-hairline)]">
        <p className="mx-auto max-w-5xl px-6 py-5 text-[12px] text-[var(--color-fg-faint)]">
          Built for the Gurukul Code take-home — VERIFY track. The adaptive policy, the scoring and
          the claim-matching are pure functions with no access to the model.
        </p>
      </footer>
    </div>
  );
}
