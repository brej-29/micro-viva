/** The contract with src/microviva/server.py. */

export type Kind = 'predict' | 'trace' | 'break' | 'connect'

export interface Edit {
  line: number
  before: string
  after: string
  summary: string
}

export interface Code {
  path: string
  name: string
  first_line: number
  source: string
}

export interface Question {
  id: string
  kind: Kind
  area: string
  prompt: string
  call: string
  receiver: string | null
  edit: Edit | null
  mark: number[]
  options: string[]
  number: number
  of: number
  code: Code
  context: { constants: { path: string; source: string }[]; helpers: Code[] }
}

export interface Band {
  mean: number
  low: number
  high: number
  answers: number
}

export interface Area extends Band {
  area: string
  weight: number
  questions: number
}

export interface Reveal {
  id: string
  correct: boolean
  choice: number | null
  answer: number
  path: number[]
  chain: string[]
  options: { text: string; correct: boolean; why: string; edit: Edit | null }[]
  area: string
  before: Band
  after: Band
}

export interface Stats {
  tests: number
  calls_confirmed: number
  edits: number
  edits_tested: number
  examined: number
}

export type State = { project: string; scope: string } & (
  | { phase: 'preparing'; stage: string; detail: string }
  | { phase: 'error'; error: string }
  | { phase: 'asking'; question: Question; areas: Area[]; stats: Stats }
  | { phase: 'done'; question: null; areas: Area[]; stats: Stats }
)

export interface Gap {
  function: string
  line: number
  before: string
  after: string
  call: string
  receiver: string | null
  was: string
  now: string
  tests: number
}

export interface Report {
  overall: number
  asked: number
  correct: number
  unsure: number
  carried_over: number
  areas: Area[]
  read_next: (Code & { kind: Kind; asked: string; said: string; truth: string })[]
  gaps: Gap[]
  stats: Stats
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(
    `/api/${path}`,
    body === undefined
      ? undefined
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        },
  )
  if (!response.ok) {
    const problem = await response.json().catch(() => null)
    throw new Error(problem?.detail ?? `The server answered ${response.status}.`)
  }
  return response.json()
}

export const getState = () => call<State>('state')
export const getReport = () => call<Report>('report')
export const finish = () => call<State>('finish', {})
export const answer = (id: string, choice: number | null) =>
  call<Reveal>('answer', { id, choice })
