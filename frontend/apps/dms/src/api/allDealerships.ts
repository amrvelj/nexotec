import { api } from './client'
import type { DealershipPage, DealershipRead } from './types'

/** Every Betrieb, page by page (the cursor list caps a page at 100). Platform staff's read; anyone else gets a 403. */
export async function allDealerships(): Promise<DealershipRead[]> {
  const items: DealershipRead[] = []
  let cursor: string | null = null
  do {
    const page: DealershipPage = await api.get<DealershipPage>(`/dealerships?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`)
    items.push(...page.items)
    cursor = page.nextCursor ?? null
  } while (cursor)
  return items
}
