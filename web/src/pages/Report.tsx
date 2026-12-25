import { useState } from "react";
import { useLocation } from "wouter";
import { type Report, type Tally, type Turn, type Verdict, type WrittenResult, api } from "../api";
import { Choices } from "../parts/Choices";
import { Listing } from "../parts/Listing";
import { CopyLink, Problem, Range, Waiting, useAction, useLoad, useTitle } from "../parts/common";
import { KIND_NAME, allowance, duration, percent } from "../text";
import { Prompt, fill } from "./Sitting";

const MEANING: Record<Verdict, string> = {
  strong: "Even the low end of the range is more than half of what this code can ask.",
  partial: "Some of it is familiar and some is not. The parts below show which.",
  weak: "Even the high end of the range is half or less of what this code can ask.",
  unclear: "There are too few answers, or they are too mixed, to say anything fair.",
};

export function ReportPage({ id }: { id: string }) {
  const { data, error } = useLoad(() => api.report(id), id);
  const [, go] = useLocation();
  const action = useAction();
  const [sure, setSure] = useState(false);
  useTitle(data ? `${data.label} report` : "");
  if (!data) return <Waiting error={error} what="the report" />;
  return (
    <div className="stack gap-l wide">
      <ReportBody report={data} />
      <section className="stack no-print">
        <h2>Keep or share this</h2>
        <CopyLink label="Anyone with this link can read the report" url={location.href} />
        <div className="row">
          <button className="button" onClick={() => window.print()}>
            Print or save as PDF
          </button>
          {!data.exam &&
            (sure ? (
              <button
                className="button"
                disabled={action.busy}
                onClick={() =>
                  action.run(async () => {
                    await api.deleteViva(id);
                    go("/", { replace: true });
                  })
                }
              >
                Yes, delete it for good
              </button>
            ) : (
              <button className="button" onClick={() => setSure(true)}>
                Delete the report and my code
              </button>
            ))}
        </div>
        <Problem>{action.error}</Problem>
      </section>
    </div>
  );
}

export function ReportBody({ report: r }: { report: Report }) {
  const missed = r.turns.filter((t) => !t.correct);
  return (
    <>
      <header className="stack">
        <p className="quiet">
          {r.candidate && <>{r.candidate}, on </>}
          {r.url ? <a href={r.url}>{r.label}</a> : r.label}
          {r.commit && <> at {r.commit.slice(0, 7)}</>},{" "}
          {new Date(r.created * 1000).toLocaleDateString()}
        </p>
        <h1>{r.status === "done" ? r.headline : "Not finished yet"}</h1>
        <p className="lead">
          {r.candidate ? "They" : "You"} would probably know the answer to about {percent(r.score)}{" "}
          of the {r.pool} questions this code supports. The likely range is {percent(r.low)} to{" "}
          {percent(r.high)}.
        </p>
        <Range score={r.score} low={r.low} high={r.high} />
        <p>{MEANING[r.verdict]}</p>
        <p className="quiet small">
          {r.right} of {r.asked} right in {duration(r.took)}
          {r.seconds ? `, with ${allowance(r.seconds)} for each` : ", with no time limit"}. The
          score is not simply {r.right}/{r.asked}: it allows for how hard each question was and how
          easily it could be guessed.
        </p>
      </header>

      <div className="two">
        <Tallies title="By part of the project" rows={r.areas} code />
        <Tallies
          title="By kind of question"
          rows={r.kinds.map((k) => ({ ...k, name: KIND_NAME[k.name] }))}
        />
      </div>

      <section className="stack wide" style={{ gap: 0 }}>
        <h2 style={{ marginBottom: "0.75rem" }}>
          {missed.length ? "Every question, starting with what to go back to" : "Every question"}
        </h2>
        {[...missed, ...r.turns.filter((t) => t.correct)].map((t, i) => (
          <TurnDetail key={t.number} turn={t} open={i === 0 && missed.length > 0} />
        ))}
      </section>
      {r.written && <WrittenDetail w={r.written} />}
    </>
  );
}

function Tallies({ title, rows, code }: { title: string; rows: Tally[]; code?: boolean }) {
  return (
    <section>
      <table>
        <thead>
          <tr>
            <th>{title}</th>
            <th>Answers</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name}>
              <td>{code ? <code>{r.name}</code> : r.name}</td>
              <td>
                {r.asked ? (
                  <span className="tally">
                    <span aria-hidden="true">
                      {"✓".repeat(r.right)}
                      <span className="x">{"✗".repeat(r.asked - r.right)}</span>
                    </span>
                    <span className="hidden">
                      {r.right} of {r.asked} right
                    </span>
                  </span>
                ) : (
                  <span className="quiet">not asked</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function TurnDetail({ turn: t, open }: { turn: Turn; open: boolean }) {
  const lines = t.kind === "altered_line";
  const code = t.code && t.blank !== null ? fill(t, t) : t.code;
  return (
    <details className="turn" open={open}>
      <summary>
        <span className={`mark ${t.correct ? "yes" : "no"}`}>
          <span aria-hidden="true">{t.correct ? "✓" : "✗"}</span>
          <span className="hidden">{t.correct ? "Right" : "Wrong"}</span>
        </span>
        <span>
          {KIND_NAME[t.kind]}: <code>{t.subject}</code>
        </span>
        <span className="quiet small">{t.timed_out ? "out of time" : duration(t.took)}</span>
      </summary>
      <div className="stack wide">
        <p>
          <Prompt text={t.prompt} />
        </p>
        {code && (
          <Listing
            code={code}
            start={t.code_start}
            language={t.language}
            path={t.path}
            circle={lines ? t.answer : t.blank}
            original={lines ? t.original_line : null}
            wrong={lines && !t.correct ? t.choice : null}
          />
        )}
        {!lines && <Choices choices={t.choices} selected={t.choice} answer={t.answer} />}
        <p>
          {t.choice === null && !t.timed_out && "Answered “I don’t know”. "}
          <Prompt text={t.explanation} /> {t.link && <a href={t.link}>See it on GitHub</a>}
        </p>
      </div>
    </details>
  );
}

function WrittenDetail({ w }: { w: WrittenResult }) {
  const f = w.feedback;
  return (
    <section className="stack wide">
      <h2>In their own words</h2>
      <p className="quiet">Not part of the score.</p>
      <p>
        <Prompt text={w.prompt} /> Line {w.line} goes from <code>{w.before}</code> to{" "}
        <code>{w.after}</code>
      </p>
      <Listing
        code={w.code}
        start={w.code_start}
        language={w.language}
        path={w.path}
        circle={w.line}
      />
      {w.answer ? (
        <blockquote style={{ margin: 0, paddingLeft: "1rem", borderLeft: "3px solid var(--rule)" }}>
          <p style={{ whiteSpace: "pre-wrap" }}>{w.answer}</p>
        </blockquote>
      ) : (
        <p>{w.skipped ? "Skipped." : "Not answered yet."}</p>
      )}
      {w.found.length + w.missing.length > 0 && (
        <p>
          {w.found.length > 0 && (
            <>
              Mentions code that is in the project: <Names names={w.found} />.{" "}
            </>
          )}
          {w.missing.length > 0 && (
            <>
              Mentions names that are not: <Names names={w.missing} />. That can be innocent, so ask
              about it.
            </>
          )}
        </p>
      )}
      {f && "unavailable" in f && (
        <p className="quiet">The language model could not be reached for comments.</p>
      )}
      {f && "summary" in f && (
        <div className="stack">
          <h3>Comments from a language model</h3>
          <p className="quiet small">
            Written by {f.model}. It can be wrong, and it does not affect the score.
          </p>
          <p>{f.summary}</p>
          <ul style={{ margin: 0, paddingLeft: "1.2rem" }}>
            {f.points.map((p) => (
              <li key={p.quote}>
                “{p.quote}” <strong>{p.assessment}</strong>: {p.note}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

const Names = ({ names }: { names: string[] }) =>
  names.map((n, i) => (
    <span key={n}>
      {i > 0 && ", "}
      <code>{n}</code>
    </span>
  ));
