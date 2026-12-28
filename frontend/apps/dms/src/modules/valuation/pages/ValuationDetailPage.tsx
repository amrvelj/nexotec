import { useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Group, Stack, Text } from '@mantine/core'
import { CarFront } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { DetailHeader, OverviewCard, SpecGrid, ValuationStatusBadge, OverlayContent, useOverlay, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { buildValuationRowMenu } from '../components/valuationRowMenu'
import { ValuationRevertUseDialog } from '../components/ValuationRevertUseDialog'
import { ValuationAttachContactDialog } from '../components/ValuationAttachContactDialog'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useAuth } from '../../../auth/AuthContext'
import { useCreateOfferFromValuation } from '../hooks/useCreateOfferFromValuation'
import { CreateOfferFromValuationAlert } from '../components/CreateOfferFromValuationAlert'
import { ValuationSourceMarker } from '../components/ValuationSourceMarker'
import { ProviderQuoteCard } from '../components/ProviderQuoteCard'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatCurrencyChf, formatDate, formatDateOnly, formatNumber } from '../../../shared/format'
import { translatedValuationStatusLabel } from '../valuationOptions'
import { valueAfterDeductions } from '../valueAfterDeductions'
import { ContactDetailContent } from '../../contact'
import { HostConfigurationCard } from '../../vehicle'
import type { ValuationRead } from '../../../api/types'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { formatPlate } from '../../../shared/plate'
import { PageLoading } from '../../../shared/PageLoading'

/** A figure, or «—» when it is withheld from the reader (KAN-872 PR-3: «ohne Preise»). */
function chfOrDash(value: string | null | undefined): string {
  return value != null ? formatCurrencyChf(Number(value)) : '—'
}

export function ValuationDetailPage() {
  const { id } = useParams<{ id: string }>()
  if (!id) return null
  return <ValuationDetailContent valuationId={id} />
}

export interface ValuationDetailContentProps {
  valuationId: string
  /** § ADR-059 — true when rendered as an Overlay rather than the real
   * `/valuations/:id` route. */
  embedded?: boolean
}

/**
 * The standalone application's own detail screen (WP-8 PR-9) — verbatim
 * expired-banner copy from the confirmed reference prototype, the card
 * Rohwert -> Abzüge -> Wert nach Abzügen -> Eintauschangebot (KAN-948), and the on-read
 * validity help text ("wird beim Lesen berechnet, nicht über Nacht
 * nachgeführt"). No "Bearbeiten" anywhere — see valuationRowMenu.tsx's
 * own docstring on why a Valuation has none.
 */
export function ValuationDetailContent({ valuationId: id, embedded = false }: ValuationDetailContentProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const overlay = useOverlay()
  // KAN-266 — a stamp retried after a lost response replays its success
  // instead of a version conflict; another valuation shown by the same
  // mounted screen (/valuations/:id changing under it) gets a new key.
  const markUsedKey = useIdempotencyKey()
  const [markUsedError, setMarkUsedError] = useState<string | null>(null)
  // KAN-253 — «Verwendung aufheben», the dealer manager's correction.
  const canRevertUse = useCanWrite('valuation_use_reversal')
  const [revertUseOpen, setRevertUseOpen] = useState(false)
  // «Neu bewerten», «Als verwendet markieren» (KAN-1649) and «Kontakt zuordnen», for a walk-in's
  // valuation (KAN-928).
  const canWriteValuations = useCanWrite('valuations')
  const [attachContactOpen, setAttachContactOpen] = useState(false)
  // KAN-569 — «Offerte aus dieser Bewertung erstellen»: hidden without the
  // right to write offers (KAN-430), disabled with its reason without the
  // Betrieb's `sales` module (KAN-377).
  const canWriteOffers = useCanWrite('sales_offers')
  const salesEntitled = useAuth().entitlements.includes('sales')
  const createOffer = useCreateOfferFromValuation()

  const valuationQuery = useQuery({
    queryKey: ['valuation', id],
    queryFn: () => api.get<ValuationRead>(`/valuations/${id}`),
    enabled: Boolean(id),
  })

  useSetBreadcrumb(embedded ? null : [{ label: t('shell.nav.valuations'), href: '/valuations' }, valuationQuery.data?.valuationNumber ?? t('valuationDetail.breadcrumbFallback')])

  // KAN-273 (ADR-035): a refused stamp says so; the retry carries its key.
  const markUsed = async () => {
    const valuation = valuationQuery.data
    if (!valuation) return
    setMarkUsedError(null)
    try {
      const path = `/valuations/${id}/mark-used`
      const updated = await api.post<ValuationRead>(path, undefined, {
        'If-Match': String(valuation.version),
        ...markUsedKey.headers([path]),
      })
      markUsedKey.renew()
      queryClient.setQueryData(['valuation', id], updated)
    } catch (err) {
      setMarkUsedError(apiRefusalText(t, err, 'valuationDetail.errors.markUsedFailed'))
    }
  }

  // § ADR-059 — the contact behind this valuation opens as an overlay,
  // never a navigation away from the valuation itself. The vehicle side
  // is a plain navigation instead: VehicleDetailPage has no embeddable
  // *Content component yet (unlike Contact/Offer/Contract) — a WP-5-
  // side gap this PR doesn't fix, flagged rather than worked around.
  const openContactOverlay = (contactId: string) => {
    overlay.push({ key: `contact-overlay-${contactId}`, content: <OverlayContent><ContactDetailContent contactId={contactId} embedded /></OverlayContent> })
  }

  if (valuationQuery.isLoading) return <PageLoading shape="record" />
  if (valuationQuery.isError || !valuationQuery.data) {
    return (
      <Alert color="red" title={t('valuationDetail.errors.failedToLoad')}>
        {apiRefusalText(t, valuationQuery.error, 'valuationDetail.errors.somethingWentWrong')}
      </Alert>
    )
  }

  const valuation = valuationQuery.data
  const vehicleTitle = [valuation.vehicleMake, valuation.vehicleModel, valuation.vehicleTrim].filter(Boolean).join(' ') || valuation.vehicleVin || t('valuationDetail.untitled')

  const menu = buildValuationRowMenu(t, valuation, {
    onRevalue: canWriteValuations ? () => navigate(`/valuations/new?supersedes=${id}`) : undefined,
    onMarkUsed: canWriteValuations ? () => void markUsed() : undefined,
    onRevertUse: canRevertUse ? () => setRevertUseOpen(true) : undefined,
    onOpenContact: valuation.contactId ? () => openContactOverlay(valuation.contactId!) : undefined,
    onAttachContact: canWriteValuations ? () => setAttachContactOpen(true) : undefined,
    onOpenVehicle: valuation.vehicleId ? () => navigate(`/vehicles/${valuation.vehicleId}`) : undefined,
    createOffer: canWriteOffers
      ? { onClick: () => void createOffer.run(valuation), salesEntitled }
      : undefined,
  })

  const deductions = valuation.deductions ?? []
  // KAN-872 PR-3: a role reading Bewertungen, Bestand and Verkauf «ohne Preise» gets every figure as null.
  const afterDeductions = valueAfterDeductions(valuation.providerValue, deductions)

  return (
    <Stack gap="lg">
      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<CarFront size={24} />}
        title={vehicleTitle}
        businessKey={valuation.valuationNumber}
        badges={
          <>
            <ValuationStatusBadge status={valuation.status} label={translatedValuationStatusLabel(t, valuation.status)} />
            <ValuationSourceMarker source={valuation.source} />
          </>
        }
        primaryAction={menu.primary}
        alternativeAction={menu.alternative}
        overflowActions={menu.overflow}
      />

      {createOffer.error && <CreateOfferFromValuationAlert error={createOffer.error} onDismiss={createOffer.dismiss} />}

      <ValuationRevertUseDialog
        opened={revertUseOpen}
        onClose={() => setRevertUseOpen(false)}
        valuation={valuation}
        onSaved={(updated) => {
          queryClient.setQueryData(['valuation', id], updated)
          void queryClient.invalidateQueries({ queryKey: ['valuations'] })
        }}
      />

      <ValuationAttachContactDialog
        opened={attachContactOpen}
        onClose={() => setAttachContactOpen(false)}
        valuation={valuation}
        onSaved={(updated) => {
          queryClient.setQueryData(['valuation', id], updated)
          void queryClient.invalidateQueries({ queryKey: ['valuations'] })
        }}
      />

      {markUsedError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setMarkUsedError(null)}>
          {markUsedError}
        </Alert>
      )}

      {valuation.status === 'expired' && (
        // Confirmed live, verbatim.
        <Alert color="red" title={t('valuationDetail.expiredBanner.title')}>
          {t('valuationDetail.expiredBanner.body')}
        </Alert>
      )}

      <OverviewCard title={t('valuationDetail.valueCard.title')}>
        <Stack gap={4} data-testid="valuation-value-lines">
          <Group justify="space-between">
            <Text size="sm" c="dimmed">{t('valuationDetail.valueCard.providerValue')}</Text>
            <Text size="sm">{afterDeductions !== null ? formatCurrencyChf(Number(valuation.providerValue)) : '—'}</Text>
          </Group>
          {valuation.source === 'manual' && valuation.providerQuote && (
            // KAN-552: an advisor's own figure keeps the provider's beside it.
            <Group justify="space-between">
              <Text size="xs" c="dimmed">{t('valuationQuote.exchange')}</Text>
              <Text size="xs" c="dimmed">{chfOrDash(valuation.providerQuote.exchangePrice)}</Text>
            </Group>
          )}
          {deductions.map((d, i) => (
            <Group key={i} justify="space-between">
              <Text size="sm" c="dimmed">{d.label}</Text>
              <Text size="sm" c="red">− {chfOrDash(d.amount)}</Text>
            </Group>
          ))}
          {deductions.length === 0 && (
            // KAN-948: says why the two amounts are equal, and that nothing was forgotten.
            <Group justify="space-between">
              <Text size="sm" c="dimmed">{t('valuationDetail.valueCard.deductions')}</Text>
              <Text size="sm">{t('valuationDetail.valueCard.noDeductions')}</Text>
            </Group>
          )}
          <Group justify="space-between">
            <Text size="sm" fw={600}>{t('valuationDetail.valueCard.afterDeductions')}</Text>
            <Text size="sm" fw={600}>{afterDeductions !== null ? formatCurrencyChf(afterDeductions) : '—'}</Text>
          </Group>
          <Group justify="space-between" mt="xs" pt="xs" style={{ borderTop: '1px solid var(--mantine-color-gray-3)' }}>
            <Text fw={700}>{t('valuationDetail.valueCard.finalOffer')}</Text>
            <Text fw={700}>{chfOrDash(valuation.finalOffer)}</Text>
          </Group>
          {/* The hint names the value after deductions: without that figure it is left out. */}
          {afterDeductions !== null && <Text size="xs" c="dimmed">{t('valuationDetail.valueCard.finalOfferHint')}</Text>}
        </Stack>
      </OverviewCard>

      {valuation.providerQuote && (
        <OverviewCard title={t('valuationQuote.title')}>
          <ProviderQuoteCard quote={valuation.providerQuote} />
        </OverviewCard>
      )}

      <OverviewCard title={t('valuationDetail.vehicleCard.title')}>
        <SpecGrid
          columns={2}
          items={[
            { label: t('valuationDetail.vehicleCard.vin'), value: valuation.vehicleVin ?? '—' },
            { label: t('valuationDetail.vehicleCard.plate'), value: valuation.vehiclePlate ? formatPlate(valuation.vehiclePlate) : '—' },
            { label: t('valuationDetail.vehicleCard.mileage'), value: valuation.mileage != null ? `${formatNumber(valuation.mileage)} km` : '—' },
            { label: t('valuationDetail.vehicleCard.firstRegistration'), value: valuation.vehicleFirstRegistration ? formatDateOnly(valuation.vehicleFirstRegistration, locale) : '—' },
            { label: t('valuationDetail.vehicleCard.contact'), value: valuation.contactLabel ?? t('valuationsList.noContact') },
          ]}
        />
      </OverviewCard>

      {valuation.configurationId && (
        // C-F (KAN-10, FR-C-14) — the record-mode configuration this
        // valuation was captured in.
        <OverviewCard title={t('valuationDetail.configuration.title')}>
          <HostConfigurationCard configurationId={valuation.configurationId} />
        </OverviewCard>
      )}

      {valuation.note && (
        <OverviewCard title={t('valuationDetail.noteCard.title')}>
          <Text size="sm">{valuation.note}</Text>
        </OverviewCard>
      )}

      <Text size="xs" c="dimmed">
        {/* Confirmed live, on-read validity help copy — ADR-066/FR-V-17. */}
        {t('valuationDetail.validityHelp', { validUntil: formatDate(valuation.validUntil, locale) })}
      </Text>
    </Stack>
  )
}
