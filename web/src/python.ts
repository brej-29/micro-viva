/** Just enough Python tokenising to colour a function. */

export type Token = { text: string; kind: 'keyword' | 'string' | 'comment' | 'number' | 'plain' }

const PATTERN = new RegExp(
  [
    '(?<comment>#[^\\n]*)',
    '(?<string>[rbfuRBFU]{0,2}(?:"""[\\s\\S]*?"""|\'\'\'[\\s\\S]*?\'\'\'|"(?:\\\\.|[^"\\\\\\n])*"|\'(?:\\\\.|[^\'\\\\\\n])*\'))',
    '(?<keyword>\\b(?:and|as|assert|async|await|break|case|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|match|nonlocal|not|or|pass|raise|return|try|while|with|yield|None|True|False)\\b)',
    '(?<number>\\b\\d[\\d_]*(?:\\.\\d+)?(?:e[-+]?\\d+)?\\b)',
  ].join('|'),
  'g',
)

/** Tokens for each line, so a docstring that spans lines keeps its colour. */
export function highlight(source: string): Token[][] {
  const lines: Token[][] = [[]]
  const push = (text: string, kind: Token['kind']) => {
    text.split('\n').forEach((part, i) => {
      if (i > 0) lines.push([])
      if (part) lines[lines.length - 1].push({ text: part, kind })
    })
  }
  let at = 0
  for (const m of source.matchAll(PATTERN)) {
    push(source.slice(at, m.index), 'plain')
    const kind = Object.entries(m.groups ?? {}).find(([, v]) => v !== undefined)?.[0]
    push(m[0], (kind ?? 'plain') as Token['kind'])
    at = m.index + m[0].length
  }
  push(source.slice(at), 'plain')
  return lines
}
