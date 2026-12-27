// KAN-1265 PR 14b (Anto, 27.12.2026, ruling xx): «Fotos» on «Übersicht» — the car's first four photos as
// thumbnails, their count and «Alle Fotos», which opens «Fotos & Inserat». Read only: photos are added,
// removed and ordered on that tab. With none: «Noch keine Fotos» with «Fotos hinzufügen» (for a role that
// may publish). Under the presentation boundary («Kundenansicht», present mode) «Alle Fotos» opens the
// customer's photos and a car without photos shows no card.
import { useQuery } from '@tanstack/react-query'
import { Anchor, AspectRatio, Group, Image, SimpleGrid, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { OverviewCard, typography, usePresentMode } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { MediaRead } from '../../../../api/types'

const THUMBNAILS = 4

export interface CarPhotoThumbsProps {
  stockItemId: string
  vehicleLabel: string
  /** «Alle Fotos»: the tab the photos are on. */
  onOpenAll: () => void
  /** «Fotos hinzufügen» — given only to a role that may publish (`marketplace_publishing`). */
  onAdd?: () => void
}

export function CarPhotoThumbs({ stockItemId, vehicleLabel, onOpenAll, onAdd }: CarPhotoThumbsProps) {
  const { t } = useTranslation()
  const presenting = usePresentMode()
  // The hero's and «Fotos & Inserat»'s read (one cache).
  const mediaQuery = useQuery({
    queryKey: ['stock-item', stockItemId, 'media'],
    queryFn: () => api.get<MediaRead[]>(`/inventory/stock-items/${stockItemId}/media`),
  })
  // Nothing is claimed before the photos were read, nor when the read failed or was refused.
  if (!mediaQuery.isSuccess || !Array.isArray(mediaQuery.data)) return null
  const photos = [...mediaQuery.data].sort((a, b) => a.position - b.position)
  if (photos.length === 0 && presenting) return null

  return (
    <div data-testid="car-photo-thumbs">
      <OverviewCard title={t('stockDetail.overview.photos.title')}>
        {photos.length === 0 ? (
          <Group justify="space-between" gap="sm" py="xs">
            <Text size="sm" c="dimmed">
              {t('stockDetail.overview.photos.none')}
            </Text>
            {onAdd && (
              <Anchor component="button" type="button" fz="sm" fw={600} onClick={onAdd}>
                {t('stockDetail.overview.photos.add')}
              </Anchor>
            )}
          </Group>
        ) : (
          <>
            <Group justify="space-between" gap="sm" pb="xs">
              <span style={{ fontSize: typography.secondary.size, color: typography.meta.color }}>
                {t('stockDetail.hero.photoCount', { count: photos.length })}
              </span>
              <Anchor component="button" type="button" fz="sm" fw={600} onClick={onOpenAll}>
                {t('stockDetail.overview.photos.all')}
              </Anchor>
            </Group>
            <SimpleGrid cols={THUMBNAILS} spacing="xs">
              {photos.slice(0, THUMBNAILS).map((photo, index) => (
                <AspectRatio key={photo.id} ratio={4 / 3}>
                  <Image src={photo.url} alt={t('stockDetail.overview.photos.alt', { n: index + 1, car: vehicleLabel })} radius="sm" fit="cover" />
                </AspectRatio>
              ))}
            </SimpleGrid>
          </>
        )}
      </OverviewCard>
    </div>
  )
}
