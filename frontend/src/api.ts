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

/** A project the extractor found in a document — a draft, not an artifact. It carries a
 *  confidence and the user is expected to edit it before anything is verified against it. */
export interface ExtractedProject {
  title: string;
  description: string;
  skills: string[];
  confidence: number;
}

export interface ExtractResponse {
  projects: ExtractedProject[];
  degraded: boolean;
  note: string;
}

/** What the intake form produces. `id` is generated client-side; the backend accepts it inline. */
export interface DraftArtifact {
  id: string;
  title: string;
  description: string;
  skills: string[];
  ai_usage_mode: Artifact["ai_usage_mode"];
}

/** Startup provider check. Surfaced in the UI so a misconfigured deployment is visible to a
 *  reviewer rather than only to whoever reads the server log. */
export interface Health {
  status: "ok" | "degraded";
  provider: string;
  provider_chain: string[];
  provider_ok: boolean;
  provider_detail: string;
  model_version: string;
  artifacts: number;
}

export interface StartResponse {
  session_id: string;
  artifact: Artifact;
  topic_map: TopicMap;
  status: SessionStatus;
  spec: QuestionSpec | null;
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
  health: () => request<Health>("/api/health"),
  artifacts: () => request<Artifact[]>("/api/artifacts"),
  extract: (text: string) =>
    request<ExtractResponse>("/api/artifacts/extract", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  /** Same intake, but the text is inside a file. No Content-Type header: the browser has to set
   *  the multipart boundary itself, and setting it by hand silently breaks the upload. */
  upload: async (file: File): Promise<ExtractResponse> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(BASE + "/api/artifacts/upload", { method: "POST", body: form });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(typeof body.detail === "string" ? body.detail : res.statusText);
    }
    return res.json();
  },
  /** Either a seeded artifact by id, or a whole artifact submitted inline. */
  start: (target: string | DraftArtifact) =>
    request<StartResponse>("/api/viva/start", {
      method: "POST",
      body: JSON.stringify(
        typeof target === "string" ? { artifact_id: target } : { artifact: target },
      ),
    }),
  answer: (sessionId: string, answer: string) =>
    request<AnswerResponse>(`/api/viva/${sessionId}/answer`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    }),
  result: (sessionId: string) => request<VivaResult>(`/api/viva/${sessionId}/result`),
};

/**
 * Demo answers (D20), keyed by topic.
 *
 * They were a flat list first, which quietly broke the demo: the interviewer is *adaptive*, so
 * it might open on database indexing while the single "Strong" answer was written about JWT.
 * A real evaluator then grades a good answer 0.00 — correctly, because it does not answer the
 * question — and the reviewer sees the engine look broken while it is working perfectly.
 *
 * Exactly the same bug bit the backend evaluation harness. Static fixtures cannot exercise an
 * adaptive system without accounting for the adaptation.
 */
type DemoAnswer = { label: string; hint: string; byTopic: Record<string, string>; fallback: string };

export const DEMO_ANSWERS: DemoAnswer[] = [
  {
    label: "Strong",
    hint: "specific, with reasoning and trade-offs — watch the difficulty climb",
    fallback:
      "I built that part myself, and the decision I'd defend is keeping the read path separate " +
      "from the write path so the reporting query could be optimised without risking correctness " +
      "on writes. The index came out of reading the query plan, not guessing.",
    byTopic: {
      auth:
        "I validate the token in a dependency rather than middleware, because only the protected " +
        "routers need it and middleware would have run on the health check too. An expired token " +
        "raises on decode and I return 401 with an error code the frontend uses to hit refresh; " +
        "refresh tokens rotate, so replaying an old one invalidates the whole family.",
      token:
        "Refresh tokens are stored with a rotation column, so reusing an old one invalidates the " +
        "family rather than just failing. That was the trade-off for keeping them long-lived " +
        "without accepting replay.",
      database:
        "Transactions have a foreign key to categories with ON DELETE RESTRICT, because deleting " +
        "a category would orphan a year of history. The monthly summary was doing a sequential " +
        "scan, so I added a composite index on user_id and created_at — user_id first because it " +
        "is the equality predicate and created_at is the range, which is the order the planner " +
        "can actually use.",
      index:
        "The composite index is on (user_id, created_at) in that order: equality column first, " +
        "range column second, so the planner can seek rather than scan. I checked with EXPLAIN " +
        "that it stopped doing a sequential scan, and the endpoint went from about 400ms to 12ms.",
      perform:
        "It breaks first on the monthly aggregate, because it scans a year of rows per user and " +
        "the connection pool saturates before the CPU does. I'd precompute a nightly summary " +
        "table and serve the endpoint from that, keeping the live query for the current day.",
      api:
        "The routers are split by resource and both depend on the same auth dependency rather " +
        "than each re-checking the token. Writes are validated at the request boundary so a " +
        "malformed payload fails before it reaches the query layer.",
      deploy:
        "It runs under docker-compose with the API and the database as separate services and " +
        "nginx terminating TLS. The image is multi-stage so the runtime layer has no build " +
        "toolchain, and migrations run as a one-shot service before the API starts rather than " +
        "on boot, so two replicas cannot race each other.",
      front:
        "The frontend keeps the access token in memory rather than localStorage so an XSS cannot " +
        "read it, and the refresh token is an httpOnly cookie. The summary view fetches once and " +
        "derives the chart client-side, because re-fetching on every filter change was wasteful.",
    },
  },
  {
    label: "Vague",
    hint: "fluent but empty — watch the difficulty drop and the question get easier",
    fallback:
      "I used best practices for that part, it is the usual standard stuff that everyone uses " +
      "for this kind of application and it just works.",
    byTopic: {},
  },
  {
    label: "Unsupported claim",
    hint: "names Kafka, which is not in this artifact — watch the discrepancy flag",
    fallback:
      "I used Kafka for asynchronous processing so the rebuilds do not block the request path, " +
      "and the consumers write into Elasticsearch.",
    byTopic: {},
  },
  {
    label: "No answer",
    hint: "an honest blank — recorded as absent, not wrong",
    fallback: "I don't know",
    byTopic: {},
  },
];

/** Pick the demo answer that fits the topic actually being asked about. */
export function demoAnswerFor(answer: DemoAnswer, topic: string): string {
  const low = (topic || "").toLowerCase();
  for (const [key, text] of Object.entries(answer.byTopic)) {
    if (low.includes(key)) return text;
  }
  return answer.fallback;
}
