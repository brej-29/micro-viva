import { useMemo } from 'react'
import type { Code, Edit } from './api'
import { highlight } from './python'

export function Python({ source }: { source: string }) {
  const lines = useMemo(() => highlight(source), [source])
  return lines.map((tokens, i) => (
    <span className="py-line" key={i}>
      {tokens.map((t, j) => (
        <span className={`t-${t.kind}`} key={j}>
          {t.text}
        </span>
      ))}
      {'\n'}
    </span>
  ))
}

/**
 * A function, with what the question or its answer has to say about particular lines.
 * `edit` replaces one line with a before/after pair, in place, where the reader is looking.
 */
export function CodeView({
  code,
  marked = [],
  ran,
  edit,
}: {
  code: Code
  marked?: number[]
  ran?: number[]
  edit?: Edit | null
}) {
  const lines = useMemo(() => highlight(code.source), [code.source])
  const executed = new Set(ran)
  return (
    <figure className="code">
      <figcaption>
        <span className="code-name">{code.name}</span>
        <span className="code-path">{code.path}</span>
      </figcaption>
      <div className="code-scroll" tabIndex={0} role="group" aria-label={`Source of ${code.name}`}>
        <table>
          <tbody>
            {lines.map((tokens, i) => {
              const n = code.first_line + i
              const text = tokens.map((t, j) => (
                <span className={`t-${t.kind}`} key={j}>
                  {t.text}
                </span>
              ))
              if (edit?.line === n)
                return [
                  <tr className={executed.has(n) ? 'removed ran' : 'removed'} key="before">
                    <th scope="row">{n}</th>
                    <td className="sign">−</td>
                    <td>
                      <pre>{text}</pre>
                    </td>
                  </tr>,
                  <tr className="added" key="after">
                    <th aria-hidden="true" />
                    <td className="sign">+</td>
                    <td>
                      <pre>
                        <Python source={edit.after} />
                      </pre>
                    </td>
                  </tr>,
                ]
              const names = [marked.includes(n) && 'marked', executed.has(n) && 'ran']
              return (
                <tr className={names.filter(Boolean).join(' ')} key={n}>
                  <th scope="row">{n}</th>
                  <td className="sign" />
                  <td>
                    <pre>{text}</pre>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </figure>
  )
}

export function Diff({ before, after }: { before: string; after: string }) {
  return (
    <pre className="diff">
      <span className="removed">− {before.trim()}</span>
      {'\n'}
      <span className="added">+ {after.trim()}</span>
    </pre>
  )
}

/** Prose from the server quotes code between backticks. */
export function Ticks({ text }: { text: string }) {
  return text.split('`').map((part, i) => (i % 2 ? <code key={i}>{part}</code> : part))
}
