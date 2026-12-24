import { useCallback, useEffect, useState } from 'react'
import * as api from './api'
import { Question } from './Question'
import { Report } from './Report'
import { Understanding } from './Understanding'

const STAGES = [
  ['record', 'Watch your tests run'],
  ['replay', 'Replay real calls to prove each answer'],
  ['mutate', 'Misread every line, one token at a time'],
  ['tests', 'See which edits your tests catch'],
]

function Preparing({ stage, detail, project }: { stage: string; detail: string; project: string }) {
  const at = STAGES.findIndex(([id]) => id === stage)
  return (
    <div className="preparing">
      <h1>Writing an exam on {project}</h1>
      <ol>
        {STAGES.map(([id, label], i) => (
          <li key={id} className={i < at ? 'finished' : i === at ? 'now' : ''}>
            {label}
            {i === at && <span className="detail">{detail}</span>}
          </li>
        ))}
      </ol>
      <p className="note">Everything happens on this machine. No model, no network, no API key.</p>
    </div>
  )
}

export default function App() {
  const [state, setState] = useState<api.State | null>(null)
  const [reveal, setReveal] = useState<api.Reveal | null>(null)
  const [report, setReport] = useState<api.Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  const load = useCallback(async () => {
    try {
      const next = await api.getState()
      setState(next)
      setProblem('')
      if (next.phase === 'done') setReport(await api.getReport())
    } catch {
      setProblem('Lost contact with micro-viva. Is it still running in your terminal?')
    }
  }, [])

  const phase = state?.phase
  useEffect(() => {
    if (phase && phase !== 'preparing') return
    const timer = setInterval(load, phase ? 600 : 100)
    return () => clearInterval(timer)
  }, [phase, load])

  const onAnswer = useCallback(
    async (choice: number | null) => {
      if (state?.phase !== 'asking') return
      setBusy(true)
      try {
        const result = await api.answer(state.question.id, choice)
        setReveal(result)
        setState({
          ...state,
          areas: state.areas.map((a) => (a.area === result.area ? { ...a, ...result.after } : a)),
        })
      } catch (e) {
        setProblem(e instanceof Error ? e.message : String(e))
      } finally {
        setBusy(false)
      }
    },
    [state],
  )

  const onContinue = useCallback(async () => {
    await load()
    setReveal(null)
    window.scrollTo(0, 0)
  }, [load])

  const stop = async () => {
    await api.finish()
    await onContinue()
  }

  return (
    <div className="page">
      <header className="top">
        <p>
          <strong>micro-viva</strong>
          {state && <span>{state.project}</span>}
          {state?.scope && <span>{state.scope}</span>}
        </p>
        {state?.phase === 'asking' && (
          <p>
            <span>
              Question {state.question.number} of {state.question.of}
            </span>
            <button className="quiet" onClick={stop}>
              Stop here
            </button>
          </p>
        )}
      </header>

      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}

      <main>
        {state?.phase === 'preparing' && <Preparing {...state} />}
        {state?.phase === 'error' && (
          <div className="preparing">
            <h1>This project can't be examined yet</h1>
            <pre className="error">{state.error}</pre>
          </div>
        )}
        {state?.phase === 'asking' && (
          <>
            <Question
              key={state.question.id}
              question={state.question}
              reveal={reveal}
              busy={busy}
              onAnswer={onAnswer}
              onContinue={onContinue}
            />
            <aside className="live">
              <h2>What you know so far</h2>
              <Understanding areas={state.areas.slice(0, 8)} active={state.question.area} />
            </aside>
          </>
        )}
        {state?.phase === 'done' && report && <Report project={state.project} report={report} />}
      </main>
    </div>
  )
}
