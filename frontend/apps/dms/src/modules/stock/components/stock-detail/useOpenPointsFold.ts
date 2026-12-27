import { usePersistedPreference } from '../../../../shared/usePersistedPreference'

interface OpenPointsFoldPayload {
  schemaVersion: 1
  open: boolean
}

const DEFAULTS: OpenPointsFoldPayload = { schemaVersion: 1, open: true }

/**
 * KAN-1265 (Anto's ruling of 21.12.2026): the car page's open points are open
 * by default; the user's choice is kept per user, for every car, as a
 * preference record (`detail:stock.openPoints`). No grid layout, so the
 * «Alle Grid-Layouts zurücksetzen» reset (`grid:*`) leaves it.
 */
export function useOpenPointsFold(): { open: boolean; toggle: () => void } {
  const { value, update } = usePersistedPreference<OpenPointsFoldPayload>(
    'detail:stock.openPoints',
    'dms.preferences.detail.stock.openPoints',
    DEFAULTS,
  )
  return { open: value.open, toggle: () => update({ open: !value.open }) }
}
