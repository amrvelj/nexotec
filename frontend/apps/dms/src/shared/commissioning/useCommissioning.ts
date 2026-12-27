import { createContext, useContext } from 'react'

/** The Betrieb a Nexotec employee opened with «Verwaltung öffnen». */
export interface ChosenBetrieb {
  id: string
  name: string
}

export interface Commissioning {
  /** Null while none is chosen — and always for anyone who is not platform staff. */
  chosen: ChosenBetrieb | null
  /** The chosen Betrieb's modules and status; undefined until read. */
  entitlements: readonly string[] | undefined
  status: string | undefined
  failed: boolean
  retry: () => void
  open: (betrieb: ChosenBetrieb) => void
  end: () => void
}

const NONE: Commissioning = {
  chosen: null,
  entitlements: undefined,
  status: undefined,
  failed: false,
  retry: () => {},
  open: () => {},
  end: () => {},
}

export const CommissioningContext = createContext<Commissioning>(NONE)

/** The Betrieb Nexotec staff are setting up (KAN-914; D-A-47, D-A-52) — `CommissioningProvider` says what it is. */
export function useCommissioning(): Commissioning {
  return useContext(CommissioningContext)
}
