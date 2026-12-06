// KAN-927 PR-3 (PRD-Stock FR-I-23; UI/UX Specification «Present mode»): the
// stock car full screen, for the moment the seller turns the monitor round.
import { useQuery } from '@tanstack/react-query'
import { Image, SimpleGrid, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { PresentMode, SpecGrid, slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { HostConfigurationCard } from '../../../vehicle'
import { formatCurrencyChf, formatDateOnly, formatKilometres } from '../../../../utils/format'
import { translatedStockConditionLabel } from '../../stockOptions'
import type { CatalogueSpecificationRead, ConfigurationRead, StockItemRead } from '../../../../api/types'

export interface StockPresentModeProps {
  /** The live record (FR-I-23: «a render of the live record, not a
   * snapshot»): the detail hands its own query's data, so a price changed a
   * minute ago is the price on the screen. */
  item: StockItemRead
  locale: string
  onExit: () => void
}

/**
 * What the customer sees: the photographs, the car's name, the hero facts,
 * the price with its discount, the technical data and the factory options.
 *
 * What is never rendered here, for any role (a presentation boundary, not a
 * permission one — ADR-049; the full detail is one «Beenden» away): cost,
 * purchase price, margin, supplier, notional input tax, the stock number and
 * other internal references, the location, the Wagenbuch, valuations, the
 * configuration's note and its internal badges, the deals, the row menu. The
 * component reads only the fields it shows; `StockPresentMode.render.test.tsx`
 * asserts the absence of the rest.
 */
export function StockPresentMode({ item, locale, onExit }: StockPresentModeProps) {
  const { t } = useTranslation()
  const price = item.effectivePrice ?? item.listPrice
  const discounted = item.listPrice != null && item.effectivePrice != null && Number(item.effectivePrice) < Number(item.listPrice)
  const facts = [
    { label: t('stockDetail.present.condition'), value: translatedStockConditionLabel(t, item.condition) },
    { label: t('stockDetail.spec.firstRegistrationDate'), value: item.firstRegistrationDate ? formatDateOnly(item.firstRegistrationDate, locale) : '—' },
    { label: t('stockDetail.spec.odometerKm'), value: item.odometerKm != null ? formatKilometres(item.odometerKm) : '—' },
    ...(item.exteriorColour ? [{ label: t('stockDetail.present.colour'), value: item.exteriorColour }] : []),
  ]

  return (
    <PresentMode onExit={onExit} exitLabel={t('stockDetail.present.exit')}>
      <Stack gap="xl" p="xl" maw={1200} mx="auto" data-testid="stock-present-mode">
        {item.configurationId && <CarPhotos configurationId={item.configurationId} />}

        <Stack gap={4}>
          <Text fw={700} style={{ fontSize: 34, lineHeight: 1.2 }}>
            {item.vehicleLabel}
          </Text>
          <div data-testid="present-price" style={{ fontSize: 30, fontWeight: 700 }}>
            {price != null ? formatCurrencyChf(Number(price)) : t('stockDetail.present.priceOnRequest')}
            {discounted && (
              <span style={{ marginLeft: 12, fontSize: 18, color: slate[4], textDecoration: 'line-through' }}>
                {formatCurrencyChf(Number(item.listPrice))}
              </span>
            )}
          </div>
          {discounted && (
            <Text size="md" c="dimmed" data-testid="present-discount">
              {t('stockDetail.present.discount', {
                amount: formatCurrencyChf(Number(item.listPrice) - Number(item.effectivePrice)),
              })}
            </Text>
          )}
        </Stack>

        <SpecGrid columns={4} items={facts} />

        {/* The one rendering of a configuration (configurationHosts.test.ts):
            under PresentMode it leaves out its note and internal badges, and
            it gets no «Konfiguration bearbeiten». */}
        {item.configurationId && <HostConfigurationCard configurationId={item.configurationId} technicalDataColumns={4} />}
      </Stack>
    </PresentMode>
  )
}

/**
 * The car's photographs at full width: the catalogue's large ones, when the
 * Betrieb's licence carries them (FR-C-09). Nothing is said when there are
 * none — the customer is not told about the dealer's provider contract. The
 * same reads as the configurator's (one cache), asked once per opening.
 */
function CarPhotos({ configurationId }: { configurationId: string }) {
  const configuration = useQuery({
    queryKey: ['configuration', configurationId],
    queryFn: () => api.get<ConfigurationRead>(`/configurations/${configurationId}`),
  })
  const variantId = configuration.data?.catalogueVariantId ?? null
  const specification = useQuery({
    queryKey: ['catalogue-variant-specification', variantId],
    queryFn: () => api.get<CatalogueSpecificationRead>(`/catalogue/variants/${variantId}/specification`),
    enabled: variantId != null,
    refetchOnWindowFocus: false,
  })
  const photos = [...(specification.data?.images ?? [])]
    .filter((image) => image.imageUrl && image.bildTyp !== 'S')
    .sort((a, b) => a.sequence - b.sequence)
  if (photos.length === 0) return null
  const [first, ...rest] = photos
  return (
    <Stack gap="md" data-testid="present-photos">
      <Image src={first.imageUrl} alt={configuration.data?.variantName ?? ''} radius="md" fit="cover" mah={560} />
      {rest.length > 0 && (
        <SimpleGrid cols={{ base: 2, md: 3 }} spacing="md">
          {rest.map((image) => (
            <Image key={image.imageKey} src={image.imageUrl} alt="" radius="md" fit="cover" h={220} />
          ))}
        </SimpleGrid>
      )}
    </Stack>
  )
}
