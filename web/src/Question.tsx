import { useEffect, useRef } from 'react'
import type { Question as Q, Reveal } from './api'
import { CodeView, Diff, Python, Ticks } from './Code'

const KIND: Record<Q['kind'], string> = {
  predict: 'Predict the result',
  trace: 'Follow the path',
  break: 'Know the safety net',
  connect: 'Know the structure',
}

function Call({ question }: { question: Q }) {
  if (question.edit) return <Diff before={question.edit.before} after={question.edit.after} />
  if (!question.call) return null
  return (
    <pre className="call">
      {question.receiver && (
        <span className="receiver">
          self = <Python source={question.receiver} />
        </span>
      )}
      <Python source={question.call} />
    </pre>
  )
}

export function Question({
  question,
  reveal,
  busy,
  onAnswer,
  onContinue,
}: {
  question: Q
  reveal: Reveal | null
  busy: boolean
  onAnswer: (choice: number | null) => void
  onContinue: () => void
}) {
  const next = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (reveal) next.current?.focus()
  }, [reveal])

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (reveal || busy || e.metaKey || e.ctrlKey || e.altKey) return
      const n = Number(e.key)
      if (n >= 1 && n <= question.options.length) onAnswer(n - 1)
      else if (e.key === '0') onAnswer(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [question, reveal, busy, onAnswer])

  const chosen = reveal?.choice != null ? reveal.options[reveal.choice] : null
  const misreading = chosen && !chosen.correct ? chosen.edit : null

  return (
    <div className="sheet">
      <section className="left">
        <CodeView
          code={question.code}
          marked={reveal ? [] : question.mark}
          ran={reveal?.path}
          edit={misreading}
        />
        {reveal && (misreading || reveal.path.length > 0) && (
          <p className="legend">
            {reveal.path.length > 0 && (
              <span>
                <i className="swatch ran" /> lines that ran
              </span>
            )}
            {misreading && (
              <span>
                <i className="swatch misread" /> your answer is right for this version of line{' '}
                {misreading.line}
              </span>
            )}
          </p>
        )}
        {question.context.constants.length > 0 && (
          <pre className="constants">
            <Python source={question.context.constants.map((c) => c.source).join('\n')} />
          </pre>
        )}
        {question.context.helpers.map((h) => (
          <details key={h.path + h.name}>
            <summary>
              uses <code>{h.name}</code>
            </summary>
            <CodeView code={h} />
          </details>
        ))}
      </section>

      <section className="right">
        <p className="kind">{KIND[question.kind]}</p>
        <Call question={question} />
        <h1>
          <Ticks text={question.prompt} />
        </h1>

        <ol className="options">
          {question.options.map((text, i) => {
            const shown = reveal?.options[i]
            const state = !shown
              ? ''
              : shown.correct
                ? 'proven'
                : reveal?.choice === i
                  ? 'wrong'
                  : 'other'
            return (
              <li key={i} className={state}>
                <button
                  disabled={busy || !!reveal}
                  onClick={() => onAnswer(i)}
                  aria-pressed={reveal?.choice === i}
                >
                  <span className="key">{i + 1}</span>
                  <span className="text">{text}</span>
                  {reveal?.choice === i && <span className="yours">your answer</span>}
                </button>
                {shown && (
                  <p className="why">
                    <Ticks text={shown.why} />
                  </p>
                )}
              </li>
            )
          })}
        </ol>

        {!reveal && (
          <button className="unsure" disabled={busy} onClick={() => onAnswer(null)}>
            I'm not sure <kbd>0</kbd>
          </button>
        )}

        <div aria-live="polite">
          {reveal && (
            <div className="verdict">
              <p className={reveal.correct ? 'right-mark' : 'wrong-mark'}>
                {reveal.correct
                  ? 'Correct.'
                  : reveal.choice === null
                    ? 'Fair enough. That costs no more than a wrong guess.'
                    : 'Not this time.'}
              </p>
              {reveal.chain.length > 0 && <p className="chain">{reveal.chain.join(' → ')}</p>}
              <button className="primary" ref={next} onClick={onContinue}>
                {question.number === question.of ? 'See the report' : 'Next question'}
              </button>
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
