// KAN-1265 (ADR-380 (6); Anto's ruling of 21.12.2026): the top of the one car
// page, always visible as the design board draws it. The car's name, S-number
// and badges are the detail header's (the kit's one identity header, ADR-061;
// badges: CarBadges.tsx); this card under it holds the photo, the six key facts
// and the sale price box. The open points and the six tabs follow in later
// pull requests.
import { useQuery } from '@tanstack/react-query'
import { Anchor, AspectRatio, Box, Card, Center, Grid, Image, Paper, SimpleGrid, Stack } from '@mantine/core'
import { Car } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, slate, slate25, typography } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { formatCurrencyChf, formatDateOnly, formatKilometres, formatNumber } from '../../../../utils/format'
import { useReferenceLabelLookup } from '../../../vehicle'
import { useCarReadings } from './useCarReadings'
import type { MediaRead, StockItemRead } from '../../../../api/types'

const FACT_LISTS = ['fuel_type', 'transmission'] as const
const NO_LISTS: readonly string[] = []

/** The kit's micro-label role (§ Typography): the board's uppercase captions. */
const MICRO_LABEL = {
  fontSize: typography.microLabel.size,
  fontWeight: typography.microLabel.weight,
  letterSpacing: typography.microLabel.letterSpacing,
  textTransform: typography.microLabel.transform,
  color: typography.microLabel.color,
} as const

export interface CarHeroProps {
  item: StockItemRead
  locale: string
  /** «Preis ändern» — given only when the user's role may write the price
   * (`stock_items`); the link shows only once a price exists. */
  onChangePrice?: () => void
}

/**
 * Photo · six key facts · sale price box.
 *
 * The photo is the car's first own photo (the item's media, by position).
 * Catalogue pictures are not counted as photos here: whether an ordered car's
 * catalogue pictures stand in for its own is an open question to Anto.
 */
export function CarHero({ item, locale, onChangePrice }: CarHeroProps) {
  const { t } = useTranslation()
  const { configuration, firstRegistrationDate, odometerKm } = useCarReadings(item)
  // Asked once the configuration names a code, so the lists travel with the
  // configuration card's in one request (KAN-940).
  const labels = useReferenceLabelLookup(configuration?.fuelType || configuration?.transmission ? FACT_LISTS : NO_LISTS)
  // The Publikation tab's own read (one cache).
  const mediaQuery = useQuery({
    queryKey: ['stock-item', item.id, 'media'],
    queryFn: () => api.get<MediaRead[]>(`/inventory/stock-items/${item.id}/media`),
  })
  const photosRead = mediaQuery.isSuccess && Array.isArray(mediaQuery.data)
  const photos = photosRead ? [...mediaQuery.data].sort((a, b) => a.position - b.position) : []

  const isNew = item.condition === 'new'
  // The board's ordered car — new, in the pipeline, with no location yet — is on its way.
  // A trade-in not here yet («Noch bei der Kundin, kommt am …») needs its handover date,
  // which the stock read lacks: «—» until KAN-1265 PR 8 brings it.
  const onTheWay = isNew && item.lifecycleStatus === 'pipeline' && !item.locationLabel
  const facts: Array<{ id: string; label: string; value: string }> = [
    {
      id: 'firstRegistration',
      label: t('stockDetail.hero.facts.firstRegistration'),
      value: firstRegistrationDate ? formatDateOnly(firstRegistrationDate, locale) : isNew ? t('stockDetail.hero.facts.newCar') : '—',
    },
    {
      id: 'odometer',
      label: t('stockDetail.hero.facts.odometer'),
      value: odometerKm != null ? formatKilometres(odometerKm) : isNew ? t('stockDetail.hero.facts.exWorks') : '—',
    },
    {
      id: 'fuel',
      label: t('stockDetail.hero.facts.fuel'),
      value: configuration?.fuelType ? labels.label('fuel_type', configuration.fuelType) : '—',
    },
    {
      id: 'transmission',
      label: t('stockDetail.hero.facts.transmission'),
      value: configuration?.transmission ? labels.label('transmission', configuration.transmission) : '—',
    },
    {
      id: 'location',
      label: t('stockDetail.hero.facts.location'),
      value: item.locationLabel ?? (onTheWay ? t('stockDetail.hero.facts.onTheWay') : '—'),
    },
    {
      id: 'daysInStock',
      label: t('stockDetail.hero.facts.daysInStock'),
      value: item.daysInStock != null ? formatNumber(item.daysInStock) : '—',
    },
  ]

  return (
    <Card component="section" data-testid="car-hero" aria-label={item.vehicleLabel} withBorder radius="lg" shadow="sm" padding="lg">
      <Grid gutter="lg" align="flex-start">
        <Grid.Col span={{ base: 12, sm: 5, lg: 3 }}>
          <HeroPhoto url={photos[0]?.url ?? null} count={photos.length} empty={photosRead && photos.length === 0} alt={item.vehicleLabel} />
        </Grid.Col>
        <Grid.Col span={{ base: 12, sm: 7, lg: 6 }}>
          <SimpleGrid component="dl" data-testid="car-hero-facts" cols={{ base: 2, md: 3 }} spacing="lg" verticalSpacing="md" m={0}>
            {facts.map((fact) => (
              <Box key={fact.id} data-testid={`car-hero-fact-${fact.id}`} miw={0}>
                <dt style={MICRO_LABEL}>{fact.label}</dt>
                <dd style={{ margin: 0, fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: slate[9] }}>
                  {fact.value}
                </dd>
              </Box>
            ))}
          </SimpleGrid>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 3 }}>
          <PriceBox effectivePrice={item.effectivePrice} onChangePrice={onChangePrice} />
        </Grid.Col>
      </Grid>
    </Card>
  )
}

/**
 * «Noch keine Fotos» only once the photos were read and there are none
 * (`empty`): while the read is on its way, or when it failed or was refused
 * (the publishing routes answer 404 to a Betrieb without the sales module),
 * the placeholder claims nothing.
 */
function HeroPhoto({ url, count, empty, alt }: { url: string | null; count: number; empty: boolean; alt: string }) {
  const { t } = useTranslation()
  return (
    <Box pos="relative" data-testid="car-hero-photo">
      <AspectRatio ratio={4 / 3}>
        {url ? (
          <Image src={url} alt={alt} radius="md" fit="cover" />
        ) : (
          <Center style={{ backgroundColor: slate[1], borderRadius: 'var(--mantine-radius-md)' }}>
            <Car size={48} color={slate[4]} aria-hidden="true" />
          </Center>
        )}
      </AspectRatio>
      {(url || empty) && (
        <Box pos="absolute" left="var(--mantine-spacing-xs)" bottom="var(--mantine-spacing-xs)">
          {url ? <Badge tone="slate">{t('stockDetail.hero.photoCount', { count })}</Badge> : <Badge tone="warning">{t('stockDetail.hero.noPhotos')}</Badge>}
        </Box>
      )}
    </Box>
  )
}

/**
 * The sale price: the Effektivpreis, the price the listing carries (a change
 * goes into the listing). Gross, incl. MWST (ADR-057). The board's Kostenbasis
 * and Marge rows, with their «intern» footnote, wait for server-computed
 * fields on the stock read (ADR-254, ADR-291; a later pull request): the
 * screen never computes them. Present mode (FR-I-23) renders none of this —
 * it is its own screen over the page.
 */
function PriceBox({ effectivePrice, onChangePrice }: { effectivePrice: string | null; onChangePrice?: () => void }) {
  const { t } = useTranslation()
  return (
    <Paper data-testid="car-hero-price" withBorder radius="md" p="md" style={{ backgroundColor: slate25 }}>
      <Stack gap="xs" align="flex-start">
        <span style={MICRO_LABEL}>{t('stockDetail.hero.price.caption')}</span>
        <span
          data-testid="car-hero-price-amount"
          style={{
            fontSize: typography.pageTitle.size,
            fontWeight: typography.pageTitle.weight,
            letterSpacing: typography.pageTitle.letterSpacing,
            color: slate[9],
          }}
        >
          {effectivePrice != null ? formatCurrencyChf(effectivePrice) : '—'}
        </span>
        <span style={{ fontSize: typography.meta.size, color: typography.meta.color }}>
          {t(effectivePrice != null ? 'stockDetail.hero.price.inclVat' : 'stockDetail.hero.price.none')}
        </span>
        {effectivePrice != null && onChangePrice && (
          <Anchor component="button" type="button" fz="sm" onClick={onChangePrice} data-car-hero-change-price>
            {t('stockDetail.hero.price.change')}
          </Anchor>
        )}
      </Stack>
    </Paper>
  )
}
