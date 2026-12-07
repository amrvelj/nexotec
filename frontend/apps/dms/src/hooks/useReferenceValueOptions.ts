import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../api/client'
import type { ReferenceValueRead } from '../api/types'
import { SUPPORTED_LANGUAGES, type SupportedLanguage } from '../i18n'
import { loadReferenceList } from './referenceValuesBatch'

/** `{ value, label }` for a Mantine `Select`. */
export interface ReferenceValueOption {
  value: string
  label: string
}

export const LABEL_FIELD: Record<SupportedLanguage, 'labelDe' | 'labelFr' | 'labelIt' | 'labelEn'> = {
  de: 'labelDe',
  fr: 'labelFr',
  it: 'labelIt',
  en: 'labelEn',
}

// KAN-940: every list asked for in the same task travels in one batched
// request (`referenceValuesBatch.ts`), each still under its own query key.
// The batch carries every value; a picker keeps the active ones.
async function fetchReferenceValues(listCode: string, activeOnly: boolean): Promise<ReferenceValueRead[]> {
  const rows = await loadReferenceList(listCode)
  return activeOnly ? rows.filter((row) => row.active) : rows
}

/** The values a write may pick — what a dropdown offers. */
export function fetchActiveReferenceValues(listCode: string): Promise<ReferenceValueRead[]> {
  return fetchReferenceValues(listCode, true)
}

/** Every value of a list, retired ones included — what a stored code needs to
 * find its label, and what the reference-data admin screen edits. */
export function fetchAllReferenceValues(listCode: string): Promise<ReferenceValueRead[]> {
  return fetchReferenceValues(listCode, false)
}

export function resolveLanguage(raw: string): SupportedLanguage {
  return (SUPPORTED_LANGUAGES as readonly string[]).includes(raw) ? (raw as SupportedLanguage) : 'en'
}

/**
 * The active values of one reference list, labelled in the UI language and
 * sorted by the list's own `sortOrder` — the same set the server validates a
 * write against (`get_active_reference_value_codes`). Pass `null` to fetch
 * nothing (a closed dialog). `isMissingList` is a 404 for the list itself —
 * a legacy code group with no reference list — kept apart from any other
 * load failure so the caller can say which one happened.
 *
 * Each label carries its code (`Diesel (diesel)`): the admin picking a value
 * is mapping codes, and two values can share a label across languages. A row
 * whose label for the active language is blank renders as `⚠ <code>` — a
 * missing translation must be loud, per the i18n rule.
 */
export function useReferenceValueOptions(listCode: string | null): {
  options: ReferenceValueOption[]
  isLoading: boolean
  isError: boolean
  isMissingList: boolean
} {
  const { i18n } = useTranslation()
  const language = resolveLanguage(i18n.language)

  const query = useQuery({
    queryKey: ['reference-data', listCode, 'active'],
    queryFn: () => fetchActiveReferenceValues(listCode as string),
    enabled: listCode !== null,
    retry: false,
  })

  const options = useMemo<ReferenceValueOption[]>(() => {
    const field = LABEL_FIELD[language]
    return [...(query.data ?? [])]
      .sort((a, b) => a.sortOrder - b.sortOrder)
      .map((row) => {
        const label = row[field]
        return {
          value: row.valueCode,
          label:
            typeof label === 'string' && label.trim() !== ''
              ? `${label} (${row.valueCode})`
              : `⚠ ${row.valueCode}`,
        }
      })
  }, [query.data, language])

  return {
    options,
    isLoading: query.isLoading,
    isError: query.isError,
    isMissingList: query.error instanceof ApiError && query.error.status === 404,
  }
}
