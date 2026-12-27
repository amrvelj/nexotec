import { useEffect, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { CatalogueVariantRead } from '../../../../api/types'

/**
 * KAN-1316 (ADR-NEW-1316) — the values the opening of a car stored, for a draft that is not saved yet.
 *
 * A browse or a search stores a car without its price, its class and more; the specification read that opens
 * it (ADR-123) makes the provider's full answer arrive and stores it. The save copies what is stored, so the
 * configurator reads the stored variant once more as soon as the opening has ended (`openingEndedAt`, 0 until
 * then) and hands it over. That read is Nexotec's own (`GET /catalogue/variants/{id}`): the provider is not
 * asked. An opening that failed may still have stored the data, so it is read then too.
 *
 * `variantId` is null where there is nothing to fill: a manual configuration, and a saved one, whose values
 * change only at the advisor's request (FR-C-16). Answers whether the values are still on their way.
 */
export function useOpenedCatalogueValues(
  variantId: string | null,
  openingEndedAt: number,
  onValues: (variant: CatalogueVariantRead) => void,
): boolean {
  const stored = useQuery({
    queryKey: ['catalogue-variant', variantId, openingEndedAt],
    queryFn: () => api.get<CatalogueVariantRead>(`/catalogue/variants/${variantId}`),
    enabled: variantId !== null && openingEndedAt > 0,
    refetchOnWindowFocus: false,
    retry: false, // the draft stays as it was opened; the save copies what is stored either way
  })
  const onValuesRef = useRef(onValues)
  onValuesRef.current = onValues
  const variant = stored.data
  useEffect(() => {
    if (variant) onValuesRef.current(variant)
  }, [variant])
  return variantId !== null && !stored.isFetched
}
