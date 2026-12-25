/** Everything the server says, typed. Field names match microviva/viva.py and service.py. */

export type Kind =
  "altered_line" | "missing_line" | "who_calls" | "name_it" | "where_defined" | "who_imports";

export type Verdict = "strong" | "partial" | "weak" | "unclear";

export interface Snapshot {
  id: string;
  label: string;
  url: string | null;
  commit_sha: string | null;
  kind: "import" | "sample";
  profile: {
    files: number;
    skipped: number;
    functions: number;
    lines: number;
    languages: string[];
    questions: number;
    areas: { name: string; questions: number }[];
    pull_request: boolean;
  };
}

export interface About {
  sample: Snapshot;
  languages: string[];
  retention_days: number;
  comments_on_written: boolean;
  max_archive_mb: number;
}

export interface Shown {
  kind: Kind;
  prompt: string;
  language: string;
  path: string | null;
  code: string[] | null;
  code_start: number;
  selectable: number[];
  blank: number | null;
  choices: string[];
}

export interface Question extends Shown {
  number: number;
  limit: number;
  seconds: number;
  seconds_left?: number;
}

export interface Marked {
  correct: boolean;
  timed_out: boolean;
  choice: number | null;
  answer: number;
  explanation: string;
  original_line: string | null;
}

export interface WrittenQuestion {
  prompt: string;
  path: string;
  language: string;
  code: string[];
  code_start: number;
  line: number;
  before: string;
  after: string;
}

export interface Viva {
  id: string;
  label?: string;
  status: "active" | "written" | "done";
  reveal: boolean;
  exam: string | null;
  answered: number;
  limit: number;
  question: Question | null;
  marked: Marked | null;
  written: WrittenQuestion | null;
}

export interface Tally {
  name: string;
  right: number;
  asked: number;
}

export interface Turn extends Shown, Marked {
  number: number;
  start: number;
  subject: string;
  area: string;
  took: number;
  link: string | null;
}

export interface WrittenResult extends WrittenQuestion {
  answer: string | null;
  skipped: boolean;
  found: string[];
  missing: string[];
  feedback:
    | null
    | { unavailable: true }
    | {
        summary: string;
        model: string;
        points: { quote: string; assessment: "right" | "wrong" | "unclear"; note: string }[];
      };
}

export interface Report {
  id: string;
  label: string;
  url: string | null;
  commit: string | null;
  candidate: string | null;
  exam: string | null;
  status: Viva["status"];
  created: number;
  pool: number;
  score: number;
  low: number;
  high: number;
  verdict: Verdict;
  headline: string;
  asked: number;
  right: number;
  seconds: number;
  took: number;
  areas: Tally[];
  kinds: (Tally & { name: Kind })[];
  turns: Turn[];
  written: WrittenResult | null;
}

export interface ExamSettings {
  questions: number;
  seconds: number;
  written: boolean;
  show_report: boolean;
}

export interface Exam {
  code: string;
  title: string;
  project: string | null;
  limit: number;
  seconds: number;
  written: boolean;
  show_report: boolean;
}

export interface ExamRow {
  id: string;
  candidate: string;
  created: number;
  status: Viva["status"];
  label: string;
  url: string | null;
  asked: number;
  right: number;
  score: number;
  low: number;
  high: number;
  verdict: Verdict;
  headline: string;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function call<T>(method: string, path: string, body?: unknown, key?: string): Promise<T> {
  const headers: Record<string, string> = {};
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (key !== undefined) headers["X-Exam-Key"] = key;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The server could not be reached. Check your connection and try again.", 0);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof data?.detail === "string" ? data.detail : null;
    throw new ApiError(
      detail ?? `The server had a problem (${response.status}). Try again.`,
      response.status,
    );
  }
  return data as T;
}

const enc = encodeURIComponent;

export const api = {
  about: () => call<About>("GET", "/about"),
  importGitHub: (url: string) => call<Snapshot>("POST", "/imports/github", { url }),
  importZip: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return call<Snapshot>("POST", "/imports/zip", form);
  },
  snapshot: (id: string) => call<Snapshot>("GET", `/snapshots/${enc(id)}`),

  start: (snapshot_id: string, questions: number, seconds: number) =>
    call<{ id: string }>("POST", "/vivas", { snapshot_id, questions, seconds }),
  viva: (id: string) => call<Viva>("GET", `/vivas/${enc(id)}`),
  next: (id: string) => call<Viva>("POST", `/vivas/${enc(id)}/next`),
  answer: (id: string, number: number, choice: number | null) =>
    call<Viva>("POST", `/vivas/${enc(id)}/answer`, { number, choice }),
  write: (id: string, text: string | null) =>
    call<Viva>("POST", `/vivas/${enc(id)}/written`, { text }),
  report: (id: string) => call<Report>("GET", `/vivas/${enc(id)}/report`),
  deleteViva: (id: string) => call<void>("DELETE", `/vivas/${enc(id)}`),

  createExam: (body: ExamSettings & { title: string; snapshot_id: string | null }) =>
    call<{ code: string; key: string }>("POST", "/exams", body),
  exam: (code: string) => call<Exam>("GET", `/exams/${enc(code)}`),
  join: (code: string, name: string, snapshot_id: string | null) =>
    call<{ id: string }>("POST", `/exams/${enc(code)}/join`, { name, snapshot_id }),
  results: (code: string, key: string) =>
    call<Exam & { vivas: ExamRow[] }>("GET", `/exams/${enc(code)}/results`, undefined, key),
  result: (code: string, key: string, id: string) =>
    call<Report>("GET", `/exams/${enc(code)}/results/${enc(id)}`, undefined, key),
  deleteExam: (code: string, key: string) =>
    call<void>("DELETE", `/exams/${enc(code)}`, undefined, key),
};
