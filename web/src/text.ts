import type { ExamRow, Kind } from "./api";

export const KIND_NAME: Record<Kind, string> = {
  altered_line: "Spot the changed line",
  missing_line: "Fill in the missing line",
  who_calls: "What calls this",
  name_it: "Name the function",
  where_defined: "Which file it lives in",
  who_imports: "Which file uses a package",
};

export const percent = (n: number) => `${Math.round(n * 100)}%`;

export const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

export function duration(seconds: number): string {
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return s % 60 ? `${m}m ${s % 60}s` : `${m}m`;
}

/** A time limit in words. */
export const allowance = (seconds: number) =>
  seconds % 60 ? plural(seconds, "second") : plural(seconds / 60, "minute");

export const clock = (seconds: number) => {
  const s = Math.max(0, Math.ceil(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

/** One spreadsheet cell. Names come from strangers, so a leading = + - @ is defused. */
function cell(value: string | number): string {
  let s = String(value);
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\n\r]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
}

export function examCsv(rows: ExamRow[]): string {
  const head = [
    "Name",
    "Project",
    "Link",
    "Status",
    "Result",
    "Right",
    "Asked",
    "Score",
    "Low",
    "High",
    "Started",
  ];
  const body = rows.map((r) => [
    r.candidate,
    r.label,
    r.url ?? "",
    r.status === "done" ? "finished" : "in progress",
    r.headline,
    r.right,
    r.asked,
    Math.round(r.score * 100),
    Math.round(r.low * 100),
    Math.round(r.high * 100),
    new Date(r.created * 1000).toISOString(),
  ]);
  return [head, ...body].map((row) => row.map(cell).join(",")).join("\r\n");
}
