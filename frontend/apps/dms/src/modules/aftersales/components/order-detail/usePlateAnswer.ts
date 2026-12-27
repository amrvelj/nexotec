import { useCallback, useState } from 'react'
import { ApiError } from '../../../../api/client'
import type { VinEntry } from '../../../../api/types'
import { isStaleVersion } from '../../../../shared/apiRefusal'
import { holdersOf, type PlateHolder } from '../../../vehicle'

export type PlateFields = Pick<VinEntry, 'plateMoveFrom' | 'plateWechselschildWith'>

/** What goes with the VIN: the VIN to send (the known car's own for «Ja, dieses Fahrzeug») and the answer. */
export interface PlateAnswerRequest {
  vin: string
  fields: PlateFields
}

export const NEW_CAR = 'new'
export const WECHSELSCHILD = 'wechselschild'

/** The answer that names a known car, by its assignment. */
export function knownCar(holder: Pick<PlateHolder, 'plateId'>): string {
  return `car:${holder.plateId}`
}

/** What a request says for a new car on the plate, at the versions shown; null for any other answer. */
export function newCarFields(answer: string | null, holders: Pick<PlateHolder, 'plateId' | 'version'>[]): PlateFields | null {
  if (answer === NEW_CAR) return { plateMoveFrom: holders.map(({ plateId, version }) => ({ plateId, version })) }
  const [first] = holders
  if (answer === WECHSELSCHILD && first) {
    return { plateWechselschildWith: { plateId: first.plateId, version: first.version } }
  }
  return null
}

/**
 * KAN-942 (Anto, 2026-12-24): the car's plate enters the group's register with its VIN. The server
 * refuses a plate that is on another car (409 `plate_current_on_other_vehicle`) and names the car(s); the
 * desk answers one of three: the order's car is that car, it is a new car and the other loses the plate,
 * or both carry it as a Wechselschild. The answer goes back with the same request, at the versions shown.
 */
export function usePlateAnswer() {
  const [holders, setHolders] = useState<PlateHolder[] | null>(null)
  const [answer, setAnswer] = useState<string | null>(null)
  const [unanswered, setUnanswered] = useState(false)

  const reset = useCallback(() => {
    setHolders(null)
    setAnswer(null)
    setUnanswered(false)
  }, [])

  /** Null: the question is on screen and not answered — said there, nothing is sent. */
  const request = (vin: string): PlateAnswerRequest | null => {
    if (holders === null) return { vin, fields: {} }
    const fields = newCarFields(answer, holders)
    if (fields) return { vin, fields }
    const known = holders.find((holder) => knownCar(holder) === answer)
    if (known?.vin) return { vin: known.vin, fields: {} }
    setUnanswered(true)
    return null
  }

  /** Takes a refusal about the plate. True: it is the question itself, so no refusal is shown beside it. */
  const take = (err: unknown): boolean => {
    const found = holdersOf(err)
    if (found && found.length > 0) {
      setHolders(found)
      setAnswer(null)
      setUnanswered(false)
      return true
    }
    // The register changed since it was shown: the next try asks it again.
    if (isStaleVersion(err) || (err instanceof ApiError && err.details?.reason === 'plate_wechselschild_not_possible')) {
      reset()
    }
    return false
  }

  const choose = (value: string) => {
    setAnswer(value)
    setUnanswered(false)
  }

  return { holders, answer, unanswered, choose, request, take, reset }
}
