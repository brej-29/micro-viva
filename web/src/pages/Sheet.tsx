import { useState } from "react";
import { Link, useLocation } from "wouter";
import { api } from "../api";
import { ReviewFold } from "../parts/Review";
import {
  ClaimNote,
  Problem,
  Waiting,
  useAbout,
  useAction,
  useLoad,
  useTitle,
} from "../parts/common";
import { markdown, needsFixing, plural, worstFirst } from "../text";

export function SheetPage({ id }: { id: string }) {
  const { data: s, error } = useLoad(() => api.sheet(id), id);
  const about = useAbout().data;
  const [, go] = useLocation();
  const again = useAction();
  const [copied, setCopied] = useState(false);
  useTitle(s ? `Prep sheet: ${s.title}` : "Prep sheet");
  if (!s) return <Waiting error={error} what="your prep sheet" />;

  const fix = worstFirst(s.claims).filter(needsFixing);
  const weak = s.turns.filter((t) => t.result !== "strong");
  const order = { stuck: 0, shaky: 1, strong: 2 };
  const turns = [...s.turns].sort((a, b) => order[a.result] - order[b.result]);
  const good = s.tally.strong;

  return (
    <div className="stack wide gap-l">
      <header className="stack">
        {s.example && (
          <p className="notice">
            This is an example, prepared in advance. The company, the pilot and
            the numbers are made up.
          </p>
        )}
        <p className="quiet">
          <Link href={`/d/${s.brief}`}>{s.title}</Link>, for questions from:{" "}
          {s.reader}
        </p>
        <h1>
          {s.turns.length
            ? `You could stand behind ${good} of ${plural(s.turns.length, "answer")}`
            : "Your prep sheet"}
        </h1>
        <div className="row no-print">
          {weak.length > 0 && about?.model && (
            <button
              type="button"
              className="button main"
              disabled={again.busy}
              onClick={() =>
                again.run(async () =>
                  go(
                    `/r/${(await api.rehearse(s.brief, { only: weak.map((t) => t.index) })).id}`,
                  ),
                )
              }
            >
              Practise the {plural(weak.length, "weak one")} again
            </button>
          )}
          <button
            type="button"
            className="button"
            onClick={() => window.print()}
          >
            Print or save as PDF
          </button>
          <button
            type="button"
            className="button"
            onClick={() =>
              navigator.clipboard.writeText(markdown(s)).then(
                () => setCopied(true),
                () => again.setError("The browser did not allow copying."),
              )
            }
          >
            <span aria-live="polite">{copied ? "Copied" : "Copy as text"}</span>
          </button>
        </div>
        {!s.done && (
          <Link href={`/r/${s.id}`}>You have questions left. Carry on</Link>
        )}
        <Problem>{again.error}</Problem>
      </header>
      {turns.length > 0 && (
        <section className="stack wide">
          <h2>Your answers</h2>
          <div>
            {turns.map((t, i) => (
              <ReviewFold key={t.question} turn={t} open={i === 0} />
            ))}
          </div>
        </section>
      )}
      {fix.length > 0 && (
        <section className="stack wide">
          <h2>Fix in the document</h2>
          <div>
            {fix.map((c) => (
              <ClaimNote key={c.text} claim={c} short />
            ))}
          </div>
        </section>
      )}
      {s.unasked.length > 0 && (
        <section className="stack wide">
          <h2>Also be ready for</h2>
          <ul className="also">
            {s.unasked.map((q) => (
              <li key={q.question}>
                <strong>{q.question}</strong>
                <span className="quiet">{q.why}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
