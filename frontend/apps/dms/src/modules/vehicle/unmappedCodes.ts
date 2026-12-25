import type { TFunction } from 'i18next'
import type { UnmappedCodeRead } from '../../api/types'

// KAN-1604 (Anto, 2026-12-25, option A) — a coded field the provider sent and
// Nexotec has not mapped reads «Unbekannt (Code 11)»; one the provider did not
// send keeps its dash. The server says which are which (`unmappedCodes`, by API
// field name) and gives our code number only, never the provider's wording.

export type UnmappedCodes = readonly UnmappedCodeRead[] | undefined

export function unmappedCodeOf(codes: UnmappedCodes, field: string): UnmappedCodeRead | undefined {
  return codes?.find((unmapped) => unmapped.field === field)
}

export function unmappedCodeText(t: TFunction, { code }: UnmappedCodeRead): string {
  return code != null ? t('configurator.unmapped.withCode', { code }) : t('configurator.unmapped.withoutCode')
}
