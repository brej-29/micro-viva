/** The server's API. Shapes here mirror microviva/service.py. */

export type Verdict = "backed" | "partly" | "conflict" | "absent" | "unchecked";
export type Outcome = "strong" | "shaky" | "stuck";
export type Said = "covered" | "owned" | "hinted" | "missed";

export interface Evidence {
  file: string;
  where: string;
  quote: string;
}
export interface Claim {
  text: string;
  where: string;
  weight: number;
  verdict: Verdict;
  reason: string;
  evidence: Evidence[];
  numbers?: string[];
}
export type Tally = Record<Outcome, number>;

export interface About {
  version: string;
  model: string | null;
  model_host: string;
  model_is_local: boolean;
  readers: { id: string; name: string }[];
  file_types: string[];
  max_file_mb: number;
  max_files: number;
  retention_days: number;
  example: string | null;
}
export interface Brief {
  id: string;
  status: "working" | "ready" | "failed";
  stage: string;
  example: boolean;
  title: string;
  reader_name: string;
  files: string[];
  summary: string;
  claims: Claim[];
  questions: number;
  rehearsals: { id: string; done: boolean; tally: Tally }[];
}
export interface Rehearsal {
  id: string;
  brief: string;
  title: string;
  reader: string;
  total: number;
  at: number;
  done: boolean;
  results: (Outcome | null)[];
  question: {
    ask: string;
    main: string;
    round: number;
    earlier: { asked: string; said: string }[];
  } | null;
}
export interface Mistake {
  said: string;
  why: string;
  evidence: Evidence;
}
export interface Review {
  index: number;
  question: string;
  why: string;
  claim: Claim | null;
  result: Outcome;
  rounds: {
    asked: string;
    said: string;
    mistakes: Mistake[];
    comment: string;
  }[];
  points: { text: string; evidence: Evidence | null; said: Said }[];
  answer: string;
}
export interface Answered {
  closed: boolean;
  follow_up: string | null;
  turn: Review | null;
  done: boolean;
}
export interface Sheet {
  id: string;
  brief: string;
  example: boolean;
  title: string;
  reader: string;
  files: string[];
  summary: string;
  done: boolean;
  tally: Tally;
  claims: Claim[];
  turns: Review[];
  unasked: { question: string; why: string }[];
}

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError(
      "The server cannot be reached. Check your connection and try again.",
      0,
    );
  }
  if (r.status === 204 || r.status === 202) return undefined as T;
  const body = await r.json().catch(() => null);
  if (!r.ok)
    throw new ApiError(
      typeof body?.detail === "string"
        ? body.detail
        : `The server answered with an error (${r.status}).`,
      r.status,
    );
  return body as T;
}

const send = <T>(method: string, path: string, body?: unknown) =>
  call<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const api = {
  about: () => call<About>("/about"),
  create: (form: FormData) =>
    call<{ id: string }>("/briefs", { method: "POST", body: form }),
  brief: (id: string) => call<Brief>(`/briefs/${encodeURIComponent(id)}`),
  retry: (id: string) =>
    send<void>("POST", `/briefs/${encodeURIComponent(id)}/retry`),
  remove: (id: string) =>
    send<void>("DELETE", `/briefs/${encodeURIComponent(id)}`),
  rehearse: (id: string, body: { count?: number; only?: number[] }) =>
    send<{ id: string }>(
      "POST",
      `/briefs/${encodeURIComponent(id)}/rehearsals`,
      body,
    ),
  rehearsal: (id: string) =>
    call<Rehearsal>(`/rehearsals/${encodeURIComponent(id)}`),
  answer: (id: string, turn: number, round: number, text: string | null) =>
    send<Answered>("POST", `/rehearsals/${encodeURIComponent(id)}/answer`, {
      turn,
      round,
      text,
    }),
  sheet: (id: string) =>
    call<Sheet>(`/rehearsals/${encodeURIComponent(id)}/sheet`),
};
