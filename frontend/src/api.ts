/**
 * API client and types, mirroring backend/app/models.py.
 *
 * Hand-written rather than generated from the OpenAPI schema: three endpoints do not justify a
 * codegen step in the build, and a reviewer reading this file learns the whole contract in one
 * screen. Generating them would be the right call once the surface grows.
 */

export type Understanding = "weak" | "partial" | "strong";
export type AlignmentLevel = "low" | "medium" | "high";
export type QuestionMode = "PROBE" | "ESCALATE" | "CLARIFY" | "PIVOT" | "CHALLENGE";
export type SessionStatus = "active" | "complete" | "terminated_early";
export type Recommendation =
  | "V3_candidate" | "V2_candidate" | "needs_review" | "insufficient_evidence";

export interface Artifact {
  id: string;
  title: string;
  description: string;
  skills: string[];
  repository_url: string | null;
  files: string[];
  ai_usage_mode: "ai_assisted" | "ai_generated" | "ai_dependent" | "not_specified";
}

export interface Area {
  name: string;
  skills: string[];
  evidence_in_artifact: string[];
  testability: "high" | "medium" | "low";
}

export interface TopicMap {
  areas: Area[];
  detail_sufficiency: number;
  testable_claims: string[];
  entities: string[];
  degraded: boolean;
}

export interface Question {
  text: string;
  topic: string;
  difficulty: number;
  targets_skill: string;
  rationale: string;
  degraded: boolean;
}

/** Produced by policy.py, not the model. Surfacing it is what makes adaptivity visible. */
export interface QuestionSpec {
  topic: string;
  difficulty: number;
  mode: QuestionMode;
  anchor: string | null;
  reason: string;
}

export interface EvaluationSummary {
  understanding: Understanding;
  alignment: AlignmentLevel;
  answer_quality: number;
  flags: string[];
  no_answer: boolean;
}

export interface VivaResult {
  session_id: string;
  capability: string;
  score: number;
  confidence: number;
  evidence_alignment: AlignmentLevel;
  max_difficulty_reached: number;
  technical_reasoning: Understanding;
  artifact_understanding: Understanding;
  recommendation: Recommendation;
  skills_verified: string[];
  areas_needing_evidence: string[];
  discrepancies: string[];
  ai_usage_mode: string;
  ai_fluency_signal: string;
  explanation: string;
  questions_asked: number;
  degraded_turns: number;
  duration_s: number;
  model_version: string;
  prompt_versions: Record<string, string>;
  terminated_reason: string | null;
}

export interface Progress { index: number; max: number }

export interface StartResponse {
  session_id: string;
  artifact: Artifact;
  topic_map: TopicMap;
  status: SessionStatus;
  question: Question | null;
  progress: Progress | null;
  result: VivaResult | null;
  terminated_reason: string | null;
}

export interface AnswerResponse {
  session_id: string;
  status: SessionStatus;
  evaluation: EvaluationSummary | null;
  spec: QuestionSpec | null;
  question: Question | null;
  progress: Progress | null;
  result: VivaResult | null;
}

/**
 * Empty by default: in dev, Vite proxies /api to the backend (see vite.config.ts). The Docker
 * image serves a static build with no proxy in front of it, so there VITE_API_BASE points at the
 * backend origin directly — which the backend's CORS config already allows.
 */
const BASE = import.meta.env.VITE_API_BASE ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body; the status text will do */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  artifacts: () => request<Artifact[]>("/api/artifacts"),
  start: (artifact_id: string) =>
    request<StartResponse>("/api/viva/start", {
      method: "POST",
      body: JSON.stringify({ artifact_id }),
    }),
  answer: (sessionId: string, answer: string) =>
    request<AnswerResponse>(`/api/viva/${sessionId}/answer`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    }),
  result: (sessionId: string) => request<VivaResult>(`/api/viva/${sessionId}/result`),
};

/** Demo answers (D20). Labelled as such in the UI — never disguised as real input. */
export const DEMO_ANSWERS: { label: string; hint: string; text: string }[] = [
  {
    label: "Strong",
    hint: "specific, with reasoning and trade-offs — watch the difficulty escalate",
    text:
      "I validated the token in a dependency rather than middleware, because only the protected " +
      "routers need it and middleware would have run on the health check too. When an expired " +
      "token arrives the decode raises and I return 401 with an error code the frontend uses to " +
      "call the refresh endpoint, and refresh tokens rotate so replaying an old one invalidates " +
      "the whole family.",
  },
  {
    label: "Vague",
    hint: "fluent but empty — watch it drop the difficulty and clarify",
    text:
      "I used best practices for that part, it is the usual standard stuff that everyone uses " +
      "for this kind of application and it just works.",
  },
  {
    label: "Unsupported claim",
    hint: "names Kafka, which is not in the artifact — watch the discrepancy flag",
    text:
      "I used Kafka for asynchronous processing so the summary rebuilds do not block the " +
      "request path, and the consumers write into Elasticsearch.",
  },
  {
    label: "No answer",
    hint: "an honest blank — scored as absent, not wrong",
    text: "I don't know",
  },
];
