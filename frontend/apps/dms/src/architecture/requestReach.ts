// How an architecture test follows a piece of a screen's source to the request it sends (KAN-873, KAN-1700): from an
// `onClick`, or a dialog's body, through the same file's functions it calls. Reads source text, never runs it.

/** A request of any kind: a read, a save, a mutation of TanStack Query's. */
export const SENDS = /\bapi\.\w+\s*[<(]|\.mutate(?:Async)?\(|\bfetch\(/

/** A request that changes something. */
export const WRITES = /\bapi\.(?:post|put|patch|delete)\s*[<(]|\.mutate(?:Async)?\(|\bfetch\(/

/** The source of the function named `name` in `source` (`const name = (…) => …`, `function name(…) {…}`), or null. */
export function functionBody(source: string, name: string): string | null {
  const declared = new RegExp(`(?:const|let)\\s+${name}\\s*=|function\\s+${name}\\s*\\(`).exec(source)
  if (!declared) return null
  let i = declared.index + declared[0].length
  if (declared[0].startsWith('function')) {
    // Past the parameters (types may carry braces of their own), to the body's brace.
    i = skipBalanced(source, i - 1)
    i = source.indexOf('{', i)
    if (i < 0) return null
  } else {
    // The arrow outside the parameter list: `async (build: (l: L[]) => X) => {…}` skips the typed one.
    let depth = 0
    for (; i < source.length; i++) {
      const c = source[i]
      if (c === '(') depth++
      else if (c === ')') depth--
      else if (depth === 0 && source.startsWith('=>', i)) break
      else if (depth === 0 && (c === '\n' || c === ';')) break
    }
    if (!source.startsWith('=>', i)) {
      // Not an arrow (`const x = useCallback(…)`, `const x = y`): the initialiser's line.
      const end = source.indexOf('\n', declared.index)
      return source.slice(declared.index, end < 0 ? undefined : end)
    }
    i += 2
  }
  while (/\s/.test(source[i] ?? '')) i++
  const open = source[i]
  if (open !== '{' && open !== '(') {
    // An expression body (`run(async () => {…})`): up to the first line end outside brackets.
    let depth = 0
    for (let j = i; j < source.length; j++) {
      const c = source[j]
      if ('({['.includes(c)) depth++
      else if (')}]'.includes(c)) depth--
      if (depth < 0 || (depth === 0 && (c === '\n' || c === ';'))) return source.slice(i, j)
    }
    return source.slice(i)
  }
  const close = open === '{' ? '}' : ')'
  let depth = 0
  for (let j = i; j < source.length; j++) {
    if (source[j] === open) depth++
    else if (source[j] === close && --depth === 0) return source.slice(i, j + 1)
  }
  return source.slice(i)
}

/** The index just past the bracket group opening at `start` (`(`, `{`). */
export function skipBalanced(source: string, start: number): number {
  const open = source[start]
  const close = open === '(' ? ')' : '}'
  let depth = 0
  for (let j = start; j < source.length; j++) {
    if (source[j] === open) depth++
    else if (source[j] === close && --depth === 0) return j + 1
  }
  return source.length
}

/** Whether `code` sends what `sends` names (any request, unless told otherwise), directly or through the same file's
 * functions it calls. */
export function reachesRequest(source: string, code: string, sends: RegExp = SENDS, depth = 4, seen: Set<string> = new Set()): boolean {
  if (sends.test(code)) return true
  if (depth === 0) return false
  for (const [, name] of code.matchAll(/\b([A-Za-z_$][\w$]*)\s*(?:\(|\}|$)/g)) {
    if (seen.has(name)) continue
    seen.add(name)
    const body = functionBody(source, name)
    if (body !== null && reachesRequest(source, body, sends, depth - 1, seen)) return true
  }
  return false
}
