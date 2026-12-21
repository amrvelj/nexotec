// KAN-1265 (ADR-380 (6); Anto's ruling of 21.12.2026): the top of the one car
// page, always visible as the design board draws it — the hero (photo, name,
// badges, key facts) and the sale price box. The open points and the six tabs
// follow in later pull requests; the header above keeps its actions (ADR-061).
import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Anchor, Image } from '@mantine/core'
import { Car } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  Badge,
  StockConditionBadge,
  StockLifecycleBadge,
  StockReservationBadge,
  radius,
  shadow,
  slate,
  slate25,
  spacing,
  typography,
  white,
} from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { LIVE_QUERY } from '../../../../api/queryClient'
import { formatCurrencyChf, formatDate, formatDateOnly, formatKilometres, formatNumber } from '../../../../utils/format'
import { useReferenceLabelLookup } from '../../../vehicle'
import { translatedStockConditionLabel, translatedStockLifecycleLabel, translatedStockReservationLabel } from '../../stockOptions'
import { purchaseBooked } from '../stockRowMenu'
import { isTradeInCar } from './tradeIn'
import { useCarReadings } from './useCarReadings'
import type { MediaRead, PublishingRead, StockItemRead } from '../../../../api/types'

const FACT_LISTS = ['fuel_type', 'transmission'] as const
const NO_LISTS: readonly string[] = []

export interface CarHeroProps {
  item: StockItemRead
  locale: string
  /** «Preis ändern» — given only when the user's role may write the price
   * (`stock_items`); the link shows only once a price exists. */
  onChangePrice?: () => void
}

/**
 * Photo · name, S-number, badges, six key facts · sale price box.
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
  // The Publikation tab's own reads (one cache): the photos and AutoScout24's state.
  const mediaQuery = useQuery({
    queryKey: ['stock-item', item.id, 'media'],
    queryFn: () => api.get<MediaRead[]>(`/inventory/stock-items/${item.id}/media`),
  })
  const publishingQuery = useQuery({
    queryKey: ['stock-item', item.id, 'publishing', 'autoscout24'],
    queryFn: () => api.get<PublishingRead>(`/inventory/stock-items/${item.id}/publishing/autoscout24`),
    ...LIVE_QUERY,
  })
  const photos = Array.isArray(mediaQuery.data) ? [...mediaQuery.data].sort((a, b) => a.position - b.position) : []
  const publishing = publishingQuery.data
  const listedSince = publishing?.state === 'published' && publishing.lastPublishedAt ? formatDate(publishing.lastPublishedAt, locale) : null

  const isNew = item.condition === 'new'
  const leftStockDate = item.leftStockAt ? formatDate(item.leftStockAt, locale) : null
  const kind = isTradeInCar(item) ? 'tradeIn' : item.condition === 'new' ? 'new' : item.condition === 'used' ? 'used' : null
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
    { id: 'location', label: t('stockDetail.hero.facts.location'), value: item.locationLabel ?? '—' },
    {
      id: 'daysInStock',
      label: t('stockDetail.hero.facts.daysInStock'),
      value: item.daysInStock != null ? formatNumber(item.daysInStock) : '—',
    },
  ]

  return (
    <section
      data-testid="car-hero"
      aria-label={item.vehicleLabel}
      style={{
        display: 'grid',
        gridTemplateColumns: '220px minmax(0, 1fr) 240px',
        gap: spacing.lg,
        alignItems: 'start',
        padding: spacing.lg,
        backgroundColor: white,
        border: `1px solid ${slate[2]}`,
        borderRadius: radius.lg,
        boxShadow: shadow.sm,
      }}
    >
      <HeroPhoto url={photos[0]?.url ?? null} count={photos.length} alt={item.vehicleLabel} />

      <div style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: spacing.sm }}>
        <div>
          <h1
            style={{
              margin: 0,
              fontSize: typography.pageTitle.size,
              fontWeight: typography.pageTitle.weight,
              letterSpacing: typography.pageTitle.letterSpacing,
              color: slate[9],
            }}
          >
            {item.vehicleLabel}
          </h1>
          <div data-testid="car-hero-stock-number" style={{ fontSize: typography.mono.size, fontFamily: typography.mono.family, color: slate[5] }}>
            {item.stockNumber}
          </div>
        </div>

        {/* The board's three in its order — kind, purchase, listing — then today's badges, kept. */}
        <div data-testid="car-hero-badges" style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {kind ? (
            <Badge tone="slate">{t(`stockDetail.hero.kind.${kind}`)}</Badge>
          ) : (
            // Demo and Tageszulassung have no kind on the board: today's condition badge says it.
            <StockConditionBadge condition={item.condition} label={translatedStockConditionLabel(t, item.condition)} />
          )}
          {purchaseBooked(item) ? (
            <Badge tone="success" dot>
              {t('stockDetail.hero.state.bought')}
            </Badge>
          ) : (
            <Badge tone="purple" dot>
              {t('stockDetail.hero.state.notBought')}
            </Badge>
          )}
          {listedSince && (
            <Badge tone="success" dot>
              {t('stockDetail.hero.listedSince', { date: listedSince })}
            </Badge>
          )}
          {item.lifecycleStatus === 'storno_pending' && (
            <StockLifecycleBadge status={item.lifecycleStatus} label={translatedStockLifecycleLabel(t, item.lifecycleStatus)} />
          )}
          {/* KAN-1129 (ADR-361): the car's current Kontrollschild in the group's register, shown where the car is. */}
          {item.plate && (
            <span
              data-testid="stock-header-plate"
              aria-label={`${t('stockDetail.header.currentPlate')} ${item.plate}`}
              title={t('stockDetail.header.currentPlate')}
            >
              <Badge tone="slate">{item.plate}</Badge>
            </span>
          )}
          {/* KAN-262: a car that left stock says when, in place of its reservation. */}
          {leftStockDate ? (
            <Badge tone="slate" dot>
              {t('stockDetail.leftStock.badge', { date: leftStockDate })}
            </Badge>
          ) : (
            <StockReservationBadge state={item.reservationState} label={translatedStockReservationLabel(t, item.reservationState)} />
          )}
        </div>

        <dl
          data-testid="car-hero-facts"
          style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', rowGap: spacing.md, columnGap: spacing.lg, margin: 0 }}
        >
          {facts.map((fact) => (
            <div key={fact.id} data-testid={`car-hero-fact-${fact.id}`} style={{ minWidth: 0 }}>
              <dt
                style={{
                  fontSize: typography.microLabel.size,
                  fontWeight: typography.microLabel.weight,
                  letterSpacing: typography.microLabel.letterSpacing,
                  textTransform: 'uppercase',
                  color: typography.microLabel.color,
                }}
              >
                {fact.label}
              </dt>
              <dd style={{ margin: 0, fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: slate[9] }}>
                {fact.value}
              </dd>
            </div>
          ))}
        </dl>
      </div>

      <PriceBox effectivePrice={item.effectivePrice} onChangePrice={onChangePrice} />
    </section>
  )
}

function HeroPhoto({ url, count, alt }: { url: string | null; count: number; alt: string }) {
  const { t } = useTranslation()
  const pill = (children: ReactNode) => <div style={{ position: 'absolute', left: 8, bottom: 8 }}>{children}</div>
  return (
    <div
      data-testid="car-hero-photo"
      style={{
        position: 'relative',
        height: 150,
        borderRadius: radius.md,
        overflow: 'hidden',
        backgroundColor: slate[1],
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
      }}
    >
      {url ? (
        <>
          <Image src={url} alt={alt} h={150} w="100%" fit="cover" />
          {pill(<Badge tone="slate">{t('stockDetail.hero.photoCount', { count })}</Badge>)}
        </>
      ) : (
        <>
          <Car size={48} color={slate[4]} aria-hidden="true" />
          {pill(<Badge tone="warning">{t('stockDetail.hero.noPhotos')}</Badge>)}
        </>
      )}
    </div>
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
    <div
      data-testid="car-hero-price"
      style={{
        backgroundColor: slate25,
        border: `1px solid ${slate[2]}`,
        borderRadius: radius.md,
        padding: spacing.md,
        display: 'flex',
        flexDirection: 'column',
        gap: 2,
      }}
    >
      <span
        style={{
          fontSize: typography.microLabel.size,
          fontWeight: typography.microLabel.weight,
          letterSpacing: typography.microLabel.letterSpacing,
          textTransform: 'uppercase',
          color: typography.microLabel.color,
        }}
      >
        {t('stockDetail.hero.price.caption')}
      </span>
      <span data-testid="car-hero-price-amount" style={{ fontSize: 24, fontWeight: 700, color: slate[9] }}>
        {effectivePrice != null ? formatCurrencyChf(effectivePrice) : '—'}
      </span>
      <span style={{ fontSize: typography.meta.size, color: typography.meta.color }}>
        {t(effectivePrice != null ? 'stockDetail.hero.price.inclVat' : 'stockDetail.hero.price.none')}
      </span>
      {effectivePrice != null && onChangePrice && (
        <Anchor component="button" type="button" fz="sm" mt={4} style={{ alignSelf: 'flex-start' }} onClick={onChangePrice}>
          {t('stockDetail.hero.price.change')}
        </Anchor>
      )}
    </div>
  )
}
