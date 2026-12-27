// KAN-1265 PR 14b (Anto, 21.12.2026 and 27.12.2026, rulings zz, aaa, bbb): what the customer sees of the car
// page — in the page («Kundenansicht», the Stock list's switch for the session) and full screen (present mode,
// «Präsentieren»), the same: the hero, then three tabs, «Übersicht» without the internal card, «Fotos & Inserat»
// with the photos only and «Technik & Ausstattung». Rendered under the presentation boundary (the kit's
// `PresentationBoundary`, or `PresentMode`), so every part leaves out what is internal for every role: no
// cost, margin, supplier, Standort, Standtage, Lagernummer, VIN, Kontrollschild, internal note, Wagenbuch,
// valuation, open point, «Verlauf» or action. A presentation boundary, never a permission check (ADR-049).
import type { ReactNode } from 'react'
import { AspectRatio, Image, SimpleGrid, Stack } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { DetailTabs, OverviewCard, slate, usePresentMode, type DetailTab } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { formatCurrencyChf, formatDateOnly, formatKilometres, formatNumber } from '../../../../shared/format'
import { ConfigurationPaidExtras, HostConfigurationCard, hasPaidExtras } from '../../../vehicle'
import { purchaseBooked } from '../stockRowMenu'
import { CarHero } from './CarHero'
import { CarEquipmentCard } from './CarEquipmentCard'
import { CarPhotoThumbs } from './CarPhotoThumbs'
import { CarVehicleDataCard, type VehicleDataRow } from './CarVehicleDataCard'
import { isTradeInStockItem } from './tradeIn'
import { useCarReadings } from './useCarReadings'
import { useCarSpecFacts } from './carSpecFacts'
import { useCatalogueCarPhotos } from './useCatalogueCarPhotos'
import { isCustomerTab, type CustomerTab } from './customerTabs'
import type { MediaRead, StockItemRead } from '../../../../api/types'

export interface CarCustomerViewProps {
  item: StockItemRead
  locale: string
  activeTab: CustomerTab
  onTabChange: (tab: CustomerTab) => void
}

export function CarCustomerView({ item, locale, activeTab, onTabChange }: CarCustomerViewProps) {
  const { t } = useTranslation()
  const photos = useOwnPhotos(item.id)
  const tabs: DetailTab[] = [
    { id: 'details', label: t('stockDetail.tabs.details') },
    { id: 'publishing', label: t('stockDetail.tabs.publishing'), count: photos.length > 0 ? photos.length : undefined },
    { id: 'technical', label: t('stockDetail.tabs.technical') },
  ]
  return (
    <Stack gap={20} data-testid="car-presentation">
      <CarHero item={item} locale={locale} />
      <DetailTabs tabs={tabs} activeTab={activeTab} onTabChange={(tab) => onTabChange(isCustomerTab(tab) ? tab : 'details')} />
      {activeTab === 'details' && <CarCustomerOverview item={item} locale={locale} onOpenPhotos={() => onTabChange('publishing')} />}
      {activeTab === 'publishing' && <CarCustomerPhotos item={item} />}
      {activeTab === 'technical' && (
        <Stack gap={16}>
          {/* Under the boundary the card leaves out its note, its internal badges and the configurator. */}
          {item.configurationId && (
            <OverviewCard title={t('stockDetail.configuration.title')}>
              <HostConfigurationCard configurationId={item.configurationId} technicalDataColumns={4} hostShowsRegistrationAndMileage />
            </OverviewCard>
          )}
          <CarEquipmentCard stockItemId={item.id} />
        </Stack>
      )}
    </Stack>
  )
}

/** The car's own photos by position; empty until read, and when the read failed or was refused. */
function useOwnPhotos(stockItemId: string): MediaRead[] {
  // The hero's, «Fotos & Inserat»'s and «Fotos»' read (one cache).
  const mediaQuery = useQuery({
    queryKey: ['stock-item', stockItemId, 'media'],
    queryFn: () => api.get<MediaRead[]>(`/inventory/stock-items/${stockItemId}/media`),
  })
  return mediaQuery.isSuccess && Array.isArray(mediaQuery.data) ? [...mediaQuery.data].sort((a, b) => a.position - b.position) : []
}

/**
 * Ruling aaa: the car's facts only — Erstinverkehrsetzung, Kilometerstand, Aussenfarbe, Karosserie, Motor,
 * Getriebe / Antrieb, Letzte MFK, Vorbesitzer, Serviceheft (an Occasion's three) and the price; then an
 * ordered car's «Bestellte Konfiguration» and «Fotos». Read only.
 */
export function CarCustomerOverview({ item, locale, onOpenPhotos }: { item: StockItemRead; locale: string; onOpenPhotos: () => void }) {
  const { t } = useTranslation()
  const { configuration, firstRegistrationDate, odometerKm } = useCarReadings(item)
  const specFacts = useCarSpecFacts(item, configuration)
  const used = item.condition === 'used'
  const price = item.effectivePrice ?? item.listPrice
  const discounted = item.listPrice != null && item.effectivePrice != null && Number(item.effectivePrice) < Number(item.listPrice)
  const rows: VehicleDataRow[] = [
    {
      id: 'firstRegistration',
      label: t('stockDetail.spec.firstRegistrationDate'),
      value: firstRegistrationDate ? formatDateOnly(firstRegistrationDate, locale) : item.condition === 'new' ? t('stockDetail.hero.facts.newCar') : '—',
    },
    {
      id: 'odometer',
      label: t('stockDetail.spec.odometerKm'),
      value: odometerKm != null ? formatKilometres(odometerKm) : item.condition === 'new' ? t('stockDetail.hero.facts.exWorks') : '—',
    },
    { id: 'exteriorColour', label: t('stockDetail.overview.vehicleData.exteriorColour'), value: item.exteriorColour ?? '—' },
    { id: 'body', label: t('stockDetail.overview.vehicleData.body'), value: specFacts.body ?? '—' },
    { id: 'engine', label: t('stockDetail.overview.vehicleData.engine'), value: specFacts.engine ?? '—' },
    { id: 'gearboxDrive', label: t('stockDetail.overview.vehicleData.gearboxDrive'), value: specFacts.gearboxDrive ?? '—' },
    // As on the staff page: the three used-car facts are an Occasion's alone (Anto, 23.12.2026, KAN-1263).
    ...(used
      ? [
          { id: 'lastMfk', label: t('stockDetail.usedCar.lastMfk'), value: item.lastMfkDate ? formatDateOnly(item.lastMfkDate, locale) : '—' },
          {
            id: 'previousOwners',
            label: t('stockDetail.usedCar.previousOwners'),
            value: item.previousOwnerCount != null ? formatNumber(item.previousOwnerCount) : '—',
          },
          {
            id: 'serviceBook',
            label: t('stockDetail.usedCar.serviceBook'),
            value: item.serviceBookComplete == null ? '—' : t(item.serviceBookComplete ? 'common.yes' : 'common.no'),
          },
        ]
      : []),
    {
      id: 'price',
      label: t('stockDetail.overview.vehicleData.price'),
      value: (
        <span data-testid="presentation-price">
          {price != null ? formatCurrencyChf(Number(price)) : t('stockDetail.present.priceOnRequest')}
          {discounted && (
            <span style={{ marginLeft: 8, color: slate[4], fontWeight: 400, textDecoration: 'line-through', whiteSpace: 'nowrap' }}>{formatCurrencyChf(Number(item.listPrice))}</span>
          )}
        </span>
      ),
    },
  ]
  const ordered = !purchaseBooked(item) && !isTradeInStockItem(item)
  return (
    <Stack gap={16} data-testid="presentation-overview">
      <CarVehicleDataCard rows={rows} />
      {ordered && item.condition === 'new' && configuration && hasPaidExtras(configuration) && (
        <OverviewCard title={t('stockDetail.orderedConfiguration.title')}>
          <ConfigurationPaidExtras configuration={configuration} listPrice={item.listPrice} />
        </OverviewCard>
      )}
      <CarPhotoThumbs stockItemId={item.id} vehicleLabel={item.vehicleLabel} onOpenAll={onOpenPhotos} />
    </Stack>
  )
}

/**
 * «Fotos & Inserat» with the photos only: the car's own photos, large; a car that is not used with none of its
 * own shows the catalogue's pictures (ruling r), as the hero does; none of either: nothing, as the hero says nothing —
 * «Noch keine Fotos» is an open point of the working page, never said to the customer (main's present mode said none).
 */
function CarCustomerPhotos({ item }: { item: StockItemRead }) {
  const { t } = useTranslation()
  const own = useOwnPhotos(item.id)
  const { configuration } = useCarReadings(item)
  const catalogue = useCatalogueCarPhotos(configuration?.catalogueVariantId ?? null, item.condition !== 'used' && own.length === 0)
  const images: Array<{ key: string; url: string }> =
    own.length > 0 ? own.map((photo) => ({ key: photo.id, url: photo.url })) : catalogue.photos.flatMap((photo) => (photo.imageUrl ? [{ key: photo.imageKey, url: photo.imageUrl }] : []))
  return (
    <div data-testid="present-photos">
      {images.length > 0 && <PhotoWall images={images} alt={(n) => t('stockDetail.overview.photos.alt', { n, car: item.vehicleLabel })} />}
    </div>
  )
}

function PhotoWall({ images, alt }: { images: Array<{ key: string; url: string }>; alt: (n: number) => string }): ReactNode {
  const presenting = usePresentMode()
  const [first, ...rest] = images
  return (
    <Stack gap="md">
      <Image src={first.url} alt={alt(1)} radius="md" fit="cover" mah={presenting ? 560 : 480} />
      {rest.length > 0 && (
        <SimpleGrid cols={{ base: 2, md: 3 }} spacing="md">
          {rest.map((image, index) => (
            <AspectRatio key={image.key} ratio={4 / 3}>
              <Image src={image.url} alt={alt(index + 2)} radius="md" fit="cover" />
            </AspectRatio>
          ))}
        </SimpleGrid>
      )}
    </Stack>
  )
}
