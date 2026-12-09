import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Group, Loader, NumberInput, Stack, Text, Title } from '@mantine/core'
import { CircleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { ChfInput, OverviewCard, RowMenu, StickyActionFooter, useOverlay, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import { OfferGenerateReviewModal } from '../components/OfferGenerateReviewModal'
import {
  DealContactContainer,
  DealPricingContainer,
  DealTradeInContainer,
  DealVehicleContainer,
  RequirementBadge,
  useDealContact,
} from '../components/deal-workspace/DealWorkspaceContainers'
import { DealOwnerSelect } from '../components/deal-workspace/DealOwnerSelect'
import { buildDealRowActions, useCancelOffer, useCreateContractRowMenu, useTakeOverDeal } from '../components/dealRowMenu'
import { useCanWrite } from '../../../auth/useCanWrite'
import { LockedWhile } from '../components/deal-workspace/LockedWhile'
import { numberFieldError, useDebouncedNumberField } from '../../../hooks/useDebouncedNumberField'
import { useDealSaveQueue } from '../../../shared/useSaveQueue'
import { ContactDetailContent } from '../../contact'
import { StockDetailContent } from '../../stock'
import type { SalesOfferRead } from '../../../api/types'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { VehicleChangedBanner } from '../components/deal-workspace/InventoryChangedBanner'

/**
 * `/sales/offers/:id` while status=draft — the container-based generation
 * workspace (FR-S-05, WP-8 PR-2). Fixed container order
 * Kunde -> Fahrzeug -> Preisaufbau -> Eintauschfahrzeug -> Leasing
 * (confirmed live); any order EXCEPT pricing, which needs a vehicle first.
 * Once the offer leaves draft, OfferDetailContent's own shell takes over
 * (App.tsx routes both to the same URL — this page renders only while
 * editable).
 */
export function OfferWorkspacePage() {
  const { id } = useParams<{ id: string }>()
  if (!id) return null
  return <OfferWorkspaceContent offerId={id} />
}

export function OfferWorkspaceContent({ offerId: id }: { offerId: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  useSetBreadcrumb([{ label: t('shell.nav.sales'), href: '/sales' }, t('offerWorkspace.title')])

  const offerQuery = useQuery({
    queryKey: ['sales-offer', id],
    queryFn: () => api.get<SalesOfferRead>(`/sales/offers/${id}`),
    enabled: Boolean(id),
  })

  // KAN-944 (ADR-061) — the draft's overflow is its row menu: «Übernehmen»,
  // «Vertrag erstellen» (disabled on a draft, with its reason) and «Offerte
  // stornieren», the same definitions as the Sales list's offer row. A
  // cancelled draft leaves the workspace for the offer's page.
  const takeOver = useTakeOverDeal()
  const canCreateContract = useCanWrite('sales_contracts')
  const canWriteOffers = useCanWrite('sales_offers')
  const contractFromOffer = useCreateContractRowMenu()
  const offerCancel = useCancelOffer({ onCancelled: () => navigate(`/sales/offers/${id}`) })

  const overlay = useOverlay()
  const contactId = offerQuery.data?.contactId ?? null
  const selectedContact = useDealContact(contactId).data ?? null
  // § ADR-059 — opening the selected contact's own record from inside
  // the offer-generation process is an overlay, never a navigation (the
  // half-built offer must survive it intact).
  const openContactOverlay = () => {
    if (!contactId) return
    overlay.push({ key: `contact-overlay-${contactId}`, content: <ContactDetailContent contactId={contactId} embedded /> })
  }
  // Same ADR-059 posture — KAN-64: the pricing section needs a way out to
  // the stock record when it turns out there is no price to build from.
  const stockItemId = offerQuery.data?.stockItemId ?? null
  const openStockItemOverlay = () => {
    if (!stockItemId) return
    overlay.push({ key: `stock-overlay-${stockItemId}`, content: <StockDetailContent stockItemId={stockItemId} embedded /> })
  }

  const [generateOpen, setGenerateOpen] = useState(false)
  const [missingShown, setMissingShown] = useState(false)
  // KAN-327 — a price typed inside useDebouncedNumberField's 500 ms window is
  // not yet a save (the field does not flush on blur), so `saves.pending`
  // alone would let Continue open Generate on the offer without it — and
  // the reviewed document must be what was entered (ADR-063). The contract
  // page waits for the same state (pricingUnsaved, KAN-288).
  const [pricingUnsaved, setPricingUnsaved] = useState(false)

  // KAN-314 — every container autosaves on its own, and since KAN-311 the
  // server takes the offer's row lock and checks If-Match on each save, so
  // two saves sent with one version cannot both land. The queue sends them
  // one after the other, each with the version the previous one returned.
  // It reads the offer from the query cache when a save is sent — never a
  // render's copy — so the configurator overlay, which calls `patchOffer`
  // from a closure, sends the current version too.
  const [saveError, setSaveError] = useState<string | null>(null)
  const saves = useDealSaveQueue<SalesOfferRead>(
    () => queryClient.getQueryData<SalesOfferRead>(['sales-offer', id]),
    (updated) => {
      setSaveError(null)
      queryClient.setQueryData(['sales-offer', id], updated)
    }
  )

  // A refused save is said in the user's language, keyed off the 409's
  // shape (never the backend's English message), and the offer is reloaded
  // so the screen shows what it now is.
  const saveRefusalMessage = (err: unknown): string => {
    if (err instanceof ApiError && err.status === 409 && (err.details ?? {}).currentVersion != null) {
      return t('offerWorkspace.errors.saveRefused.staleVersion')
    }
    // KAN-408: a contract was made from this offer, which is read-only now —
    // the contract is the record to edit.
    if (err instanceof ApiError && err.status === 409 && err.details?.reason === 'offer_has_contract') {
      return t('apiRefusal.reasons.offer_has_contract', { contractNumber: err.details.contractNumber })
    }
    // KAN-656: the buyer chosen was merged into another; the contact
    // container offers the survivor.
    if (err instanceof ApiError && err.status === 409 && err.details?.reason === 'contact_merged') {
      return t('offerWorkspace.contact.mergedRefused')
    }
    return t('offerWorkspace.errors.saveRefused.generic')
  }

  const patchOffer = async (patch: Record<string, unknown>) => {
    try {
      await saves.save((current) =>
        api.patch<SalesOfferRead>(`/sales/offers/${id}`, patch, { 'If-Match': String(current.version) })
      )
    } catch (err) {
      setSaveError(saveRefusalMessage(err))
      void offerQuery.refetch()
      throw err
    }
  }
  // The leasing fields commit from an effect; the refusal is already on
  // screen (above). The field takes the save, refusal included, and handles
  // both (KAN-442).
  const commitLeasing = (patch: Record<string, unknown>) => patchOffer(patch)

  // KAN-8 — same fix as PriceBuildUp.tsx's own fields, same root cause:
  // a NumberInput bound straight to a per-keystroke autosave PATCH races
  // itself and drops digits. Called unconditionally (rules of hooks),
  // safe during the loading state below since `offerQuery.data` is
  // simply undefined until it resolves — see the hook's own docstring.
  const [leasingDownPayment, setLeasingDownPayment, leasingDownPaymentUnsaved, leasingDownPaymentInvalid, onLeasingDownPaymentBlur] = useDebouncedNumberField(
    offerQuery.data?.leasingDownPayment != null ? Number(offerQuery.data.leasingDownPayment) : null,
    offerQuery.data?.id,
    // A decimal string, never a JSON number (KAN-827).
    (value) => commitLeasing({ leasingDownPayment: value == null ? null : String(value) }),
    undefined,
    offerQuery.data?.version,
    true // KAN-493: never negative (the API's ge=0, KAN-482)
  )
  const [leasingTermMonths, setLeasingTermMonths, leasingTermMonthsUnsaved, leasingTermMonthsInvalid, onLeasingTermMonthsBlur] = useDebouncedNumberField(
    offerQuery.data?.leasingTermMonths ?? null,
    offerQuery.data?.id,
    (value) => commitLeasing({ leasingTermMonths: value }),
    undefined,
    offerQuery.data?.version,
    true // KAN-493: never negative (the API's ge=0, KAN-482)
  )
  const [leasingKmPerYear, setLeasingKmPerYear, leasingKmPerYearUnsaved, leasingKmPerYearInvalid, onLeasingKmPerYearBlur] = useDebouncedNumberField(
    offerQuery.data?.leasingKmPerYear ?? null,
    offerQuery.data?.id,
    (value) => commitLeasing({ leasingKmPerYear: value }),
    undefined,
    offerQuery.data?.version,
    true // KAN-493: never negative (the API's ge=0, KAN-482)
  )
  // KAN-344 — a leasing value inside its debounce is not yet a save either,
  // so Continue waits for it as it does for a price (KAN-327).
  const leasingUnsaved = leasingDownPaymentUnsaved || leasingTermMonthsUnsaved || leasingKmPerYearUnsaved

  if (offerQuery.isLoading) return <Loader />
  if (offerQuery.isError || !offerQuery.data) {
    return (
      <Alert color="red" title={t('offerDetail.errors.failedToLoad')}>
        {apiRefusalText(t, offerQuery.error, 'offerDetail.errors.somethingWentWrong')}
      </Alert>
    )
  }

  const offer = offerQuery.data
  // KAN-426 — an offer with a live contract is read-only (KAN-408): the
  // contract is the record to edit (ADR-083). Said before the first keystroke,
  // in the words a refused save uses, with the way to the contract.
  const liveContractText =
    offer.liveContractNumber != null
      ? t('apiRefusal.reasons.offer_has_contract', { contractNumber: offer.liveContractNumber })
      : null
  const readOnly = liveContractText != null
  const containerProps = {
    ownerType: 'offer' as const,
    deal: offer,
    patch: patchOffer,
    save: saves.save,
  }
  // KAN-64 — must match services/offer.py::confirm_offer's own gate
  // (status != "complete") exactly, or the button stays enabled for a
  // container the backend will still reject at the final confirm step.
  // Pricing's third status, "in_progress" (a vehicle is selected but no
  // usable price exists yet), used to slip through here because this
  // only checked for "not_started".
  const missing = (offer.containers ?? []).filter((c) => c.requirement === 'required' && c.status !== 'complete')
  // KAN-368 (ADR-061): Continue says why it is disabled when the footer's
  // missing-sections label does not — a do-not-contact contact, or an edit
  // not saved yet (a price or leasing value in its debounce, a queued save).
  const continueDisabledReason = readOnly
    ? liveContractText
    : selectedContact?.lifecycleStatus === 'do_not_contact'
      ? t('offerWorkspace.continueDisabled.doNotContact')
      : pricingUnsaved || leasingUnsaved || saves.pending > 0
        ? t('offerWorkspace.continueDisabled.saving')
        : null

  return (
    <Stack gap="lg">
      <Group justify="space-between">
        <Title order={2}>{t('offerWorkspace.title')}</Title>
        <Group gap="sm" wrap="nowrap">
          <Text c="dimmed">{offer.offerNumber} · {t(`salesEnums.dealStatus.${offer.status}`)}</Text>
          <RowMenu
            ariaLabel={t('common.moreActions')}
            groups={(({ navigate: _open, ...rest }) => rest)(
              buildDealRowActions(t, { entityType: 'offer', ...offer, offerId: id, contractId: null }, {
                currentUserId: takeOver.currentUserId,
                onOpen: () => {},
                onTakeOver: () => void takeOver.takeOver('offer', id, offer),
                canCreateContract,
                creatingContract: contractFromOffer.pendingOfferId === id,
                onCreateContract: (offerId) => void contractFromOffer.create(offerId),
                canWriteOffers,
                // An unsaved figure or a queued save would move the version under the cancel: it waits for them.
                cancellingOffer: offerCancel.pendingOfferId === id || saves.pending > 0 || pricingUnsaved || leasingUnsaved,
                onCancelOffer: () => offerCancel.askCancel(id, offer.offerNumber, offer),
              })
            )}
          />
        </Group>
      </Group>
      {offerCancel.dialog}
      {takeOver.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={takeOver.clearError}>
          {takeOver.error}
        </Alert>
      )}

      {liveContractText && (
        <Alert color="gray" data-testid="offer-workspace-live-contract">
          <Group justify="space-between" wrap="nowrap">
            <Text size="sm">{liveContractText}</Text>
            {offer.liveContractId && (
              <Button size="xs" variant="light" onClick={() => navigate(`/sales/contracts/${offer.liveContractId}`)}>
                {t('offerWorkspace.liveContract.openContract')}
              </Button>
            )}
          </Group>
        </Alert>
      )}

      {/* KAN-553 (ADR-115): the stock car changed after this offer was priced. */}
      <VehicleChangedBanner
        vehicleChangedAt={offer.vehicleChangedAt}
        vehicleChangedFields={offer.vehicleChangedFields}
        busy={pricingUnsaved || saves.pending > 0}
        {...(readOnly
          ? {}
          : {
              onRefresh: () => saves.save((current) => api.post<SalesOfferRead>(`/sales/offers/${id}/vehicle-refresh`, undefined, { 'If-Match': String(current.version) })),
              onDismiss: () => saves.save((current) => api.post<SalesOfferRead>(`/sales/offers/${id}/vehicle-refresh/dismiss`, undefined, { 'If-Match': String(current.version) })),
            })}
      />

      {saveError && (
        <Alert
          color="red"
          role="alert"
          withCloseButton
          closeButtonLabel={t('offerWorkspace.errors.saveRefused.dismiss')}
          onClose={() => setSaveError(null)}
        >
          {saveError}
        </Alert>
      )}

      {/* KAN-426: disabled fieldsets (`LockedWhile`) make every input and
          button of the containers below read-only while a live contract exists; the
          number inputs are also disabled by their own prop and show no
          steppers (those act on pointer-down, which a fieldset does not stop).
          KAN-501: the contact, vehicle and pricing containers sit outside it and
          take `readOnly` themselves, so what only shows — the contact overlay,
          the stock number (KAN-570), «Lagerbestand öffnen» — still opens. */}
      <Stack gap="lg">
        <LockedWhile readOnly={readOnly}>
          {/* KAN-405: the responsible seller, through the same save queue. */}
          <DealOwnerSelect deal={offer} disabled={readOnly} onChange={(ownerUserId) => patchOffer({ ownerUserId })} />
        </LockedWhile>

        <DealContactContainer ownerType="offer" deal={offer} patch={patchOffer} onOpenContact={openContactOverlay} readOnly={readOnly} />
        <DealVehicleContainer {...containerProps} onOpenStockItem={openStockItemOverlay} readOnly={readOnly} />
        <DealPricingContainer {...containerProps} onOpenStockItem={openStockItemOverlay} onUnsavedChange={setPricingUnsaved} readOnly={readOnly} />
        <LockedWhile readOnly={readOnly}>
          <Stack gap="lg">
            <DealTradeInContainer {...containerProps} />

            {/* Leasing — S-D03: a refused calculator, free-text only. No hint
                line: the decision behind it is not the seller's text (KAN-948). */}
            <OverviewCard title={t('offerContainers.leasing')} badge={<RequirementBadge requirement="optional" />}>
              <Stack gap="xs">
                <Group grow>
                  <ChfInput
                    label={t('offerWorkspace.leasing.downPayment')}
                    disabled={readOnly}
                    hideControls={readOnly}
                    value={leasingDownPayment}
                    error={numberFieldError(t, leasingDownPaymentInvalid)}
                    onChange={setLeasingDownPayment}
                    onBlur={onLeasingDownPaymentBlur}
                  />
                  <NumberInput
                    label={t('offerWorkspace.leasing.termMonths')}
                    disabled={readOnly}
                    hideControls={readOnly}
                    value={leasingTermMonths}
                    error={numberFieldError(t, leasingTermMonthsInvalid)}
                    onChange={setLeasingTermMonths}
                    onBlur={onLeasingTermMonthsBlur}
                  />
                  <NumberInput
                    label={t('offerWorkspace.leasing.kmPerYear')}
                    disabled={readOnly}
                    hideControls={readOnly}
                    value={leasingKmPerYear}
                    error={numberFieldError(t, leasingKmPerYearInvalid)}
                    onChange={setLeasingKmPerYear}
                    onBlur={onLeasingKmPerYearBlur}
                  />
                </Group>
              </Stack>
            </OverviewCard>
          </Stack>
        </LockedWhile>
      </Stack>

      <StickyActionFooter
        primaryDisabledReason={continueDisabledReason}
        missingLabel={
          missing.length > 0 ? (
            // KAN-948: a click with something missing says so here, as an alert (§ Forms: «Let
            // the user submit and show them what is wrong»).
            <Text
              component="span"
              role={missingShown ? 'alert' : undefined}
              c={missingShown ? 'red' : undefined}
              fw={missingShown ? 600 : undefined}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
            >
              {missingShown && <CircleAlert size={16} aria-hidden />}
              {`${t('offerWorkspace.missing')}: ${missing.map((m) => t(`offerContainers.${m.id === 'trade_in' ? 'tradeIn' : m.id}`)).join(', ')}`}
            </Text>
          ) : null
        }
        primaryAction={
          // § Forms: disabled only while a request is in flight (a save still pending), or where
          // the deal refuses it (a live contract, a do-not-contact contact) — never because a
          // section is incomplete (KAN-948).
          <Button
            disabled={
              readOnly ||
              selectedContact?.lifecycleStatus === 'do_not_contact' ||
              pricingUnsaved ||
              leasingUnsaved ||
              saves.pending > 0
            }
            onClick={() => (missing.length > 0 ? setMissingShown(true) : setGenerateOpen(true))}
          >
            {t('offerWorkspace.continue')}
          </Button>
        }
      />

      <OfferGenerateReviewModal
        opened={generateOpen}
        onClose={() => setGenerateOpen(false)}
        offer={offer}
        onFinalized={(finalized) => {
          queryClient.setQueryData(['sales-offer', id], finalized)
          setGenerateOpen(false)
          navigate(`/sales/offers/${id}`)
        }}
      />

    </Stack>
  )
}
