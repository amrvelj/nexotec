import { usePersistedPreference } from '../../../shared/usePersistedPreference'

interface KeyFiguresFoldPayload {
  schemaVersion: 1
  shown: boolean
}

const DEFAULTS: KeyFiguresFoldPayload = { schemaVersion: 1, shown: true }

/**
 * KAN-1205 (UIR-02, exit criterion 2): the key figures above the stock list fold away from
 * «Ansicht»; the choice is kept per user, as a preference record (`list:stock.keyFigures`). Not a
 * grid layout, so «Alle Grid-Layouts zurücksetzen» (`grid:*`) leaves it.
 */
export function useStockKeyFiguresFold(): { shown: boolean; setShown: (shown: boolean) => void } {
  const { value, update } = usePersistedPreference<KeyFiguresFoldPayload>(
    'list:stock.keyFigures',
    'dms.preferences.list.stock.keyFigures',
    DEFAULTS,
  )
  return { shown: value.shown, setShown: (shown) => update({ shown }) }
}
