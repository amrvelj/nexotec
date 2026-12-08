import { useCallback, useState } from 'react'
import { isBelowLastKnown, parseMileage } from './mileage'

/**
 * KAN-950 — what a form needs from a mileage it holds as text: the kilometres (`km`, null when
 * empty or refused), `guard()` for its submit (false — and the field says why — while the text is
 * refused or a lower value is not confirmed), and `field` to spread on `MileageField`. A
 * confirmation holds for the value it was given; another value asks again.
 */
export function useMileageCheck(text: string, onChange: (text: string) => void, lastKnown: number | null | undefined) {
  const parsed = parseMileage(text)
  const km = parsed.kind === 'km' ? parsed.km : null
  const [confirmedKm, setConfirmedKm] = useState<number | null>(null)
  const [attempted, setAttempted] = useState(false)
  const below = isBelowLastKnown(km, lastKnown)
  const confirmed = below && confirmedKm === km
  const refused = parsed.kind === 'invalid' || parsed.kind === 'tooHigh'
  const blocked = refused || (below && !confirmed)

  const guard = (): boolean => {
    setAttempted(true)
    return !blocked
  }
  const reset = useCallback(() => {
    setConfirmedKm(null)
    setAttempted(false)
  }, [])

  return {
    km,
    empty: parsed.kind === 'empty',
    refused,
    blocked,
    guard,
    reset,
    field: {
      value: text,
      onChange,
      lastKnown,
      confirmed,
      onConfirmedChange: (checked: boolean) => setConfirmedKm(checked ? km : null),
      confirmMissing: attempted && below && !confirmed,
    },
  }
}
