import type { Claim, Outcome, Said, Sheet, Verdict } from "./api";

export const VERDICT: Record<Verdict, string> = {
  conflict: "Your files say otherwise",
  absent: "Not in your files",
  partly: "Partly backed up",
  backed: "Backed up",
  unchecked: "Not checked",
};
export const OUTCOME: Record<Outcome, string> = {
  strong: "Good answer",
  shaky: "Shaky",
  stuck: "Not answered yet",
};
export const SAID: Record<Said, string> = {
  covered: "You said this",
  owned: "You were open about it",
  hinted: "Only hinted at",
  missed: "Not mentioned",
};

const ORDER: Verdict[] = [
  "conflict",
  "absent",
  "partly",
  "unchecked",
  "backed",
];
export const worstFirst = (claims: Claim[]) =>
  [...claims].sort(
    (a, b) =>
      ORDER.indexOf(a.verdict) - ORDER.indexOf(b.verdict) ||
      b.weight - a.weight,
  );
export const needsFixing = (c: Claim) =>
  c.verdict !== "backed" && c.verdict !== "unchecked";

export const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

export const list = (items: string[]) =>
  new Intl.ListFormat("en-GB").format(items);

/** The sheet as Markdown, to paste into notes. */
export function markdown(s: Sheet): string {
  const out = [
    `# Prep sheet: ${s.title}`,
    "",
    `For questions from: ${s.reader}`,
    "",
  ];
  const source = (e: { file: string; where: string; quote: string }) =>
    `${e.file}, ${e.where}: “${e.quote.replaceAll("\n", " ")}”`;
  const fix = worstFirst(s.claims).filter(needsFixing);
  if (fix.length) {
    out.push("## Fix in the document", "");
    for (const c of fix) {
      out.push(`- **${VERDICT[c.verdict]}** (${c.where}): “${c.text}”`);
      for (const e of c.evidence) out.push(`  - ${source(e)}`);
      for (const n of c.numbers ?? []) out.push(`  - ${n}`);
    }
    out.push("");
  }
  if (s.turns.length) out.push("## Questions you practised", "");
  for (const t of s.turns) {
    out.push(`### ${t.question}`, "", `${OUTCOME[t.result]}.`, "");
    for (const p of t.points)
      out.push(
        `- ${p.text}${p.evidence ? ` (${source(p.evidence)})` : " (not in your files: find out)"}`,
      );
    if (t.answer) out.push("", `You could say: ${t.answer}`);
    out.push("");
  }
  if (s.unasked.length) {
    out.push("## Also be ready for", "");
    for (const q of s.unasked) out.push(`- ${q.question}`);
    out.push("");
  }
  return out.join("\n");
}
