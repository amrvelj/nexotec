import type { TFunction } from 'i18next'
import { formatDate } from '../../../../shared/format'

/** «Einkauf begonnen von {Name}, {Datum}.» (ruling rr): the name as it stood when the draft was begun. */
export function draftStartedLine(t: TFunction, draft: { startedAt: string; startedByLabel?: string | null }, locale: string): string {
  const date = formatDate(draft.startedAt, locale)
  return draft.startedByLabel
    ? t('stockDetail.purchase.draft.started', { name: draft.startedByLabel, date })
    : t('stockDetail.purchase.draft.startedNoName', { date })
}
