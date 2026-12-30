import { Fragment, useCallback, useEffect, useState, type ReactElement } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Anchor, Button, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { PageTitle, ProcessParts, RowMenu, StickyActionFooter, OverlayContent, useOverlay, useSetBreadcrumb, type ProcessPart, type ProcessPartState, type ProcessWords } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import { OfferGenerateReviewModal } from '../components/OfferGenerateReviewModal'
import {
  DealContactContainer,
  DealPricingContainer,
  DealTradeInContainer,
  DealVehicleContainer,
  useDealContact,
} from '../components/deal-workspace/DealWorkspaceContainers'
import { DealOwnerSelect } from '../components/deal-workspace/DealOwnerSelect'
import { goToDealPart } from '../components/deal-workspace/goToDealPart'
import { buildDealRowActions, useCancelOffer, useCreateContractRowMenu, useTakeOverDeal } from '../components/dealRowMenu'
import { useCanWrite } from '../../../auth/useCanWrite'
import { LockedWhile } from '../components/deal-workspace/LockedWhile'
import { RecentDraftsCard } from '../components/deal-workspace/RecentDraftsCard'
import { isUntouchedOffer } from '../components/deal-workspace/isUntouchedOffer'
import { DealLeasingContainer } from '../components/deal-workspace/DealLeasingContainer'
import { useDealSaveQueue } from '../../../shared/useSaveQueue'
import { PageLoading } from '../../../shared/PageLoading'
import { ContactDetailContent } from '../../contact'
import { StockDetailContent } from '../../stock'
import type { SalesOfferRead } from '../../../api/types'
import { apiRefusalText, noAnswerText } from '../../../shared/apiRefusal'
import { formatCurrencyChf } from '../../../shared/format'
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
// The parts the tile row shows, in the cards' order (KAN-1260).
const OFFER_PARTS = ['contact', 'vehicle', 'pricing', 'trade_in'] as const
type OfferPartId = (typeof OFFER_PARTS)[number]

export function OfferWorkspacePage() {
  const { id } = useParams<{ id: string }>()
  if (!id) return null
  return <OfferWorkspaceContent offerId={id} />
}

export function OfferWorkspaceContent({ offerId: id }: { offerId: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const location = useLocation()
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
    overlay.push({ key: `contact-overlay-${contactId}`, content: <OverlayContent><ContactDetailContent contactId={contactId} embedded /></OverlayContent> })
  }
  // Same ADR-059 posture — KAN-64: the pricing section needs a way out to
  // the stock record when it turns out there is no price to build from.
  const stockItemId = offerQuery.data?.stockItemId ?? null
  const openStockItemOverlay = () => {
    if (!stockItemId) return
    overlay.push({ key: `stock-overlay-${stockItemId}`, content: <OverlayContent><StockDetailContent stockItemId={stockItemId} embedded /></OverlayContent> })
  }

  const [generateOpen, setGenerateOpen] = useState(false)
  // «Später weitermachen» pressed while an edit is still being saved: the page leaves once it is.
  const [leaving, setLeaving] = useState(false)
  // KAN-327 — a price typed inside useDebouncedNumberField's 500 ms window is
  // not yet a save (the field does not flush on blur), so `saves.pending`
  // alone would let Continue open Generate on the offer without it — and
  // the reviewed document must be what was entered (ADR-063). The contract
  // page waits for the same state (pricingUnsaved, KAN-288).
  const [pricingUnsaved, setPricingUnsaved] = useState(false)
  // KAN-344 — a leasing value inside its debounce is not yet a save either,
  // so Continue waits for it as it does for a price (KAN-327).
  const [leasingUnsaved, setLeasingUnsaved] = useState(false)
  // KAN-1208 — a figure a field holds and will not save (not yet a number, or negative) stays
  // "unsaved" until corrected or emptied: nothing waits for it, the user is taken to it.
  const [pricingHeld, setPricingHeld] = useState(false)
  const [leasingHeld, setLeasingHeld] = useState(false)
  // KAN-1331 — the trade-in form, open and changed: only its own «Speichern» saves it.
  const [tradeInUnsaved, setTradeInUnsaved] = useState(false)
  // «Später weitermachen» stayed for it: the form says so until it is saved or cancelled. The bar
  // names the parts still missing first, and unlike a held figure's no field of the form says why.
  const [tradeInAsked, setTradeInAsked] = useState(false)
  const onTradeInUnsavedChange = useCallback((unsaved: boolean) => {
    setTradeInUnsaved(unsaved)
    if (!unsaved) setTradeInAsked(false)
  }, [])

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

  // The part holding it, pricing before leasing as on the page — never another field's error. Last
  // the trade-in form, once no save is on its way (it may be the form's own), and never one a live
  // contract has locked: it can neither be saved nor cancelled.
  const tradeInHeld = tradeInUnsaved && saves.pending === 0 && offerQuery.data?.liveContractNumber == null
  const heldPart = pricingHeld ? 'pricing' : leasingHeld ? 'leasing' : tradeInHeld ? 'trade_in' : null

  // A refused save is said in the user's language, keyed off the 409's
  // shape (never the backend's English message), and the offer is reloaded
  // so the screen shows what it now is.
  const saveRefusalMessage = (err: unknown): string => {
    const noAnswer = noAnswerText(t, err)
    if (noAnswer) return noAnswer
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
    // KAN-1328: the field holds such a discount; this is a price that fell meanwhile.
    if (err instanceof ApiError && err.details?.reason === 'discount_exceeds_price') {
      return apiRefusalText(t, err, 'offerWorkspace.errors.saveRefused.generic')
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

  // «Später weitermachen» leaves once no edit is pending; a refused save keeps the page (its banner
  // says why), and so does a figure that will never be saved (the field says why, and is focused).
  const editPending = pricingUnsaved || leasingUnsaved || saves.pending > 0
  useEffect(() => {
    if (!leaving) return
    if (heldPart) {
      setLeaving(false)
      setTradeInAsked(heldPart === 'trade_in')
      focusHeldPart(heldPart)
      return
    }
    if (editPending) return
    if (saveError) {
      setLeaving(false)
      return
    }
    if (location.key !== 'default') navigate(-1)
    else navigate('/sales')
  }, [leaving, heldPart, editPending, saveError, location.key, navigate])

  if (offerQuery.isLoading) return <PageLoading shape="record" />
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
    // KAN-1818 (ADR-104): a role that may not write offers reads the values as text and is offered no
    // action — `readOnly` is the offer's state (a live contract), `canWrite` the role's right.
    canWrite: canWriteOffers,
  }
  // KAN-64 — must match services/offer.py::confirm_offer's own gate
  // (status != "complete") exactly, or the button stays enabled for a
  // container the backend will still reject at the final confirm step.
  // Pricing's third status, "in_progress" (a vehicle is selected but no
  // usable price exists yet), used to slip through here because this
  // only checked for "not_started".
  const missing = (offer.containers ?? []).filter((c) => c.requirement === 'required' && c.status !== 'complete')
  // ADR-378 (2), KAN-1208: «Offerte generieren» is pale until the offer can be generated, never
  // disabled; pressed early the bar says in words what stands in the way and takes the user there.
  // A refusal the user cannot finish here comes first (a live contract, a do-not-contact
  // buyer), then the parts still missing, then an edit not saved yet (a price or leasing value in
  // its debounce, a queued save: the reviewed document must be what was entered, KAN-327).
  const saving = editPending
  // The parts still missing: grey «Noch offen: …» while not ready, red «Es fehlt noch: …» once
  // «Offerte generieren» was pressed too early (the ticket's design, 21.12.2026).
  const partName = (id: string) => t(`offerContainers.${id === 'trade_in' ? 'tradeIn' : id}`)
  // ADR-380 (2), KAN-1260: where a part stands, from the server's own container state — done once
  // complete; else open when it holds «Offerte generieren» back, and «Freiwillig» when it may be
  // left out (the trade-in; Anto, 22.12.2026). A done tile says what was chosen.
  const partTile = (id: OfferPartId): ProcessPart => {
    const container = (offer.containers ?? []).find((c) => c.id === id)
    // A part the server did not report counts by what it is: only the trade-in may be left out.
    const required = (container?.requirement ?? (id === 'trade_in' ? 'optional' : 'required')) === 'required'
    const state: ProcessPartState = container?.status === 'complete' ? 'done' : required ? 'open' : 'optional'
    const chosen: Record<OfferPartId, string | null | undefined> = {
      contact: offer.contactLabel,
      vehicle: offer.vehicleLabel ?? offer.configurationLabel,
      pricing: offer.grossPrice != null ? formatCurrencyChf(Number(offer.grossPrice)) : null,
      trade_in: offer.tradeInLabel,
    }
    const detail = state === 'done' ? chosen[id] : state === 'optional' ? t('offerWorkspace.part.optional') : null
    return { id, label: partName(id), state, stateLabel: t(`offerWorkspace.part.${state}`), detail: detail ?? undefined, onSelect: () => goToPart(id) }
  }
  // Each open part is a link that takes the user to it (KAN-1260, criterion 2).
  const partLinks = (lead: string): ReactElement => (
    <span data-testid="offer-open-parts">
      {lead}:{' '}
      {missing.map((m, index) => (
        <Fragment key={m.id}>
          {index > 0 && ', '}
          <Anchor component="button" type="button" inherit underline="always" onClick={() => goToPart(m.id)}>
            {partName(m.id)}
          </Anchor>
        </Fragment>
      ))}
    </span>
  )
  const openWords = missing.length > 0 ? partLinks(t('offerWorkspace.stillOpen')) : null
  const missingWords = missing.length > 0 ? partLinks(t('offerWorkspace.missing')) : null
  const withLead = (lead: string, words: ReactElement | null): ReactElement | string =>
    words ? <span>{lead} {words}</span> : lead
  const notReady: { words: ProcessWords; pressedWords?: ProcessWords; part: string | null } | null =
    liveContractText != null
      ? { words: liveContractText, part: 'live-contract' }
      : selectedContact?.lifecycleStatus === 'do_not_contact'
        ? {
            // The parts still missing are said too: settling the buyer does not hide them.
            words: withLead(t('offerWorkspace.continueDisabled.doNotContact'), openWords),
            pressedWords: withLead(t('offerWorkspace.continueDisabled.doNotContact'), missingWords),
            part: 'contact',
          }
        : openWords && missingWords
          ? { words: openWords, pressedWords: missingWords, part: missing[0].id }
          : heldPart
            ? { words: t(heldPart === 'trade_in' ? 'offerWorkspace.tradeIn.unsaved' : 'offerWorkspace.continueDisabled.heldFigure'), part: heldPart }
            : saving
            ? { words: t('offerWorkspace.continueDisabled.saving'), part: null }
            : null
  // «goes there»: the part in the way scrolls into view and takes the focus.
  const goToPart = (part: string | null) => {
    if (!part) return
    if (part === heldPart) focusHeldPart(part)
    else focusPart(part)
  }
  // ADR-378 (1): the way out. The draft is saved as it is typed and suggested on the next new
  // offer (KAN-1695), so it is «Später weitermachen»: back where the user came from (the Sales list when
  // the workspace was opened directly). An edit still in its debounce or queued is saved first —
  // a field leaving drops the value it still waits on (KAN-288) — so the page leaves once nothing
  // is pending, and stays to show a refused save.
  const continueLater = () => {
    setSaveError(null)
    if (heldPart) {
      setTradeInAsked(heldPart === 'trade_in')
      focusHeldPart(heldPart)
      return
    }
    setLeaving(true)
  }

  return (
    // ADR-378: the page is a column filling the window, so the process bar sits at its bottom.
    <Stack gap="lg" style={{ minHeight: '100%' }}>
      <Group justify="space-between">
        <PageTitle>{t('offerWorkspace.title')}</PageTitle>
        <Group gap="sm" wrap="nowrap">
          <Text c="dimmed">{[offer.offerNumber, t(`salesEnums.dealStatus.${offer.status}`)].filter(Boolean).join(' · ')}</Text>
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
        <Alert color="gray" data-testid="offer-workspace-live-contract" data-offer-part="live-contract" tabIndex={-1}>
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
        ownerType="offer"
        vehicleRemovedAt={offer.vehicleRemovedFromStockAt}
        vehicleChangedAt={offer.vehicleChangedAt}
        vehicleChangedFields={offer.vehicleChangedFields}
        busy={pricingUnsaved || saves.pending > 0}
        canWrite={canWriteOffers}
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

      {/* KAN-1695: the drafts begun lately, while nothing is entered in this new offer. */}
      {canWriteOffers && <RecentDraftsCard offerId={id} untouched={isUntouchedOffer(offer) && !readOnly && !editPending && !tradeInUnsaved} />}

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
          <DealOwnerSelect deal={offer} disabled={readOnly} onChange={(ownerUserId) => patchOffer({ ownerUserId })} canWrite={canWriteOffers} />
        </LockedWhile>

        {/* ADR-380 (2), KAN-1260 (Anto, 22.12.2026): the parts at a glance, in the cards' order —
            each shows whether it is open or done and jumps to its card. Leasing is no part. */}
        <ProcessParts label={t('offerWorkspace.part.rowLabel')} parts={OFFER_PARTS.map(partTile)} />

        <div data-offer-part="contact" tabIndex={-1}>
          <DealContactContainer ownerType="offer" deal={offer} patch={patchOffer} onOpenContact={openContactOverlay} readOnly={readOnly} canWrite={canWriteOffers} />
        </div>
        <div data-offer-part="vehicle" tabIndex={-1}>
          <DealVehicleContainer {...containerProps} onOpenStockItem={openStockItemOverlay} readOnly={readOnly} />
        </div>
        <div data-offer-part="pricing" tabIndex={-1}>
          <DealPricingContainer {...containerProps} onOpenStockItem={openStockItemOverlay} onUnsavedChange={setPricingUnsaved} onHeldChange={setPricingHeld} readOnly={readOnly} />
        </div>
        <LockedWhile readOnly={readOnly}>
          <Stack gap="lg">
            <div data-offer-part="trade_in" tabIndex={-1}>
              <DealTradeInContainer {...containerProps} onUnsavedChange={onTradeInUnsavedChange} askToSave={tradeInAsked && tradeInHeld} />
            </div>

            {/* Leasing — S-D03 (KAN-943: the container the pending contract shares). */}
            <div data-offer-part="leasing" tabIndex={-1}>
              <DealLeasingContainer deal={offer} patch={patchOffer} onUnsavedChange={setLeasingUnsaved} onHeldChange={setLeasingHeld} readOnly={readOnly} canWrite={canWriteOffers} />
            </div>
          </Stack>
        </LockedWhile>
      </Stack>

      <StickyActionFooter
        exitAction={
          <Button variant="subtle" onClick={continueLater} loading={leaving}>
            {t('offerWorkspace.continueLater')}
          </Button>
        }
        // KAN-1818: «Offerte generieren» writes the offer; without the right it is not drawn.
        mainAction={
          canWriteOffers
            ? {
                label: t('offerWorkspace.continue'),
                notReady: notReady ? { words: notReady.words, pressedWords: notReady.pressedWords } : null,
                onClick: () => setGenerateOpen(true),
                onNotReady: () => goToPart(notReady?.part ?? null),
              }
            : undefined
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
        onCopied={(copy) => {
          queryClient.setQueryData(['sales-offer', copy.id], copy)
          setGenerateOpen(false)
          navigate(`/sales/offers/${copy.id}`)
        }}
      />

    </Stack>
  )
}

/** Scrolls `part` into view and focuses the first thing in it the user can act on. */
function focusPart(part: string): void {
  goToDealPart(document.querySelector<HTMLElement>(`[data-offer-part="${part}"]`))
}

/** Takes the user to the figure a field of `part` holds and will not save (its error says why), or
 * to the part itself when no field is at fault (the trade-in form, only not saved yet). */
function focusHeldPart(part: string): void {
  const input = document.querySelector<HTMLElement>(`[data-offer-part="${part}"] input[aria-invalid="true"]`)
  if (!input) {
    focusPart(part)
    return
  }
  input.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
  input.focus({ preventScroll: true })
}
