import type { TFunction } from 'i18next'
import type { StatusItemRead } from '../../api/types'

/** A status item's sentence (KAN-223): its message key with its params, a number range's document
 * type in the UI language. The status page and the overview «Erweitert» say it alike. */
export function statusItemText(t: TFunction, item: StatusItemRead): string {
  const params: Record<string, string | number> = { ...item.params }
  if (typeof params.documentType === 'string') params.documentType = t(`numberRanges.documentType.${params.documentType}`)
  return t(item.messageKey, params)
}
