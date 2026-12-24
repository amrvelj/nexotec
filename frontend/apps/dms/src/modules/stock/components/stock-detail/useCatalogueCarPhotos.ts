import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { CatalogueSpecificationRead } from '../../../../api/types'

type CatalogueImage = CatalogueSpecificationRead['images'][number]

export interface CatalogueCarPhotos {
  /** The catalogue's pictures of the car, by sequence (no schematic drawings). */
  photos: CatalogueImage[]
  /** Whether the read answered (or had nothing to ask): only then is «none» a fact. */
  answered: boolean
}

/**
 * The catalogue's pictures of a variant, when the Betrieb's licence carries
 * them (FR-C-09): the configurator's read (one cache), asked once. The present
 * mode shows them full width; the car page's hero, for a car that is not used
 * with no photos of its own (KAN-1265 PR 9b, rulings r, u). They are never the car's own
 * photos: none of them is ever sent to a listing.
 */
export function useCatalogueCarPhotos(variantId: string | null, enabled = true): CatalogueCarPhotos {
  const asked = enabled && variantId != null
  const specification = useQuery({
    queryKey: ['catalogue-variant-specification', variantId],
    queryFn: () => api.get<CatalogueSpecificationRead>(`/catalogue/variants/${variantId}/specification`),
    enabled: asked,
    refetchOnWindowFocus: false,
  })
  const photos = [...(specification.data?.images ?? [])]
    .filter((image) => image.imageUrl && image.bildTyp !== 'S')
    .sort((a, b) => a.sequence - b.sequence)
  return { photos, answered: !asked || specification.isSuccess || specification.isError }
}
