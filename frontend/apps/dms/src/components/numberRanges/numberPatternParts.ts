export type NumberPatternPart =
  | { kind: 'literal'; text: string }
  | { kind: 'year' }
  | { kind: 'location' }
  | { kind: 'counter'; digits: number }

const TOKEN = /(\{[^{}]*\})/
const COUNTER = /^\{counter:([1-9])\}$/
const SEPARATORS_AROUND = /^[-/._]+|[-/._]+$/g

/**
 * KAN-1674 — what a number range's pattern prints, in order, for the dialog to say in words:
 * `SA-{year}-{counter:5}` is «SA», the year, five digits. The separators between the parts are not
 * parts. `null` when the pattern has a placeholder the server does not know or not exactly one
 * counter; the server's preview says what is wrong with it (`number_range.py::parse_pattern`).
 */
export function numberPatternParts(pattern: string): NumberPatternPart[] | null {
  const parts: NumberPatternPart[] = []
  for (const piece of pattern.split(TOKEN)) {
    const counter = COUNTER.exec(piece)
    if (counter) parts.push({ kind: 'counter', digits: Number(counter[1]) })
    else if (piece === '{year}') parts.push({ kind: 'year' })
    else if (piece === '{location_code}') parts.push({ kind: 'location' })
    else if (/[{}]/.test(piece)) return null
    else {
      const text = piece.replace(SEPARATORS_AROUND, '')
      if (text !== '') parts.push({ kind: 'literal', text })
    }
  }
  return parts.filter((part) => part.kind === 'counter').length === 1 ? parts : null
}
