import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Autocomplete } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { CatalogueBrandPage } from '../../../../api/types'
import { catalogueBrandName, suggestBrands } from '../../brandNames'

export interface BrandFieldProps {
  /** The field's visible label, translated by the caller. */
  label: string
  value: string
  onChange: (brand: string) => void
  /** A make that came from elsewhere (a configuration): left exactly as it is while it stands unchanged. */
  given?: string | null
  required?: boolean
  error?: ReactNode
}

const NO_BRANDS: readonly string[] = []

/**
 * KAN-948 (Anto, 2026-12-25) — a make typed by hand: a text field that proposes the catalogue's
 * brands from the first letter («Volk» → «VW») and, once left, spells a fully typed one as the
 * catalogue does («vw», «Volkswagen» → «VW»), where the seller sees it before saving. Anything else
 * stays as typed, without a message.
 *
 * The brands are the shared list the catalogue browser stores, asked for once the field is first
 * used and only as stored (`storedOnly`): using the field never sends auto-i-dat a counted request.
 * No connection, no list yet or a failed read: a plain text field.
 */
export function BrandField({ value, onChange, given = null, ...input }: BrandFieldProps) {
  const [used, setUsed] = useState(false)
  // Open from typing (or ↓), never from merely entering the field.
  const [listing, setListing] = useState(false)
  const inField = useRef(false)
  const stored = useQuery({
    queryKey: ['catalogue-brands', 'stored'],
    queryFn: () => api.get<CatalogueBrandPage>('/catalogue/brands?storedOnly=true'),
    enabled: used,
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  })
  const brands = useMemo(() => stored.data?.items.map((brand) => brand.name) ?? NO_BRANDS, [stored.data])
  const suggestions = useMemo(() => suggestBrands(value, brands), [value, brands])

  const spellAsCatalogue = () => {
    if (value === given) return
    const name = catalogueBrandName(value, brands)
    if (name !== null && name !== value) onChange(name)
  }

  // The list can answer after the seller has moved on: what he typed is spelled then. A list still
  // cached is there from the start, where nobody has touched the field.
  useEffect(() => {
    if (used && brands.length > 0 && !inField.current) spellAsCatalogue()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brands])

  return (
    <Autocomplete
      {...input}
      value={value}
      onChange={(typed) => {
        setListing(true)
        onChange(typed)
      }}
      data={suggestions}
      // `suggestBrands` has matched and ordered them already.
      filter={({ options }) => options}
      dropdownOpened={listing && suggestions.length > 0}
      // In the page only while it is open: one element carries the label, the field.
      comboboxProps={{ keepMounted: false }}
      onDropdownClose={() => setListing(false)}
      onFocus={() => {
        inField.current = true
        setUsed(true)
      }}
      onBlur={() => {
        inField.current = false
        setListing(false)
        spellAsCatalogue()
      }}
      onKeyDown={(event) => {
        if (event.key === 'ArrowDown') setListing(true)
        // Enter can submit the form without the field being left.
        if (event.key === 'Enter') spellAsCatalogue()
      }}
    />
  )
}
