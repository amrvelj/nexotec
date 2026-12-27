import { useMemo } from 'react'
import { useQueries } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { FilterEditorValue } from '@nexotec/ui-kit'
import type { ReferenceValueRead } from '../../../api/types'
import { LABEL_FIELD, fetchAllReferenceValues, resolveLanguage } from '../../../shared/useReferenceValueOptions'

/** KAN-1321, KAN-1310: the reference lists behind «Treibstoff», «Getriebe» and «Karosserie», by the
 * Stock grid's field. */
export const CAR_FACT_LISTS = { fuelType: 'fuel_type', transmission: 'transmission', bodyStyle: 'body_style' } as const
type CarFactField = keyof typeof CAR_FACT_LISTS
const FIELDS: readonly CarFactField[] = ['fuelType', 'transmission', 'bodyStyle']

export function isCarFactField(id: string): id is CarFactField {
  // Own keys only: `in` would also take an inherited name such as `toString` (KAN-1644).
  return Object.hasOwn(CAR_FACT_LISTS, id)
}

/** Shown while a list's labels are on their way — never the raw code (as `useReferenceLabelLookup`). */
const PENDING = '…'

export interface CarFactValues {
  /** What each of the three columns offers to tick in its filter: the list's active values in the UI
   * language, in the list's own order — the codes the server compares (ADR-044). */
  values: Record<CarFactField, FilterEditorValue[]>
  /** A stored code's label in the UI language; `⚠ <code>` for one its list lacks or does not name in
   * that language (loud, never the raw code silently), «…» while the list loads. A body its loaded
   * list lacks is the own text of a car without a configuration, shown as written (KAN-1310). */
  label: (field: CarFactField, code: string) => string
}

/** The three lists, read whole (retired values too, so an old code keeps its label) under the keys
 * `useReferenceLabelLookup` uses, so the screen shares one cached read. Stable between renders
 * until a list or the language changes, so the grid's columns are not rebuilt on every render. */
export function useCarFactValues(): CarFactValues {
  const { i18n } = useTranslation()
  const field = LABEL_FIELD[resolveLanguage(i18n.language)]
  const results = useQueries({
    queries: FIELDS.map((name) => ({
      queryKey: ['reference-data', CAR_FACT_LISTS[name], 'all'],
      queryFn: () => fetchAllReferenceValues(CAR_FACT_LISTS[name]),
      staleTime: 5 * 60 * 1000,
      retry: false,
    })),
  })
  const fuel = results[0]
  const gearbox = results[1]
  const body = results[2]
  const fuelRows = fuel?.data
  const gearboxRows = gearbox?.data
  const bodyRows = body?.data
  const fuelSettled = Boolean(fuel?.isSuccess || fuel?.isError)
  const gearboxSettled = Boolean(gearbox?.isSuccess || gearbox?.isError)
  const bodySettled = Boolean(body?.isSuccess || body?.isError)

  return useMemo(() => {
    const text = (row: ReferenceValueRead) => {
      const label = row[field]
      return typeof label === 'string' && label.trim() !== '' ? label : `⚠ ${row.valueCode}`
    }
    const offered = (rows: ReferenceValueRead[] | undefined): FilterEditorValue[] =>
      [...(rows ?? [])]
        .filter((row) => row.active)
        .sort((a, b) => a.sortOrder - b.sortOrder)
        .map((row) => ({ value: row.valueCode, label: text(row) }))
    const byField = { fuelType: fuelRows, transmission: gearboxRows, bodyStyle: bodyRows }
    const settled = { fuelType: fuelSettled, transmission: gearboxSettled, bodyStyle: bodySettled }
    return {
      values: { fuelType: offered(fuelRows), transmission: offered(gearboxRows), bodyStyle: offered(bodyRows) },
      label: (name: CarFactField, code: string) => {
        if (!settled[name]) return PENDING
        const row = byField[name]?.find((r) => r.valueCode === code)
        if (row) return text(row)
        return name === 'bodyStyle' && bodyRows ? code : `⚠ ${code}`
      },
    }
  }, [field, fuelRows, gearboxRows, bodyRows, fuelSettled, gearboxSettled, bodySettled])
}
