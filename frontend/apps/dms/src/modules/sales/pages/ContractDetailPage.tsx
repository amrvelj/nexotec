import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Anchor, Group, Stack, Text, Title } from '@mantine/core'
import { Ban, FileSignature } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  Badge,
  DetailHeader,
  SalesStatusBadge,
  SalesTypeBadge,
  StatRow,
  OverlayContent,
  useOverlay,
  useSetBreadcrumb,
  type RowMenuGroups,
  focusRefusedEntry,
} from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import {
  DealContactContainer,
  DealPricingContainer,
  DealTradeInContainer,
  DealVehicleContainer,
  useDealContact,
} from '../components/deal-workspace/DealWorkspaceContainers'
import { SalesDocumentsSection } from '../components/SalesDocumentsSection'
import { SalesVersionsSection } from '../components/SalesVersionsSection'
import { TradeInArrival, showsTradeInArrival } from '../components/contract-detail/TradeInArrival'
import { RequestInvoiceDialog, type RequestInvoiceBody } from '../components/contract-detail/RequestInvoiceDialog'
import { HandoverSection } from '../components/contract-detail/HandoverSection'
import { RegistrationDone } from '../components/contract-detail/RegistrationDone'
import { ContractTermsSection } from '../components/contract-detail/ContractTermsSection'
import { contractTermsBlocked, isContractTextRefusal, useContractTerms } from '../components/contract-detail/useContractTerms'
import { ConfirmContractDialog, type ConfirmContractBody } from '../components/contract-detail/ConfirmContractDialog'
import { CancelContractDialog } from '../components/contract-detail/CancelContractDialog'
import { ContractMissingLine, type ContractMissingItem } from '../components/contract-detail/ContractMissingLine'
import { DealDepositFields } from '../components/deal-workspace/DealDepositFields'
import { goToDealPart } from '../components/deal-workspace/goToDealPart'
import { DealOwnerSelect } from '../components/deal-workspace/DealOwnerSelect'
import { DealLeasingContainer } from '../components/deal-workspace/DealLeasingContainer'
import { InventoryNumberLink } from '../components/deal-workspace/InventoryNumberLink'
import { buildDealTakeOverAction, buildReopenContractAction, useContractLifecycle } from '../components/dealRowMenu'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useReadsScreen } from '../../../auth/useReadsScreen'
import { MARGIN_FIGURE_MODULES, useReadsWithPrices } from '../../../auth/useReadsWithPrices'
import { useAuth } from '../../../auth/AuthContext'
import { ContactDetailContent } from '../../contact'
import { StockDetailContent } from '../../stock'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useDealSaveQueue } from '../../../shared/useSaveQueue'
import { PageLoading } from '../../../shared/PageLoading'
import { ValuationSourceMarker } from '../../valuation'
import { depositRefusalText } from '../depositRefusal'
import { translatedSalesDealStatusLabel, translatedSalesEntityTypeLabel } from '../salesOptions'
import { formatCurrencyChf, formatDate } from '../../../shared/format'
import type { SalesContractRead, ValuationRead } from '../../../api/types'
import { apiRefusalText, noAnswerText } from '../../../shared/apiRefusal'
import { ReservedCarRefusal } from '../../../shared/ReservedCarRefusal'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { VehicleChangedBanner } from '../components/deal-workspace/InventoryChangedBanner'

export function ContractDetailPage() {
  const { id } = useParams<{ id: string }>()
  if (!id) return null
  // A contract shown before comes from the cache, without the loader: what was typed at one never goes to the next.
  return <ContractDetailContent key={id} contractId={id} />
}

export interface ContractDetailContentProps {
  contractId: string
  /** § ADR-059 — true when rendered as an Overlay rather than the real
   * `/sales/contracts/:id` route. */
  embedded?: boolean
}

/**
 * FR-S contract detail — confirmed live: business-key lineage
 * ("C-001195 ← O-003216"), badges, primary "Vertrag bestätigen" /
 * overflow "Stornieren", the 4-stat hero row (Verkaufspreis /
 * Eintauschfahrzeug / Zu bezahlen / Marge). Preisaufbau/Beteiligte/
 * Dokumente/Verlauf tabs and the document print-preview (ADR-063) extend
 * this same shell in PR-7/8.
 *
 * KAN-67 (ADR-083) — while the contract is pending, the offer workspace's
 * own contact (since KAN-307, ADR-083 amended), vehicle, price build-up
 * and trade-in containers complete or adjust it in place. Confirming
 * freezes it: the containers are gone and the server refuses any edit. A
 * contract without a buyer cannot be confirmed (KAN-307).
 */
export function ContractDetailContent({ contractId: id, embedded = false }: ContractDetailContentProps) {
  const { t, i18n } = useTranslation()
  // KAN-405: «Übernehmen» takes the contract for the signed-in user.
  const currentUserId = useAuth().user?.id ?? null
  const queryClient = useQueryClient()
  const [confirmError, setConfirmError] = useState<{ text: string; title?: string } | null>(null)
  // KAN-1563: «Vertrag bestätigen» asks once, in a dialog, before it signs.
  const [confirmDialogOpen, setConfirmDialogOpen] = useState(false)
  const [cancelError, setCancelError] = useState<{ text: string; title?: string } | null>(null)
  // KAN-1330: «Stornieren …» asks in a dialog what it undoes and why. A failed cancel keeps its
  // reason there; sent unchanged it is the same request under the same key.
  const [cancelDialogOpen, setCancelDialogOpen] = useState(false)
  // KAN-266 — one key per kind: a confirm retried after a lost response
  // gets its success replayed instead of a version conflict. Each success
  // renews its kind's key.
  const confirmKey = useIdempotencyKey()
  const cancelKey = useIdempotencyKey()
  const [editError, setEditError] = useState<ReactNode>(null)
  // KAN-288 — a typed price still waiting out its debounce, or a save on its
  // way to the server. Confirming meanwhile would sign the previous figure
  // and drop the typed one (the edit section unmounts on confirm), so the
  // primary action waits for both.
  const [pricingUnsaved, setPricingUnsaved] = useState(false)
  // KAN-943 — a leasing figure waiting out its debounce holds it too.
  const [leasingUnsaved, setLeasingUnsaved] = useState(false)
  // KAN-1376 — and a deposit or its due day.
  const [depositUnsaved, setDepositUnsaved] = useState(false)
  // KAN-1328 — unsaved, and no save will come: a figure or a deposit entry the seller must correct
  // first, so the reason names that instead of «wird noch gespeichert» (as the offer does, KAN-1208).
  const [pricingHeld, setPricingHeld] = useState(false)
  const [leasingHeld, setLeasingHeld] = useState(false)
  const [depositHeld, setDepositHeld] = useState<string | null>(null)
  const editRef = useRef<HTMLDivElement>(null)
  // KAN-1330: the cards a «still open» link goes to, looked up in this contract alone (another
  // may lie under it as an overlay, ADR-059).
  const pageRef = useRef<HTMLDivElement>(null)
  const overlay = useOverlay()
  // Every endpoint this page writes to asks this one right; without it the contract is read
  // (KAN-1649, ADR-104): no action, no input, the same values as text.
  const canWriteContracts = useCanWrite('sales_contracts')
  // KAN-928 — «Wieder öffnen» on a cancelled contract.
  const contractLifecycle = useContractLifecycle()
  // KAN-1331 — the trade-in form, open and changed, holds signing as well (KAN-288). Only its own
  // «Speichern» saves it, so the seller is told what to do, not that it is being saved.
  const [tradeInUnsaved, setTradeInUnsaved] = useState(false)

  const contractQuery = useQuery({
    queryKey: ['sales-contract', id],
    queryFn: () => api.get<SalesContractRead>(`/sales/contracts/${id}`),
    enabled: Boolean(id),
  })
  // KAN-955: a signing writes the contract's document when it had none, or one that says something
  // else — also a colleague's, or one whose answer never came. So the list is read again whenever the
  // page learns of another status, by whatever way, and with the contract after a refusal; «Senden»
  // waits for it.
  const rereadDocuments = useCallback(async () => {
    const documents = { queryKey: ['sales-documents', 'contract', id] }
    // A first reading still on its way answers from before the signing, and a second would join it.
    await queryClient.cancelQueries(documents)
    await queryClient.invalidateQueries(documents)
  }, [queryClient, id])
  const contractStatus = contractQuery.data?.status
  const knownStatus = useRef(contractStatus)
  useEffect(() => {
    if (knownStatus.current !== undefined && knownStatus.current !== contractStatus) void rereadDocuments()
    knownStatus.current = contractStatus
  }, [contractStatus, rereadDocuments])

  // KAN-1329 — the legal texts: what would print now, or what was signed.
  const termsQuery = useContractTerms(id, contractQuery.data)

  // KAN-101 — the trade-in figure is marked manual where it is (ADR-048).
  const readsValuations = useReadsScreen('/valuations')
  const marginShown = useReadsWithPrices(...MARGIN_FIGURE_MODULES)
  const tradeInValuationId = contractQuery.data?.tradeInValuationId ?? null
  const tradeInValuationQuery = useQuery({
    queryKey: ['valuation', tradeInValuationId],
    queryFn: () => api.get<ValuationRead>(`/valuations/${tradeInValuationId}`),
    enabled: readsValuations && tradeInValuationId != null,
  })

  useSetBreadcrumb(embedded ? null : [{ label: t('shell.nav.sales'), href: '/sales' }, contractQuery.data?.contractNumber ?? t('contractDetail.breadcrumbFallback')])

  // KAN-307 — the buyer's record, for its do-not-contact state (the server
  // refuses that confirmation; the button says so first).
  const buyer = useDealContact(contractQuery.data?.contactId).data ?? null

  // KAN-288 / KAN-314 — every save (autosave PATCH, line items, trade-in)
  // runs through one queue: one after the other, each with the version the
  // previous one returned (the server locks the contract row on each), and
  // Confirm waits while any is queued or on its way. The queue reads the
  // contract from the query cache when a save is sent, so the configurator
  // overlay's closure sends the current version too.
  const saves = useDealSaveQueue<SalesContractRead>(
    () => queryClient.getQueryData<SalesContractRead>(['sales-contract', id]),
    (updated) => {
      setEditError(null)
      queryClient.setQueryData(['sales-contract', id], updated)
    }
  )

  // A refused edit is said in the user's language, keyed off the 409's
  // shape (never the backend's English message), and the page refetches so
  // it shows what the contract now is — confirmed in another tab, say.
  const editRefusalMessage = (err: unknown): ReactNode => {
    const noAnswer = noAnswerText(t, err)
    if (noAnswer) return noAnswer
    if (err instanceof ApiError && err.status === 409) {
      const details = (err.details ?? {}) as Record<string, unknown>
      if (details.currentVersion != null) return t('contractDetail.errors.editRefused.staleVersion')
      if (details.reason === 'contract_not_pending') return t('apiRefusal.reasons.contract_not_pending')
      if (details.reason === 'contract_priced_without_inputs') return t('apiRefusal.reasons.contract_priced_without_inputs')
      // KAN-1588: the car picked for this contract is another contract's, sold or deleted.
      if (['vehicle_reserved', 'vehicle_left_stock', 'vehicle_removed_from_stock'].includes(String(details.reason))) {
        return (
          <ReservedCarRefusal
            error={err}
            fallbackKey="contractDetail.errors.editRefused.generic"
            reservedKey="contractDetail.errors.editRefused.vehicleReserved"
          />
        )
      }
    }
    if (err instanceof ApiError && err.details?.reason === 'contract_text_unknown') {
      return t('apiRefusal.reasons.contract_text_unknown')
    }
    // KAN-656: the buyer chosen was merged into another; the contact
    // container offers the survivor.
    if (err instanceof ApiError && err.status === 409 && err.details?.reason === 'contact_merged') {
      return t('offerWorkspace.contact.mergedRefused')
    }
    // KAN-1328: the field holds such a discount; this is a price that fell meanwhile.
    if (err instanceof ApiError && err.details?.reason === 'discount_exceeds_price') {
      return apiRefusalText(t, err, 'contractDetail.errors.editRefused.generic')
    }
    return depositRefusalText(t, err) ?? t('contractDetail.errors.editRefused.generic')
  }

  const patchContract = async (patch: Record<string, unknown>) => {
    try {
      await saves.save((current) =>
        api.patch<SalesContractRead>(`/sales/contracts/${id}`, patch, { 'If-Match': String(current.version) })
      )
    } catch (err) {
      // A deposit refused over itself is said beside its field (DealDepositFields), not up here.
      const saidAtField = ('depositAmount' in patch || 'depositDueDate' in patch) && depositRefusalText(t, err) !== null
      if (!saidAtField) setEditError(editRefusalMessage(err))
      void contractQuery.refetch()
      void rereadDocuments()
      // KAN-1329: the picked text left the Betrieb's list; the contract's version, and with it the
      // texts' key, has not moved.
      if (err instanceof ApiError && err.details?.reason === 'contract_text_unknown') void termsQuery.refetch()
      throw err
    }
  }

  // Confirmation is refused (409) for a contact the dealership may not
  // contact, may not extend credit to (FR-S-24), or whose address it does
  // not have (D-20 / KAN-55); or the page is stale (If-Match version
  // conflict). The backend names a machine-readable `details.reason` for
  // the contact guards; the English message it also sends is never shown
  // — the localised sentence is built here, and an unknown 409 falls back
  // to the localised generic, never the backend string.
  const confirmRefusalMessage = (err: unknown): string => {
    const noAnswer = noAnswerText(t, err)
    if (noAnswer) {
      void contractQuery.refetch()
      return noAnswer
    }
    // KAN-1329: a legal text that cannot print — a 409, or a 422 naming its placeholder without a
    // value. The Betrieb changed it after this page loaded, so the texts are read again.
    if (isContractTextRefusal(err)) {
      void termsQuery.refetch()
      return apiRefusalText(t, err, 'contractDetail.errors.confirmRefused.generic')
    }
    if (!(err instanceof ApiError) || err.status !== 409) {
      // KAN-955: the ordered car enters stock, so its configuration names brand and model.
      if (err instanceof ApiError && err.details?.reason === 'configuration_needs_brand_and_model') {
        return t('contractDetail.errors.confirmRefused.vehicleNeedsModel')
      }
      // Every other reason in its own words: the deposit, judged again when signing (KAN-1376), a
      // trade-in without its model, a document that cannot be printed (KAN-955).
      return apiRefusalText(t, err, 'contractDetail.errors.confirmRefused.generic')
    }
    const details = (err.details ?? {}) as Record<string, unknown>
    if (details.currentVersion != null) {
      // check_version fires before the contact guards — a contract
      // confirmed / cancelled in another tab, not yet refetched here.
      void contractQuery.refetch()
      return t('contractDetail.errors.confirmRefused.staleVersion')
    }
    switch (details.reason) {
      case 'missing_contact':
        return t('apiRefusal.reasons.missing_contact')
      case 'missing_address':
        return t('apiRefusal.reasons.missing_address')
      case 'missing_vehicle':
        return t('contractDetail.errors.confirmRefused.missingVehicle')
      case 'missing_price':
        return t('contractDetail.errors.confirmRefused.missingPrice')
      case 'trade_in_valuation_expired':
        return t('apiRefusal.reasons.trade_in_valuation_expired')
      case 'vehicle_left_stock':
        return t('contractDetail.errors.confirmRefused.vehicleLeftStock')
      case 'vehicle_removed_from_stock':
        // KAN-926: the car was deleted from stock; the re-read contract shows its notice too.
        void contractQuery.refetch()
        return t('apiRefusal.reasons.vehicle_removed_from_stock')
      case 'do_not_contact':
        return t('apiRefusal.reasons.do_not_contact')
      case 'credit_block':
        return t('apiRefusal.reasons.credit_block', {
          reason: String(details.creditBlockReason ?? '—'),
        })
      case 'bad_status':
        return t('apiRefusal.reasons.bad_status')
      default:
        return t('contractDetail.errors.confirmRefused.generic')
    }
  }

  // KAN-523 — «Rechnung anfordern», with the plate the car leaves with.
  const [invoiceDialogOpen, setInvoiceDialogOpen] = useState(false)
  const [invoiceNotice, setInvoiceNotice] = useState<string | null>(null)
  const requestInvoiceKey = useIdempotencyKey()
  const requestInvoice = async (body: RequestInvoiceBody | undefined, plate: string | undefined) => {
    const contract = contractQuery.data
    if (!contract) return
    const path = `/sales/contracts/${id}/request-invoice`
    const updated = await api.post<SalesContractRead>(path, body, {
      'If-Match': String(contract.version),
      ...requestInvoiceKey.headers([path, body ?? null]),
    })
    requestInvoiceKey.renew()
    queryClient.setQueryData(['sales-contract', id], updated)
    // KAN-1379: the plate is on the registration's list now, and on the car from today.
    void queryClient.invalidateQueries({ queryKey: ['sales-contract-registration', id] })
    setInvoiceNotice(plate ? t('contractDetail.requestInvoice.requestedWithPlate', { plate }) : t('contractDetail.requestInvoice.requested'))
  }

  const confirm = async (body?: ConfirmContractBody) => {
    if (tradeInUnsaved) return
    const contract = contractQuery.data
    if (!contract || pricingUnsaved || leasingUnsaved || depositUnsaved || saves.pending > 0) return
    setConfirmError(null)
    try {
      const path = `/sales/contracts/${id}/confirm`
      const updated = await api.post<SalesContractRead>(path, body, {
        'If-Match': String(contract.version),
        // KAN-1563: the body is part of the request, so of its key (a changed delivery day is a new request).
        ...confirmKey.headers([path, body]),
      })
      confirmKey.renew()
      queryClient.setQueryData(['sales-contract', id], updated)
    } catch (err) {
      // Without an answer nobody knows whether it was, so no title says it was not (KAN-1719).
      setConfirmError({ text: confirmRefusalMessage(err), title: noAnswerText(t, err) ? undefined : t('contractDetail.errors.confirmRefused.title') })
      void rereadDocuments()
    }
  }

  // KAN-273 (ADR-035): a refused cancel says so, in the user's language like
  // a refused confirm (the backend's English message is never shown); a
  // stale page is refetched so the retry carries the current version.
  const cancelRefusalMessage = (err: unknown): string => {
    const noAnswer = noAnswerText(t, err)
    if (noAnswer) {
      void contractQuery.refetch()
      void rereadDocuments()
      return noAnswer
    }
    if (err instanceof ApiError && err.status === 409 && (err.details ?? {}).currentVersion != null) {
      void contractQuery.refetch()
      void rereadDocuments()
      return t('contractDetail.errors.cancelRefused.staleVersion')
    }
    return t('contractDetail.errors.cancelRefused.generic')
  }

  const cancel = async (reason: string): Promise<boolean> => {
    const contract = contractQuery.data
    if (!contract) return false
    setCancelError(null)
    try {
      const path = `/sales/contracts/${id}/cancel`
      const body = { reason }
      const updated = await api.post<SalesContractRead>(path, body, {
        'If-Match': String(contract.version),
        ...cancelKey.headers([path, body]),
      })
      cancelKey.renew()
      queryClient.setQueryData(['sales-contract', id], updated)
      return true
    } catch (err) {
      setCancelError({ text: cancelRefusalMessage(err), title: noAnswerText(t, err) ? undefined : t('contractDetail.errors.cancelRefused.title') })
      return false
    }
  }

  if (contractQuery.isLoading) return <PageLoading shape="record" />
  if (contractQuery.isError || !contractQuery.data) {
    return (
      <Alert color="red" title={t('contractDetail.errors.failedToLoad')}>
        {apiRefusalText(t, contractQuery.error, 'contractDetail.errors.somethingWentWrong')}
      </Alert>
    )
  }

  const contract = contractQuery.data
  const businessKey = contract.offerNumber ? `${contract.contractNumber} ← ${contract.offerNumber}` : contract.contractNumber
  const isPending = contract.status === 'pending'
  const isTerminal = contract.status === 'cancelled' || contract.status === 'invoiced'
  // KAN-66 (G-67) — a contract born from a contact with no offer
  // (KAN-58) has no vehicle and no price. Mirror the backend's own
  // completeness guard here (ADR-061: don't invite a click that will only
  // be refused) rather than waiting for the 409 to say so.
  // CHF 0.00 counts as a price (Anto, 2026-10-10, KAN-67) — only an empty
  // one is refused, as on the server.
  const isEmpty = contract.vehicleSource == null || contract.grossPrice == null
  // KAN-307 (Anto, 2026-10-12) — never signed without a buyer; mirrors the
  // server's `missing_contact` refusal.
  const hasNoBuyer = contract.contactId == null
  const buyerDoNotContact = buyer?.lifecycleStatus === 'do_not_contact'
  // KAN-924 — D-20: the server refuses a buyer without a usable domicile
  // address (`missing_address`); the button says so first (ADR-061). The
  // record's `address` is that very address (`has_usable_domicile_address`
  // is "`ContactRead.address is not None`"). Unknown while the record loads.
  const buyerMissingAddress = buyer != null && buyer.address == null
  // A contract priced before contracts kept their pricing inputs: its
  // figures stand, but the server refuses to rebuild them (409
  // contract_priced_without_inputs) — say so instead of offering editors;
  // only its buyer can still be picked, when it has none (KAN-315).
  const pricedWithoutInputs = contract.vehicleSnapshotFrozenAt == null && contract.grossPrice != null
  const heldReason = pricingHeld || leasingHeld ? t('offerWorkspace.continueDisabled.heldFigure') : depositHeld
  const isSaving = pricingUnsaved || leasingUnsaved || depositUnsaved || saves.pending > 0
  // ADR-063, KAN-1328: neither signed nor printed while an entry on screen is not on the contract.
  const editPendingReason = !isPending
    ? undefined
    : heldReason
      ? heldReason
      : isSaving
        ? t('contractDetail.actions.confirmDisabledReasonSaving')
        : tradeInUnsaved
          ? t('offerWorkspace.tradeIn.unsaved')
          : undefined
  // KAN-1329 — the server refuses to sign a contract one of whose texts cannot print.
  const termsBlocked = isPending && contractTermsBlocked(termsQuery.data)
  const confirmDisabledReason = !isPending
    ? t('contractDetail.actions.confirmDisabledReason')
    : hasNoBuyer
      ? t('contractDetail.actions.confirmDisabledReasonNoBuyer')
      : buyerDoNotContact
        ? t('apiRefusal.reasons.do_not_contact')
        : buyerMissingAddress
          ? t('apiRefusal.reasons.missing_address')
          : isEmpty
          ? t('contractDetail.actions.confirmDisabledReasonEmpty')
          : (editPendingReason ?? (termsBlocked ? t('contractDetail.terms.confirmBlocked') : undefined))

  // KAN-523 — a confirmed contract's primary action is «Rechnung anfordern»
  // (ADR-061: one primary action); the server's gates are mirrored so the
  // click is never invited only to be refused.
  const isConfirmed = contract.status === 'confirmed'
  // KAN-539 — once per contract: after the request the action stays visible,
  // disabled, and names the day it was done.
  const requestInvoiceDisabledReason = !isConfirmed
    ? t('contractDetail.actions.requestInvoiceDisabledNotConfirmed')
    : contract.invoiceRequestedAt
      ? t('contractDetail.actions.requestInvoiceDisabledAlreadyRequested', {
          date: formatDate(contract.invoiceRequestedAt, toSwissLocale(i18n.language as SupportedLanguage)),
        })
      : contract.isLegacy
        ? t('contractDetail.actions.requestInvoiceDisabledLegacy')
        : !contract.isInvoiceable
          ? t('contractDetail.actions.requestInvoiceDisabledNotPurchased')
          : undefined
  const runPrimaryAction = () => {
    if (isConfirmed) {
      setInvoiceNotice(null)
      setInvoiceDialogOpen(true)
      return
    }
    // A day that cannot be read was never saved: back to it, instead of signing without it (KAN-1045).
    if (focusRefusedEntry(editRef.current)) return
    setConfirmDialogOpen(true)
  }

  const containerProps = {
    ownerType: 'contract' as const,
    deal: contract,
    patch: patchContract,
    save: saves.save,
    canWrite: canWriteContracts,
  }
  // ADR-059 — the buyer's and the stock record open over the contract, never
  // instead of it.
  const openContactOverlay = () => {
    if (!contract.contactId) return
    overlay.push({
      key: `contact-overlay-${contract.contactId}`,
      content: <OverlayContent><ContactDetailContent contactId={contract.contactId} embedded /></OverlayContent>,
    })
  }
  const openStockItemOverlay = () => {
    if (!contract.stockItemId) return
    overlay.push({
      key: `stock-overlay-${contract.stockItemId}`,
      content: <OverlayContent><StockDetailContent stockItemId={contract.stockItemId} embedded /></OverlayContent>,
    })
  }

  // KAN-1330: everything that keeps «Vertrag bestätigen» back, said on the page at once, each with
  // the way to settle it. The button's own reason names the first only; a save on its way is no gap.
  // Without the right to write the contract nothing on it settles one: named, no link.
  const goTo = (part: string) =>
    canWriteContracts
      ? () => goToDealPart(pageRef.current?.querySelector<HTMLElement>(`[data-contract-part="${part}"]`))
      : undefined
  const missingItems: ContractMissingItem[] = !isPending
    ? []
    : [
        ...(hasNoBuyer ? [{ id: 'buyer', onGo: goTo('contact') } as const] : []),
        ...(buyerDoNotContact ? [{ id: 'doNotContact', onGo: goTo('contact') } as const] : []),
        ...(buyerMissingAddress ? [{ id: 'address', onGo: openContactOverlay } as const] : []),
        // Priced without inputs, it has no vehicle card and the server takes no car: named, no link.
        ...(contract.vehicleSource == null ? [{ id: 'vehicle', onGo: pricedWithoutInputs ? undefined : goTo('vehicle') } as const] : []),
        ...(contract.grossPrice == null ? [{ id: 'price', onGo: goTo('pricing') } as const] : []),
        ...(termsBlocked ? [{ id: 'terms', onGo: goTo('terms') } as const] : []),
      ]

  // KAN-405: «Übernehmen» — the deal's one definition, shared with the Sales
  // list's row menu (ADR-061); sent through this page's save queue.
  const takeOverAction = buildDealTakeOverAction(t, { entityType: 'contract', ...contract }, currentUserId, () => {
    if (currentUserId) void patchContract({ ownerUserId: currentUserId }).catch(() => {})
  })
  // KAN-405: the responsible seller while the contract is pending — also on
  // one priced without inputs, whose seller alone may change (Anto, 2026-10-28).
  const ownerSelect = <DealOwnerSelect deal={contract} onChange={(ownerUserId) => patchContract({ ownerUserId })} canWrite={canWriteContracts} />

  // KAN-928 — «Wieder öffnen» on a cancelled contract (the list row's own
  // definition, ADR-061); hidden for a role that may not write contracts.
  const reopenAction =
    contract.status === 'cancelled'
      ? buildReopenContractAction(t, contract, contractLifecycle.pendingContractId === contract.id, () =>
          void contractLifecycle.reopen(contract.id, contract)
        )
      : null

  const overflowActions: RowMenuGroups | undefined = !canWriteContracts ? undefined : {
    navigate: [],
    edit: [takeOverAction, ...(reopenAction ? [reopenAction] : [])],
    destructive: [
      {
        label: t('contractDetail.actions.cancel'),
        icon: <Ban size={16} />,
        onClick: () => setCancelDialogOpen(true),
        // KAN-147 — a sale migrated from the legacy system is history; the
        // backend refuses its cancellation (409 legacy_sale).
        disabled: isTerminal || contract.isLegacy,
        disabledReason: isTerminal
          ? t('contractDetail.actions.cancelDisabledReason')
          : contract.isLegacy
            ? t('contractDetail.actions.cancelDisabledReasonLegacy')
            : undefined,
      },
    ],
  }

  return (
    <div ref={pageRef} style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {confirmError && (
        <Alert color="red" title={confirmError.title} withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setConfirmError(null)}>
          {confirmError.text}
        </Alert>
      )}
      {contractLifecycle.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={contractLifecycle.clearError}>
          {contractLifecycle.error}
        </Alert>
      )}
      {cancelError && (
        <Alert color="red" role="alert" title={cancelError.title} withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setCancelError(null)}>
          {cancelError.text}
        </Alert>
      )}

      {invoiceNotice && (
        <Alert color="green" role="status" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setInvoiceNotice(null)}>
          {invoiceNotice}
        </Alert>
      )}

      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<FileSignature size={24} />}
        title={contract.vehicleLabel ?? t('contractDetail.untitled')}
        businessKey={businessKey}
        badges={
          <>
            <SalesTypeBadge entityType="contract" label={translatedSalesEntityTypeLabel(t, 'contract')} />
            <SalesStatusBadge status={contract.status as never} label={translatedSalesDealStatusLabel(t, contract.status as never)} />
            {/* KAN-1176: the requested invoice where the contract's state is shown, with the
                day and who asked (the name as it stood) — not only in the greyed button's tooltip. */}
            {contract.invoiceRequestedAt && (
              <Badge tone="informational" dot>
                {contract.invoiceRequestedByLabel
                  ? t('contractDetail.invoiceRequested.badgeBy', {
                      date: formatDate(contract.invoiceRequestedAt, toSwissLocale(i18n.language as SupportedLanguage)),
                      name: contract.invoiceRequestedByLabel,
                    })
                  : t('contractDetail.invoiceRequested.badge', {
                      date: formatDate(contract.invoiceRequestedAt, toSwissLocale(i18n.language as SupportedLanguage)),
                    })}
              </Badge>
            )}
            {/* KAN-570: beside the car (the title) once the vehicle container,
                which shows it while the contract is edited, is gone. */}
            {!(isPending && !pricedWithoutInputs) && contract.stockItemId && contract.stockItemLabel && (
              <InventoryNumberLink
                stockNumber={contract.stockItemLabel}
                onOpen={contract.vehicleRemovedFromStockAt ? undefined : openStockItemOverlay}
              />
            )}
          </>
        }
        primaryAction={!canWriteContracts ? undefined : {
          label: isConfirmed ? t('contractDetail.actions.requestInvoice') : t('contractDetail.actions.confirm'),
          onClick: runPrimaryAction,
          disabled: isConfirmed
            ? requestInvoiceDisabledReason !== undefined
            : !isPending || hasNoBuyer || buyerDoNotContact || buyerMissingAddress || isEmpty || isSaving || tradeInUnsaved || termsBlocked,
          disabledReason: isConfirmed ? requestInvoiceDisabledReason : confirmDisabledReason,
        }}
        overflowActions={overflowActions}
      />

      <ContractMissingLine items={missingItems} />

      <StatRow
        stats={[
          { label: t('contractDetail.stats.grossPrice'), value: contract.grossPrice != null ? formatCurrencyChf(Number(contract.grossPrice)) : '—' },
          {
            label: t('contractDetail.stats.tradeIn'),
            value:
              contract.tradeInValue != null ? (
                <Group gap={6} component="span">
                  <span style={{ whiteSpace: 'nowrap' }}>{`− ${formatCurrencyChf(Number(contract.tradeInValue))}`}</span>
                  {tradeInValuationQuery.data && <ValuationSourceMarker source={tradeInValuationQuery.data.source} />}
                </Group>
              ) : (
                '—'
              ),
            negative: contract.tradeInValue != null,
          },
          { label: t('contractDetail.stats.payable'), value: contract.payable != null ? formatCurrencyChf(Number(contract.payable)) : '—' },
          // KAN-872: no tile for a user from whom the server withholds the margin.
          ...(marginShown
            ? [
                {
                  label: t('contractDetail.stats.margin'),
                  value: contract.margin != null ? formatCurrencyChf(Number(contract.margin)) : '—',
                },
              ]
            : []),
        ]}
      />

      {/* KAN-1563: the day the contract was signed — the day «Vertrag bestätigen» was pressed. */}
      {contract.signedAt && (
        <Text size="sm" c="dimmed" data-testid="contract-signed-at">
          {t('contractDetail.signedAt', { date: formatDate(contract.signedAt, toSwissLocale(i18n.language as SupportedLanguage)) })}
        </Text>
      )}
      {/* KAN-1843 (Anto, 28.12.2026): the deal went back to the offer. One that was never generated is a
          draft again and stands in no list (KAN-1695), so this is the way to it. It only opens a record:
          a role that may not write has it too. */}
      {contract.status === 'cancelled' && contract.offerId && (
        <Anchor component={Link} to={`/sales/offers/${contract.offerId}`} size="sm" fw={600} style={{ alignSelf: 'flex-start' }}>
          {t('contractDetail.openOffer', { offerNumber: contract.offerNumber ?? '' }).trim()}
        </Anchor>
      )}
      {/* KAN-1379 (FR-S-32): a cancelled sale takes nothing back at the Strassenverkehrsamt. */}
      {contract.status === 'cancelled' && contract.signedAt && <RegistrationDone contractId={id} />}
      {/* KAN-1566 (FR-S-33): «Eintausch ist da», noted with one click on a signed contract. */}
      {showsTradeInArrival(contract) && (
        <TradeInArrival
          contract={contract}
          canWrite={canWriteContracts}
          onWritten={(updated) => queryClient.setQueryData(['sales-contract', id], updated)}
          onRefused={() => void contractQuery.refetch()}
        />
      )}
      {contract.financing && <Text size="sm" c="dimmed">{t('contractDetail.financing')}: {t(`salesEnums.financing.${contract.financing}`)}</Text>}

      {/* KAN-315 (Anto, 2026-10-12) — its price stays as it stands, but one
          without a buyer may be given one: the contact container alone,
          never the vehicle, price or trade-in. The server takes a PATCH of
          the contact only, for a contract that has none. */}
      {isPending && pricedWithoutInputs && (
        <Stack gap="md" data-testid="contract-priced-without-inputs">
          <Alert color="gray">
            {hasNoBuyer && canWriteContracts ? t('contractDetail.edit.pricedWithoutInputsNoBuyer') : t('apiRefusal.reasons.contract_priced_without_inputs')}
          </Alert>
          {editError && (
            <Alert color="red" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setEditError(null)}>
              {editError}
            </Alert>
          )}
          {ownerSelect}
          <div data-contract-part="contact" tabIndex={-1}>
            <DealContactContainer ownerType="contract" deal={contract} patch={patchContract} onOpenContact={openContactOverlay} canWrite={canWriteContracts} />
          </div>
        </Stack>
      )}

      {/* KAN-553 (ADR-115): the stock car changed after this contract was priced. */}
      {isPending && (
        <VehicleChangedBanner
          ownerType="contract"
          vehicleRemovedAt={contract.vehicleRemovedFromStockAt}
          vehicleChangedAt={contract.vehicleChangedAt}
          vehicleChangedFields={contract.vehicleChangedFields}
          canWrite={canWriteContracts}
          // An entry held for the seller is no save under way: a new price may be what lets it through.
          busy={saves.pending > 0 || (isSaving && !heldReason)}
          {...(pricedWithoutInputs
            ? {}
            : {
                onRefresh: () => saves.save((current) => api.post<SalesContractRead>(`/sales/contracts/${id}/vehicle-refresh`, undefined, { 'If-Match': String(current.version) })),
                onDismiss: () => saves.save((current) => api.post<SalesContractRead>(`/sales/contracts/${id}/vehicle-refresh/dismiss`, undefined, { 'If-Match': String(current.version) })),
              })}
        />
      )}

      {isPending && !pricedWithoutInputs && (
        <Stack ref={editRef} gap="md" data-testid="contract-edit">
          {canWriteContracts && (
            <div>
              <Title order={4}>{t('contractDetail.edit.title')}</Title>
              <Text size="sm" c="dimmed">{t('contractDetail.edit.hint')}</Text>
            </div>
          )}
          {editError && (
            <Alert color="red" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setEditError(null)}>
              {editError}
            </Alert>
          )}
          {ownerSelect}
          <div data-contract-part="contact" tabIndex={-1}>
            <DealContactContainer ownerType="contract" deal={contract} patch={patchContract} onOpenContact={openContactOverlay} canWrite={canWriteContracts} />
          </div>
          <div data-contract-part="vehicle" tabIndex={-1}>
            <DealVehicleContainer {...containerProps} onOpenStockItem={openStockItemOverlay} />
          </div>
          <div data-contract-part="pricing" tabIndex={-1}>
            <DealPricingContainer {...containerProps} onOpenStockItem={openStockItemOverlay} onUnsavedChange={setPricingUnsaved} onHeldChange={setPricingHeld}>
              <DealDepositFields deal={contract} patch={patchContract} onUnsavedChange={setDepositUnsaved} onHeldChange={setDepositHeld} canWrite={canWriteContracts} />
            </DealPricingContainer>
          </div>
          <DealTradeInContainer {...containerProps} onUnsavedChange={setTradeInUnsaved} />
          {/* KAN-943 — the offer's leasing figures, edited here while pending. */}
          <DealLeasingContainer deal={contract} patch={patchContract} onUnsavedChange={setLeasingUnsaved} onHeldChange={setLeasingHeld} canWrite={canWriteContracts} />
        </Stack>
      )}

      {/* KAN-943 — a contract past editing shows the figures it was signed with. */}
      {!(isPending && !pricedWithoutInputs) && contract.financing === 'leasing' && (
        <DealLeasingContainer deal={contract} patch={patchContract} readOnly canWrite={canWriteContracts} />
      )}

      {/* KAN-1329 (FR-S-15): the warranty and payment line the seller picks, with the two fixed
          texts, also on a contract priced without inputs; afterwards the words that were signed. */}
      <ContractTermsSection query={termsQuery} isPending={isPending} canWrite={canWriteContracts} onPick={patchContract} />

      {/* KAN-1375 (HO-01, H-11): the region «Übergabe» of a signed contract, a section of its own. */}
      {(contract.status === 'confirmed' || contract.status === 'invoiced') && (
        <HandoverSection contract={contract} canWrite={canWriteContracts} />
      )}

      <SalesDocumentsSection
        ownerType="contract"
        ownerId={id}
        contractCancelled={contract.status === 'cancelled'}
        contractTextsBlocked={termsBlocked}
        editPendingReason={editPendingReason}
      />
      <SalesVersionsSection ownerType="contract" ownerId={id} current={contract} currentTerms={termsQuery.data?.terms} />

      <ConfirmContractDialog opened={confirmDialogOpen} onClose={() => setConfirmDialogOpen(false)} onConfirm={confirm} />
      {/* Keyed: another contract's dialog starts without this one's reason. */}
      <CancelContractDialog key={id} contract={contract} opened={cancelDialogOpen} onClose={() => setCancelDialogOpen(false)} onCancelContract={cancel} />
      <RequestInvoiceDialog contractId={id} opened={invoiceDialogOpen} onClose={() => setInvoiceDialogOpen(false)} onRequest={requestInvoice} />
    </div>
  )
}
