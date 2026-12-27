import type { QueryClient } from '@tanstack/react-query'
import type { StockItemRead } from '../../../../api/types'

/**
 * KAN-1311 — what follows every write of a stock car the detail answers with
 * the car: its cache takes the answer, and every read worked out from the car
 * is read again. The listing checks of «Nicht publiziert» and of the
 * Publikation tab (`…/publishing/<channel>`, `…/website-listing`) are the
 * server's judgement of the car's price, mileage, colour, purchase and photos;
 * before this, only «Einkauf stornieren» re-read them, so after «Einkauf
 * erfassen» or «Verkaufspreis speichern» the chip still read «✗ Verkaufspreis»
 * while the open-points count, worked out from the car itself, went down.
 * KAN-1265 PR 7: so is the car's «Verlauf» (each write may add an entry).
 */
export function stockItemWritten(queryClient: QueryClient, updated: StockItemRead): void {
  queryClient.setQueryData(['stock-item', updated.id], updated)
  void queryClient.invalidateQueries({ queryKey: ['stock-item', updated.id, 'publishing'] })
  void queryClient.invalidateQueries({ queryKey: ['stock-item', updated.id, 'website-listing'] })
  stockItemHistoryChanged(queryClient, updated.id)
}

/** The car's «Verlauf» (`CarHistory`). */
export const stockItemHistoryKey = (stockItemId: string) => ['stock-item', stockItemId, 'history'] as const

/**
 * KAN-1265 PR 7–8: a write that adds an entry to the car's «Verlauf» has it read again — every
 * stock write, a listing's publish and unpublish on any channel, a photo's add, removal or reorder.
 */
export function stockItemHistoryChanged(queryClient: QueryClient, stockItemId: string): void {
  void queryClient.invalidateQueries({ queryKey: stockItemHistoryKey(stockItemId) })
}

/**
 * KAN-926: a car deleted from stock leaves every read that lists cars — the Stock list with its
 * figures and view counts, the intake's «schon im Lager» and the stock search of a deal.
 */
export function stockItemDeleted(queryClient: QueryClient): void {
  for (const key of ['stock-items', 'stock-intake', 'stock-item-search']) {
    void queryClient.invalidateQueries({ queryKey: [key] })
  }
}
