import type { Report as R } from './api'
import { Diff, Ticks } from './Code'
import { Understanding } from './Understanding'

export function Report({ project, report }: { project: string; report: R }) {
  const examined = report.areas.filter((a) => a.answers > 0)
  const weakest = [...examined].sort((a, b) => a.mean - b.mean)[0]
  const wrong = report.asked - report.correct - report.unsure
  return (
    <article className="report">
      <header>
        <h1>
          {report.asked === 0
            ? 'You stopped before the first question.'
            : `${report.correct} of ${report.asked} right`}
        </h1>
        {report.asked > 0 && (
          <p className="lede">
            {wrong > 0 && `${wrong} wrong. `}
            {report.unsure > 0 && `${report.unsure} marked not sure. `}
            {report.carried_over > 0 &&
              `${report.carried_over} earlier answers still count, because that code has not changed. `}
            {weakest && examined.length > 1 && weakest.mean < 0.6 && (
              <>
                The thinnest part of the picture is <code>{weakest.area}</code>.
              </>
            )}
          </p>
        )}
        <a className="download" href="/api/report.md">
          Download as Markdown
        </a>
      </header>

      <section>
        <h2>What you know about {project}</h2>
        <p className="note">
          The share of each file's questions you would know the answer to, after allowing for lucky
          guesses. The bar is where the true value lies with 80% probability. A long bar means ask
          me again, not that you did badly.
        </p>
        <Understanding areas={report.areas} />
      </section>

      {report.read_next.length > 0 && (
        <section>
          <h2>Read these next</h2>
          <p className="note">What you missed, with the code that most depends on it first.</p>
          <ol className="read">
            {report.read_next.map((r) => (
              <li key={r.path + r.name}>
                <code className="fn">{r.name}</code>
                <span className="where">
                  {r.path}:{r.first_line}
                </span>
                <p className="why">
                  <Ticks text={r.asked} />
                </p>
                <p className="why">
                  It is <code>{r.truth}</code>.{' '}
                  {r.said ? (
                    <>
                      You said <code>{r.said}</code>.
                    </>
                  ) : (
                    'You were not sure.'
                  )}
                </p>
              </li>
            ))}
          </ol>
        </section>
      )}

      <section>
        <h2>Changes your tests would miss</h2>
        {report.gaps.length === 0 ? (
          <p className="note">
            {report.stats.edits_tested
              ? `None found. ${report.stats.edits_tested} one-token edits were run against your tests and every one was caught.`
              : 'No edits could be checked against these tests.'}
          </p>
        ) : (
          <>
            <p className="note">
              {report.gaps.length} of {report.stats.edits_tested} edits changed a result your tests
              already compute, and nothing failed.
            </p>
            {report.gaps.map((g, i) => (
              <div className="gap" key={i}>
                <p>
                  <code className="fn">{g.function.split('::')[1]}</code>
                  <span className="where">
                    {g.function.split('::')[0]}:{g.line}
                  </span>
                </p>
                <Diff before={g.before} after={g.after} />
                <p className="effect">
                  <code>{g.call}</code>
                  {g.receiver && (
                    <>
                      {' '}
                      on <code>{g.receiver}</code>
                    </>
                  )}{' '}
                  gives <code>{g.now}</code> instead of <code>{g.was}</code>.
                </p>
              </div>
            ))}
          </>
        )}
      </section>
    </article>
  )
}
