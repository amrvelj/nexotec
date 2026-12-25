import { api } from '../../api/client'
import type { ExportPage } from '../../api/types'

/** Every export of a Betrieb, page by page (the API pages at most 100, oldest first): the list is read whole, as it
 * sorts, filters and counts in the browser (ADR-338) — never only the first page, which would leave the newest out.
 * Returns the shape of one page, every item in it. */
export async function allExports(path: string): Promise<ExportPage> {
  const items: ExportPage['items'] = []
  let cursor: string | null = null
  do {
    const params = new URLSearchParams({ limit: '100' })
    if (cursor) params.set('cursor', cursor)
    const page: ExportPage = await api.get<ExportPage>(`${path}?${params.toString()}`)
    items.push(...page.items)
    cursor = page.nextCursor ?? null
  } while (cursor)
  return { items, nextCursor: null }
}
