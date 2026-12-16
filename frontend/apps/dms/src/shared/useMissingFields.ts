import { useCallback, useState } from 'react'

// KAN-847 — UI/UX Specification (Forms): «The submit button is disabled only while a request is in
// flight, never because the form is incomplete … Let the user submit and show them what is
// wrong.» A dialog names what its submit needs as `problems` — each field mapped to the sentence
// that says what is wrong with it, or `undefined` when it is fine — and calls `guard()` first
// in its submit: on the first submit with a problem the sentences show beside their fields
// (`error(field)`) and nothing is sent. They follow the form as it is edited, so a filled field's
// sentence goes away. `reset()` when the dialog opens again. The server still decides; these
// are mirrors of its shape checks, never a rule of their own (the PositionDialog pattern,
// KAN-810 PR-2).
export function useMissingFields<K extends string>(problems: Record<K, string | undefined>) {
  const [shown, setShown] = useState(false)
  const hasProblem = Object.values<string | undefined>(problems).some((p) => p !== undefined)

  const guard = (): boolean => {
    if (hasProblem) {
      setShown(true)
      return false
    }
    return true
  }

  const error = (field: K): string | undefined => (shown ? problems[field] : undefined)

  const reset = useCallback(() => setShown(false), [])

  // KAN-1180: `problems` lets a long form focus its first refused field after `guard()`.
  return { guard, error, reset, shown, problems }
}
