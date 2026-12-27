// KAN-1265 (ADR-380 (6); Anto's ruling of 21.12.2026): the top of the one car
// page, always visible as the design board draws it. The car's name, S-number
// and badges are the detail header's (the kit's one identity header, ADR-061;
// badges: CarBadges.tsx); this card under it holds the photo, the six key facts
// and the sale price box with the cost basis and the margin (PR 4). The six tabs
// follow in later pull requests.
import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Anchor, AspectRatio, Box, Card, Center, Grid, Image, Paper, SimpleGrid, Stack } from '@mantine/core'
import { Car } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, semantic, slate, slate25, typography, usePresentMode } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { formatCurrencyChf, formatDateOnly, formatKilometres, formatNumber } from '../../../../shared/format'
import { UnmappedCodeValue, useReferenceLabelLookup } from '../../../vehicle'
import { useCarReadings } from './useCarReadings'
import { useCatalogueCarPhotos } from './useCatalogueCarPhotos'
import { isLoss, useMarginFiguresShown } from './carMargin'
import { translatedStockConditionLabel } from '../../stockOptions'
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
 * The photo is the car's first own photo (the item's media, by position). A
 * new car, a demo car or a Tageszulassung with none of its own shows the
 * catalogue's pictures, «n Katalogbilder», bought or not, until its first own
 * photo (Anto, 24.12.2026, rulings r, u); a used car never does. They stay the
 * catalogue's: «Keine Fotos» stays open and no listing carries them.
 */
export function CarHero({ item, locale, onChangePrice }: CarHeroProps) {
  const { t } = useTranslation()
  // KAN-1265 PR 14b (rulings zz, aaa): under the presentation boundary — «Kundenansicht», present mode — the
  // customer's top: no Standort or Standtage (the colour and the condition in their place), no cost or margin.
  const presenting = usePresentMode()
  const { configuration, configurationSettled, firstRegistrationDate, odometerKm } = useCarReadings(item)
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
  // Ruling u: a demo car and a Tageszulassung too; a used car never.
  const wantsCatalogue = item.condition !== 'used' && photosRead && photos.length === 0
  const catalogue = useCatalogueCarPhotos(configuration?.catalogueVariantId ?? null, wantsCatalogue)
  const heroPhoto = ((): HeroPhotoProps => {
    if (photos.length > 0) return { url: photos[0].url, count: photos.length, kind: 'own', empty: false }
    if (!wantsCatalogue) return { url: null, count: 0, kind: 'own', empty: photosRead }
    // Nothing is claimed until the configuration and its catalogue answered.
    if (!configurationSettled || !catalogue.answered) return { url: null, count: 0, kind: 'own', empty: false }
    if (catalogue.photos.length > 0) {
      return { url: catalogue.photos[0].imageUrl, count: catalogue.photos.length, kind: 'catalogue', empty: false }
    }
    return { url: null, count: 0, kind: 'own', empty: true }
  })()
  // The board's ordered car — new, in the pipeline, with no location yet — is on its way.
  // A trade-in not here yet («Noch bei der Kundin, kommt am …») needs its handover date,
  // which the stock read lacks: «—» until KAN-1265 PR 8 brings it.
  const onTheWay = isNew && item.lifecycleStatus === 'pipeline' && !item.locationLabel
  // KAN-1604: a fact the provider sent and Nexotec has not mapped is told apart from one it did not send —
  // on the working page only: to the customer it is not set (the configurator rule, «except … under PresentMode»).
  const absentFact = (field: 'fuelType' | 'transmission') => (
    <UnmappedCodeValue codes={presenting ? undefined : configuration?.unmappedCodes} field={field} absent="—" />
  )
  const facts: Array<{ id: string; label: string; value: ReactNode }> = [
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
      value: configuration?.fuelType ? labels.label('fuel_type', configuration.fuelType) : absentFact('fuelType'),
    },
    {
      id: 'transmission',
      label: t('stockDetail.hero.facts.transmission'),
      value: configuration?.transmission ? labels.label('transmission', configuration.transmission) : absentFact('transmission'),
    },
    ...(presenting
      ? [
          { id: 'colour', label: t('stockDetail.present.colour'), value: item.exteriorColour ?? '—' },
          { id: 'condition', label: t('stockDetail.present.condition'), value: translatedStockConditionLabel(t, item.condition) },
        ]
      : [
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
        ]),
  ]

  return (
    <Card component="section" data-testid="car-hero" aria-label={item.vehicleLabel} withBorder radius="lg" shadow="sm" padding="lg">
      <Grid gutter="lg" align="flex-start">
        <Grid.Col span={{ base: 12, sm: 5, lg: 3 }}>
          <HeroPhoto
            {...heroPhoto}
            // «Noch keine Fotos» is an open point of the working page, never said to the customer.
            empty={heroPhoto.empty && !presenting}
            alt={heroPhoto.kind === 'catalogue' ? t('stockDetail.hero.catalogueAlt', { car: item.vehicleLabel }) : item.vehicleLabel}
          />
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
          {presenting ? <CustomerPriceBox item={item} /> : <PriceBox item={item} onChangePrice={onChangePrice} />}
        </Grid.Col>
      </Grid>
    </Card>
  )
}

/**
 * «Noch keine Fotos» only once the photos were read and there are none
 * (`empty`): while the read is on its way, or when it failed or was refused
 * (the publishing routes answer 404 to a Betrieb without the sales module),
 * the placeholder claims nothing. A catalogue picture says so: «n Katalogbilder».
 */
interface HeroPhotoProps {
  url: string | null
  count: number
  kind: 'own' | 'catalogue'
  empty: boolean
}

function HeroPhoto({ url, count, kind, empty, alt }: HeroPhotoProps & { alt: string }) {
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
          {url ? <Badge tone="slate">{t(kind === 'catalogue' ? 'stockDetail.hero.catalogueCount' : 'stockDetail.hero.photoCount', { count })}</Badge> : <Badge tone="warning">{t('stockDetail.hero.noPhotos')}</Badge>}
        </Box>
      )}
    </Box>
  )
}

/**
 * The sale price: the Effektivpreis, the price the listing carries (a change
 * goes into the listing). Gross, incl. MWST (ADR-057). Under it the board's
 * Kostenbasis and Marge rows with their «intern» footnote (KAN-1265 PR 4): the
 * server's figures (KAN-1327; Anto, 24.12.2026: the price incl. MWST minus what was paid incl. VAT),
 * never computed here; «offen» while one is not known (a car not bought, no sale
 * price yet). A reader of Bestand and Verkauf both «ohne Preise» (ADR-370, the looser setting
 * deciding; the session's `readableModules`) sees neither row nor the footnote, on any car. Present mode (FR-I-23) renders none of this — it is its
 * own screen over the page.
 */
function PriceBox({ item, onChangePrice }: { item: StockItemRead; onChangePrice?: () => void }) {
  const { t } = useTranslation()
  const { effectivePrice } = item
  const shown = useMarginFiguresShown(item)
  const row = { display: 'flex', justifyContent: 'space-between', gap: 'var(--mantine-spacing-sm)', width: '100%', fontSize: typography.secondary.size } as const
  const figure = { fontWeight: 600, fontVariantNumeric: 'tabular-nums', color: slate[9] } as const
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
        {shown && (
          <>
            <div
              data-testid="car-hero-cost-basis"
              style={{ ...row, marginTop: 'var(--mantine-spacing-xs)', paddingTop: 'var(--mantine-spacing-xs)', borderTop: `1px solid ${slate[2]}` }}
            >
              <span style={{ color: typography.meta.color }}>{t('stockDetail.hero.price.costBasis')}</span>
              <span style={item.costBasis != null ? figure : { ...figure, color: typography.meta.color }}>
                {item.costBasis != null ? formatCurrencyChf(item.costBasis) : t('stockDetail.hero.price.open')}
              </span>
            </div>
            <div data-testid="car-hero-margin" style={row}>
              <span style={{ color: typography.meta.color }}>{t('stockDetail.hero.price.margin')}</span>
              <span
                style={{
                  ...figure,
                  color: item.margin == null ? typography.meta.color : isLoss(item) ? semantic.destructive.text : semantic.success.text,
                }}
              >
                {/* The amount alone, as the board's hero draws it; the percent is the price card's. */}
                {item.margin != null ? formatCurrencyChf(item.margin) : t('stockDetail.hero.price.open')}
              </span>
            </div>
            <span style={{ fontSize: typography.meta.size, color: slate[4] }}>{t('stockDetail.hero.price.internal')}</span>
          </>
        )}
      </Stack>
    </Paper>
  )
}

/**
 * The customer's price (present mode's since KAN-927, the page's «Kundenansicht» since KAN-1265 PR 14b): the
 * Effektivpreis, else the list price; the list price struck through beside a lower one, with what is saved;
 * «Preis auf Anfrage» without either. Nothing internal, no «Preis ändern».
 */
function CustomerPriceBox({ item }: { item: StockItemRead }) {
  const { t } = useTranslation()
  const price = item.effectivePrice ?? item.listPrice
  const discounted = item.listPrice != null && item.effectivePrice != null && Number(item.effectivePrice) < Number(item.listPrice)
  return (
    <Paper data-testid="car-hero-price" withBorder radius="md" p="md" style={{ backgroundColor: slate25 }}>
      <Stack gap="xs" align="flex-start">
        <span style={MICRO_LABEL}>{t('stockDetail.overview.vehicleData.price')}</span>
        <span
          data-testid="present-price"
          // Each amount stays whole; the struck list price goes to the next line when the box is narrow.
          style={{
            display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', columnGap: 10,
            fontSize: typography.pageTitle.size, fontWeight: typography.pageTitle.weight, letterSpacing: typography.pageTitle.letterSpacing, color: slate[9],
          }}
        >
          <span style={{ whiteSpace: 'nowrap' }}>{price != null ? formatCurrencyChf(Number(price)) : t('stockDetail.present.priceOnRequest')}</span>
          {discounted && (
            <span style={{ fontSize: typography.bodyStrong.size, fontWeight: 400, color: slate[4], textDecoration: 'line-through', whiteSpace: 'nowrap' }}>
              {formatCurrencyChf(Number(item.listPrice))}
            </span>
          )}
        </span>
        {price != null && <span style={{ fontSize: typography.meta.size, color: typography.meta.color }}>{t('stockDetail.hero.price.inclVat')}</span>}
        {discounted && (
          <span data-testid="present-discount" style={{ fontSize: typography.secondary.size, color: slate[6] }}>
            {t('stockDetail.present.discount', { amount: formatCurrencyChf(Number(item.listPrice) - Number(item.effectivePrice)) })}
          </span>
        )}
      </Stack>
    </Paper>
  )
}
