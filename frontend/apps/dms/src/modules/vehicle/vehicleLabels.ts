// KAN-919 — auto-i's texts often repeat what the line already says: a model
// description that starts with the brand («Land Rover Range Rover …» after
// «Land Rover»), a variant name that starts with the model group, a trim the
// variant name already ends with («2.0 T 300 S» · «S»). A car's line says
// each once. Words are compared whole and case-insensitively; nothing is
// dropped from the middle of a text.

const words = (text: string): string[] => text.trim().split(/\s+/).filter(Boolean)

const sameWords = (a: string[], b: string[]): boolean =>
  a.length === b.length && a.every((word, i) => word.toLocaleLowerCase() === b[i].toLocaleLowerCase())

/** `text` without `prefix` at its start, whole words only; `text` itself when it does not start with it. */
export function withoutLeadingWords(prefix: string | null | undefined, text: string): string {
  if (!prefix) return text
  const head = words(prefix)
  const all = words(text)
  if (head.length === 0 || head.length > all.length || !sameWords(all.slice(0, head.length), head)) return text
  return all.slice(head.length).join(' ')
}

/** Whether `text` ends with `tail`, whole words only. */
export function endsWithWords(text: string, tail: string | null | undefined): boolean {
  if (!tail) return false
  const end = words(tail)
  const all = words(text)
  return end.length > 0 && end.length <= all.length && sameWords(all.slice(all.length - end.length), end)
}

/**
 * The parts of a car's name (brand, model, variant, trim …), each said once:
 * a part's start that repeats the line so far — the whole line, its trailing
 * parts or the brand — is dropped, and a part the line already ends with is
 * left out. Empty parts are skipped.
 */
export function vehicleLabelParts(parts: Array<string | null | undefined>): string[] {
  const said: string[] = []
  for (const raw of parts) {
    if (!raw?.trim()) continue
    let part = raw.trim()
    const prefixes = [...said.map((_, i) => said.slice(i).join(' ')), said[0]]
    for (const prefix of prefixes) {
      const rest = withoutLeadingWords(prefix, part)
      if (rest !== part) {
        part = rest
        break
      }
    }
    if (!part || endsWithWords(said.join(' '), part)) continue
    said.push(part)
  }
  return said
}

/** `vehicleLabelParts` as one line. */
export function vehicleLabel(parts: Array<string | null | undefined>): string {
  return vehicleLabelParts(parts).join(' ')
}
