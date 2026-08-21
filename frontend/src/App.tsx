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
  type AnswerResponse, type Artifact, type EvaluationSummary,
  type Question, type QuestionSpec, type TopicMap, type VivaResult,
} from "./api";
import { ArtifactPicker } from "./ArtifactPicker";
import { ResultReport } from "./ResultReport";
import { VivaSession } from "./VivaSession";

type Phase = "picking" | "viva" | "done";

interface State {
  phase: Phase;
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
  error: string | null;
}

type Action =
  | { type: "artifacts"; artifacts: Artifact[] }
  | { type: "busy" }
  | { type: "error"; message: string }
  | { type: "started"; artifact: Artifact; topicMap: TopicMap; sessionId: string;
      question: Question | null; progress: State["progress"]; result: VivaResult | null }
  | { type: "answered"; response: AnswerResponse }
  | { type: "reset" };

const initial: State = {
  phase: "picking", artifacts: [], artifact: null, topicMap: null, sessionId: null,
  question: null, spec: null, lastEvaluation: null, progress: null, result: null,
  busy: false, error: null,
};

/** The viva is a state machine on the backend; mirroring that here keeps the two in step. */
function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "artifacts":
      return { ...state, artifacts: action.artifacts };
    case "busy":
      return { ...state, busy: true, error: null };
    case "error":
      return { ...state, busy: false, error: action.message };
    case "started":
      return {
        ...state, busy: false, error: null,
        artifact: action.artifact, topicMap: action.topicMap, sessionId: action.sessionId,
        question: action.question, progress: action.progress, result: action.result,
        spec: null, lastEvaluation: null,
        phase: action.question ? "viva" : "done",
      };
    case "answered":
      return {
        ...state, busy: false, error: null,
        lastEvaluation: action.response.evaluation,
        question: action.response.question,
        spec: action.response.spec,
        progress: action.response.progress,
        result: action.response.result,
        phase: action.response.status === "active" ? "viva" : "done",
      };
    case "reset":
      return { ...initial, artifacts: state.artifacts };
  }
}

export default function App() {
  const [state, dispatch] = useReducer(reducer, initial);

  useEffect(() => {
    api.artifacts()
      .then((artifacts) => dispatch({ type: "artifacts", artifacts }))
      .catch((e) => dispatch({ type: "error", message: `Cannot reach the API: ${e.message}` }));
  }, []);

  async function start(artifact: Artifact) {
    dispatch({ type: "busy" });
    try {
      const r = await api.start(artifact.id);
      dispatch({
        type: "started", artifact: r.artifact, topicMap: r.topic_map, sessionId: r.session_id,
        question: r.question, progress: r.progress, result: r.result,
      });
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  }

  async function answer(text: string) {
    if (!state.sessionId) return;
    dispatch({ type: "busy" });
    try {
      dispatch({ type: "answered", response: await api.answer(state.sessionId, text) });
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  }

  return (
    <div className="min-h-full">
      <header className="border-b border-edge">
        <div className="mx-auto flex max-w-4xl items-baseline justify-between px-6 py-4">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">micro-viva</h1>
            <p className="text-xs text-muted">
              Artifact-grounded adaptive verification · Gurukul Code VERIFY track
            </p>
          </div>
          {state.phase !== "picking" && (
            <button
              onClick={() => dispatch({ type: "reset" })}
              className="rounded border border-edge px-3 py-1.5 text-xs text-muted
                         transition hover:border-accent hover:text-accent"
            >
              New viva
            </button>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-8">
        {state.error && (
          <div className="mb-6 rounded border border-red-900/60 bg-red-950/40 px-4 py-3 text-sm">
            <span className="font-medium text-red-300">Something went wrong.</span>{" "}
            <span className="text-red-200/80">{state.error}</span>
            <p className="mt-1 text-xs text-red-200/50">
              The session state is on the server, so retrying the same action is safe.
            </p>
          </div>
        )}

        {state.phase === "picking" && (
          <ArtifactPicker artifacts={state.artifacts} busy={state.busy} onStart={start} />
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
    </div>
  );
}
