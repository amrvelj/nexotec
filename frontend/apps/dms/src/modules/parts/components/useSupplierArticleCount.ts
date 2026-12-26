import { useQuery } from '@tanstack/react-query'
import { api } from '../../../api/client'
import type { PartsArticlePage } from '../../../api/types'

/** How many articles carry a number of this supplier's: one read of one row (`limit=1`) for its total. The supplier
 * page's «Artikel» tab and the grid's «Alle» (KAN-1207) share it — one key, one request, one figure. */
export function useSupplierArticleCount(dealershipId: string, contactId: string) {
  return useQuery({
    queryKey: ['parts-articles', dealershipId, 'supplier-count', contactId],
    queryFn: () =>
      api.get<PartsArticlePage>(`/dealerships/${dealershipId}/parts/articles?${new URLSearchParams({ supplierContactId: contactId, limit: '1' }).toString()}`),
    enabled: dealershipId !== '' && contactId !== '',
  })
}
