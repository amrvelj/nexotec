import { useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Ban, ExternalLink, FileSignature, RotateCcw, Trash2, UserCheck } from 'lucide-react'
import { Stack, Text, Textarea } from '@mantine/core'
import { FormDialog, type RowMenuAction, type RowMenuGroups } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import { useAuth } from '../../../auth/AuthContext'
import type { SalesContractRead, SalesOfferRead } from '../../../api/types'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { ReservedCarRefusal } from '../../../shared/ReservedCarRefusal'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useMissingFields } from '../../../shared/useMissingFields'

/** The statuses a deal is still worked on in: a draft or sent offer, a
 * pending contract (the unassigned queue's own definition, KAN-200). */
const OPEN_DEAL_STATUSES = new Set(['draft', 'open', 'pending'])

export interface TakeOverTarget {
  entityType: 'offer' | 'contract'
  status: string
  ownerUserId?: string | null
  ownerLabel?: string | null
  /** KAN-492 — an offer's live contract: the offer is read-only while it
   * exists (KAN-408), so its seller is changed on the contract. */
  liveContractNumber?: string | null
}

/**
 * KAN-405 (ADR-061) — «Übernehmen», the ONE definition the Sales list's row
 * menu and the offer and contract detail overflows render, so its enabled
 * state and its reason never differ between list and detail. It is offered
 * on a deal nobody is responsible for; a deal with a seller is handed on
 * through the seller picker, never taken by a click from the list.
 * Anto's ruling 2026-10-28 (option A): an offer already sent to the
 * contact may change its seller, so every row of the queue can be taken.
 */
export function buildDealTakeOverAction(
  t: (key: string, options?: Record<string, unknown>) => string,
  deal: TakeOverTarget,
  currentUserId: string | null,
  onTakeOver: () => void
): RowMenuAction {
  const disabledReason = !OPEN_DEAL_STATUSES.has(deal.status)
    ? t('dealOwner.takeOverDisabled.closed')
    : deal.liveContractNumber != null
      ? t('dealOwner.takeOverDisabled.liveContract', { contractNumber: deal.liveContractNumber })
      : deal.ownerUserId != null && deal.ownerUserId === currentUserId
      ? t('dealOwner.takeOverDisabled.yours')
      : deal.ownerUserId != null
        ? t('dealOwner.takeOverDisabled.assigned', { owner: deal.ownerLabel ?? '—' })
        : undefined
  return {
    label: t('dealOwner.takeOver'),
    icon: <UserCheck size={16} />,
    onClick: onTakeOver,
    disabled: disabledReason !== undefined,
    disabledReason,
  }
}

/** Takes a deal over for the signed-in user from a screen that holds no
 * save queue for it (the Sales list, a sent offer), PATCHing `ownerUserId`
 * alone with If-Match. The list's row carries no version, so the entity is
 * read first — and taken only if it is still unassigned there: a colleague
 * who took it since the list loaded is said by name, never overwritten
 * (the fresh version would let the PATCH through). A screen that holds the
 * entity passes it as `known`, so its own version guards the write (a
 * stale one is a 409). A refusal is said in the UI language. */
export function useTakeOverDeal() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const takeOver = async (
    entityType: 'offer' | 'contract',
    id: string,
    known?: Pick<SalesOfferRead | SalesContractRead, 'version' | 'ownerUserId' | 'ownerLabel'>
  ) => {
    if (!user) return
    setPending(true)
    setError(null)
    try {
      const path = entityType === 'contract' ? `/sales/contracts/${id}` : `/sales/offers/${id}`
      const current = known ?? (await api.get<SalesOfferRead | SalesContractRead>(path))
      if (current.ownerUserId != null) {
        if (current.ownerUserId !== user.id) {
          setError(t('dealOwner.errors.takenMeanwhile', { owner: current.ownerLabel ?? '—' }))
        }
        await queryClient.invalidateQueries({ queryKey: ['sales-deals'] })
        return
      }
      const updated = await api.patch<SalesOfferRead | SalesContractRead>(
        path,
        { ownerUserId: user.id },
        { 'If-Match': String(current.version) }
      )
      queryClient.setQueryData([entityType === 'contract' ? 'sales-contract' : 'sales-offer', id], updated)
      await queryClient.invalidateQueries({ queryKey: ['sales-deals'] })
    } catch (err) {
      setError(apiRefusalText(t, err, 'dealOwner.errors.takeOverFailed'))
    } finally {
      setPending(false)
    }
  }

  return { takeOver, error, clearError: () => setError(null), pending, currentUserId: user?.id ?? null }
}

export interface CreateContractTarget {
  status: string
  /** The offer's live contract (KAN-408): it is the deal now. */
  liveContractNumber?: string | null
}

/**
 * KAN-921 (ADR-061) — «Vertrag erstellen» on an offer, the ONE definition the
 * sent offer's header (its primary) and the Sales list's offer row menu
 * render. PRD-Sales v2's lifecycle: «Pending Offer → Generate Contract».
 * Enabled on a sent offer without a live contract; a draft is generated and
 * reviewed first (ADR-063), a cancelled offer is closed (the API refuses it,
 * `offer_cancelled`), and an offer with a live contract names it. Hidden by
 * the caller for a role that may not write contracts (ADR-104).
 */
export function buildCreateContractFromOfferAction(
  t: (key: string, options?: Record<string, unknown>) => string,
  offer: CreateContractTarget,
  creating: boolean,
  onCreate: () => void
): RowMenuAction {
  const disabledReason = creating
    ? t('offerDetail.createContractDisabled.creating')
    : offer.status === 'cancelled'
      ? t('offerDetail.createContractDisabled.cancelled')
      : offer.status === 'draft'
        ? t('offerDetail.createContractDisabled.draft')
        : offer.liveContractNumber != null
          ? t('offerDetail.createContractDisabled.liveContract', { contractNumber: offer.liveContractNumber })
          : undefined
  return {
    label: t('offerDetail.actions.createContract'),
    icon: <FileSignature size={16} />,
    onClick: onCreate,
    disabled: disabledReason !== undefined,
    disabledReason,
  }
}

/** Creates the contract from an offer (`POST /sales/contracts {offerId}`) and
 * opens it. The API copies the offer as committed — buyer, car, price
 * build-up, trade-in — and the offer is read-only from then on (KAN-408).
 * One Idempotency-Key per offer: a retry after a lost response replays the
 * contract instead of being refused as a second one. A refusal is said in
 * the UI language; a car another contract holds names that contract (KAN-1588). */
export function useCreateContractRowMenu() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const key = useIdempotencyKey()
  const [error, setError] = useState<ReactNode>(null)
  const [pendingOfferId, setPendingOfferId] = useState<string | null>(null)

  const create = async (offerId: string) => {
    setPendingOfferId(offerId)
    setError(null)
    try {
      const body = { offerId }
      const contract = await api.post<SalesContractRead>('/sales/contracts', body, key.headers(body))
      key.renew()
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['sales-offer', offerId] }),
        queryClient.invalidateQueries({ queryKey: ['sales-deals'] }),
      ])
      navigate(`/sales/contracts/${contract.id}`)
    } catch (err) {
      setError(<ReservedCarRefusal error={err} fallbackKey="offerDetail.errors.createContractFailed" />)
    } finally {
      setPendingOfferId(null)
    }
  }

  return { create, error, clearError: () => setError(null), pendingOfferId }
}

/** KAN-928 PR-2 (FR-S-10) — PRD-Sales v2's lifecycle: «Cancelled Offer →
 * Reopen Offer · Delete Offer (soft delete)». Both are offered on a cancelled
 * offer only — the actions of that state, as «Vertrag erstellen» is the sent
 * offer's — on the Sales list's offer row, the embedded deals grid and the
 * offer's own overflow, one definition (ADR-061). Hidden for a role that may
 * not write offers (ADR-104). */
export function buildReopenOfferAction(
  t: (key: string, options?: Record<string, unknown>) => string,
  busy: boolean,
  onReopen: () => void
): RowMenuAction {
  return {
    label: t('offerDetail.actions.reopen'),
    icon: <RotateCcw size={16} />,
    onClick: onReopen,
    disabled: busy,
    disabledReason: busy ? t('offerDetail.lifecycleBusy') : undefined,
  }
}

export function buildDeleteOfferAction(
  t: (key: string, options?: Record<string, unknown>) => string,
  busy: boolean,
  onDelete: () => void
): RowMenuAction {
  return {
    label: t('offerDetail.actions.delete'),
    icon: <Trash2 size={16} />,
    onClick: onDelete,
    disabled: busy,
    disabledReason: busy ? t('offerDetail.lifecycleBusy') : undefined,
  }
}

export interface ReopenContractTarget {
  status: string
  /** When the contract was signed — the contract's `signedAt`, a deal row's
   * `contractSignedAt`; null for one never signed. */
  signedAt?: string | null
}

/**
 * KAN-928 (FR-S-10; Anto, 2026-12-11, option 1) — «Wieder öffnen» on a
 * cancelled contract, the ONE definition the contract's overflow and the
 * Sales list's contract row render (ADR-061). Only a contract cancelled
 * before signing reopens (back to pending); one signed and then cancelled
 * stays closed and says so before the click (the API refuses it,
 * `contract_signed_before_cancel`). Hidden by the caller for a role that may
 * not write contracts (ADR-104).
 */
export function buildReopenContractAction(
  t: (key: string, options?: Record<string, unknown>) => string,
  contract: ReopenContractTarget,
  busy: boolean,
  onReopen: () => void
): RowMenuAction {
  const disabledReason = busy
    ? t('contractDetail.lifecycleBusy')
    : contract.signedAt != null
      ? t('contractDetail.reopenDisabled.signed')
      : undefined
  return {
    label: t('contractDetail.actions.reopen'),
    icon: <RotateCcw size={16} />,
    onClick: onReopen,
    disabled: disabledReason !== undefined,
    disabledReason,
  }
}

type ContractVersion = Pick<SalesContractRead, 'version'>

/** «Wieder öffnen» on a contract (KAN-928). A list row carries no version,
 * so the contract is read first; a screen that holds it passes it as
 * `known`, so its own version guards the write (a stale one is a 409). One
 * Idempotency-Key per contract and version: a retry after a lost response
 * replays the reopen. A refusal is said in the UI language. */
export function useContractLifecycle(options: { onReopened?: (contract: SalesContractRead) => void } = {}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const reopenKey = useIdempotencyKey()
  const [error, setError] = useState<ReactNode>(null)
  const [pendingContractId, setPendingContractId] = useState<string | null>(null)

  const reopen = async (contractId: string, known?: ContractVersion) => {
    setPendingContractId(contractId)
    setError(null)
    try {
      const version = (known ?? (await api.get<SalesContractRead>(`/sales/contracts/${contractId}`))).version
      const path = `/sales/contracts/${contractId}/reopen`
      const reopened = await api.post<SalesContractRead>(path, undefined, {
        ...reopenKey.headers([path, version]),
        'If-Match': String(version),
      })
      reopenKey.renew()
      queryClient.setQueryData(['sales-contract', contractId], reopened)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['sales-deals'] }),
        ...(reopened.offerId ? [queryClient.invalidateQueries({ queryKey: ['sales-offer', reopened.offerId] })] : []),
      ])
      options.onReopened?.(reopened)
    } catch (err) {
      // The car went to another contract, or was deleted in stock, meanwhile (KAN-1588): said for this contract, which
      // is cancelled and takes no other car, not as at a new one.
      setError(
        err instanceof ApiError && err.details?.reason === 'vehicle_removed_from_stock' ? (
          t('contractDetail.errors.reopenCarDeleted')
        ) : (
          <ReservedCarRefusal error={err} fallbackKey="contractDetail.errors.reopenFailed" reservedKey="contractDetail.errors.reopenReserved" />
        ),
      )
    } finally {
      setPendingContractId(null)
    }
  }

  return { reopen, error, clearError: () => setError(null), pendingContractId }
}

type OfferVersion = Pick<SalesOfferRead, 'version'>

/** The question a dialog asks about an offer, by its number; a draft has none until it is generated (KAN-1695). */
function offerDialogTitle(t: TFunction, dialog: 'offerDetail.deleteDialog' | 'offerDetail.cancelDialog', offerNumber: string | null): string {
  return offerNumber ? t(`${dialog}.title`, { offerNumber }) : t(`${dialog}.titleWithoutNumber`)
}

/** «Wieder öffnen» and «Löschen» (KAN-928 PR-2). A list row carries no
 * version, so the offer is read first; a screen that holds it passes it as
 * `known`, so its own version guards the write (a stale one is a 409). The
 * delete asks first in a dialog naming the offer — `dialog` is rendered by
 * the host. A refusal is said in the UI language. `onReopened` /
 * `onDeleted` let the host move on (the detail leaves for the Sales list
 * after a delete: the offer is gone). */
export function useOfferLifecycle(options: { onReopened?: (offer: SalesOfferRead) => void; onDeleted?: (offerId: string) => void } = {}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const reopenKey = useIdempotencyKey()
  const [error, setError] = useState<string | null>(null)
  const [pendingOfferId, setPendingOfferId] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<{ offerId: string; offerNumber: string | null; known?: OfferVersion } | null>(null)

  const refreshLists = (offerId: string) =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ['sales-deals'] }),
      queryClient.invalidateQueries({ queryKey: ['sales-offers'] }),
      queryClient.invalidateQueries({ queryKey: ['sales-offer', offerId] }),
    ])

  const versionOf = async (offerId: string, known?: OfferVersion) =>
    (known ?? (await api.get<SalesOfferRead>(`/sales/offers/${offerId}`))).version

  const reopen = async (offerId: string, known?: OfferVersion) => {
    setPendingOfferId(offerId)
    setError(null)
    try {
      const version = await versionOf(offerId, known)
      const path = `/sales/offers/${offerId}/reopen`
      const reopened = await api.post<SalesOfferRead>(path, undefined, {
        ...reopenKey.headers([path, version]),
        'If-Match': String(version),
      })
      reopenKey.renew()
      queryClient.setQueryData(['sales-offer', offerId], reopened)
      await refreshLists(offerId)
      options.onReopened?.(reopened)
    } catch (err) {
      setError(apiRefusalText(t, err, 'offerDetail.errors.reopenFailed'))
    } finally {
      setPendingOfferId(null)
    }
  }

  const askDelete = (offerId: string, offerNumber: string | null, known?: OfferVersion) => {
    setError(null)
    setConfirming({ offerId, offerNumber, known })
  }

  const confirmDelete = async () => {
    if (!confirming) return
    const { offerId, known } = confirming
    setPendingOfferId(offerId)
    try {
      const version = await versionOf(offerId, known)
      await api.delete(`/sales/offers/${offerId}`, { 'If-Match': String(version) })
      setConfirming(null)
      queryClient.removeQueries({ queryKey: ['sales-offer', offerId] })
      await refreshLists(offerId)
      options.onDeleted?.(offerId)
    } catch (err) {
      setConfirming(null)
      setError(apiRefusalText(t, err, 'offerDetail.errors.deleteFailed'))
    } finally {
      setPendingOfferId(null)
    }
  }

  const dialog = confirming ? (
    <FormDialog
      opened
      destructive
      onClose={() => setConfirming(null)}
      title={offerDialogTitle(t, 'offerDetail.deleteDialog', confirming.offerNumber)}
      submitLabel={t('offerDetail.actions.delete')}
      cancelLabel={t('common.cancel')}
      submitting={pendingOfferId === confirming.offerId}
      onSubmit={() => void confirmDelete()}
    >
      <Stack gap="sm">
        <Text fz="sm">{t('offerDetail.deleteDialog.body')}</Text>
      </Stack>
    </FormDialog>
  ) : null

  return { reopen, askDelete, dialog, error, clearError: () => setError(null), pendingOfferId }
}

export interface CancelOfferTarget {
  status: string
  liveContractNumber?: string | null
}

/** Whether «Offerte stornieren» belongs on an offer at all: a draft or a sent
 * offer. A cancelled one is closed already (its actions are «Wieder öffnen»
 * and «Löschen»). The caller also hides it for a role without the
 * `sales_offers` write (ADR-104). */
export function isCancellableOffer(offer: CancelOfferTarget): boolean {
  return offer.status === 'draft' || offer.status === 'open'
}

/**
 * KAN-944 (ADR-061) — «Offerte stornieren», the ONE definition the sent
 * offer's overflow, the draft workspace's overflow and the Sales list's offer
 * row render. Disabled with its reason on an offer with a live contract: the
 * offer is read-only then (KAN-408) and the API refuses it
 * (`offer_has_contract`); the contract is cancelled instead.
 */
export function buildCancelOfferAction(
  t: (key: string, options?: Record<string, unknown>) => string,
  offer: CancelOfferTarget,
  busy: boolean,
  onCancel: () => void
): RowMenuAction {
  const disabledReason = busy
    ? t('offerDetail.lifecycleBusy')
    : offer.liveContractNumber != null
      ? t('offerDetail.cancelDisabled.liveContract', { contractNumber: offer.liveContractNumber })
      : undefined
  return {
    label: t('offerDetail.actions.cancel'),
    icon: <Ban size={16} />,
    onClick: onCancel,
    disabled: disabledReason !== undefined,
    disabledReason,
  }
}

/** «Offerte stornieren» (KAN-944): asks for the reason the API takes
 * (`POST /sales/offers/{id}/cancel {reason}`, If-Match) in a dialog naming the
 * offer — `dialog` is rendered by the host. A list row carries no version, so
 * the offer is read first; a screen that holds it passes it as `known`. One
 * Idempotency-Key per submission: a retry after a lost response replays the
 * cancellation. A refusal is said in the UI language; the reason typed stays
 * in the dialog for another try; another offer's dialog starts empty. The
 * version is read at the submit, so a save that landed meanwhile is no 409. */
export function useCancelOffer(options: { onCancelled?: (offer: SalesOfferRead) => void } = {}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const key = useIdempotencyKey()
  const [asking, setAsking] = useState<{ offerId: string; offerNumber: string | null; known?: OfferVersion } | null>(null)
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pendingOfferId, setPendingOfferId] = useState<string | null>(null)
  const missing = useMissingFields({ reason: reason.trim() ? undefined : t('offerDetail.cancelDialog.reasonMissing') })

  const askCancel = (offerId: string, offerNumber: string | null, known?: OfferVersion) => {
    setError(null)
    setReason('')
    missing.reset()
    setAsking({ offerId, offerNumber, known })
  }

  const confirmCancel = async () => {
    if (!asking || !missing.guard()) return
    const { offerId, known } = asking
    setPendingOfferId(offerId)
    setError(null)
    try {
      // The version as it stands at the submit: a screen that holds the offer (`known`) keeps it
      // current in its query, so a save that landed after the dialog opened counts; a list row
      // holds none, so the offer is read fresh (a cached copy from an earlier visit may be stale).
      const held = known ? (queryClient.getQueryData<SalesOfferRead>(['sales-offer', offerId]) ?? known) : null
      const version = (held ?? (await api.get<SalesOfferRead>(`/sales/offers/${offerId}`))).version
      const path = `/sales/offers/${offerId}/cancel`
      const body = { reason: reason.trim() }
      const cancelled = await api.post<SalesOfferRead>(path, body, {
        ...key.headers([path, body, version]),
        'If-Match': String(version),
      })
      key.renew()
      setAsking(null)
      setReason('')
      queryClient.setQueryData(['sales-offer', offerId], cancelled)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['sales-deals'] }),
        queryClient.invalidateQueries({ queryKey: ['sales-offers'] }),
      ])
      options.onCancelled?.(cancelled)
    } catch (err) {
      setError(apiRefusalText(t, err, 'offerDetail.errors.cancelFailed'))
    } finally {
      setPendingOfferId(null)
    }
  }

  const dialog = asking ? (
    <FormDialog
      opened
      destructive
      onClose={() => {
        setAsking(null)
        setReason('')
      }}
      title={offerDialogTitle(t, 'offerDetail.cancelDialog', asking.offerNumber)}
      submitLabel={t('offerDetail.actions.cancel')}
      cancelLabel={t('common.cancel')}
      submitting={pendingOfferId === asking.offerId}
      onSubmit={() => void confirmCancel()}
    >
      <Stack gap="sm">
        <Text fz="sm">{t('offerDetail.cancelDialog.body')}</Text>
        <Textarea
          label={t('offerDetail.cancelDialog.reason')}
          required
          autosize
          minRows={2}
          value={reason}
          onChange={(event) => setReason(event.currentTarget.value)}
          error={missing.error('reason')}
          data-autofocus
        />
        {error && (
          <Text fz="sm" c="red" role="alert">
            {error}
          </Text>
        )}
      </Stack>
    </FormDialog>
  ) : null

  return { askCancel, dialog, pendingOfferId }
}

/** One deal row as a row menu needs it — a Sales list row, or a row of the
 * deals grid on Contact 360 and on the stock car (KAN-953). */
export interface DealRowMenuTarget extends TakeOverTarget, CreateContractTarget {
  entityType: 'offer' | 'contract'
  status: string
  /** The offer the row is, or the offer its contract came from; null for a contract created without one. */
  offerId: string | null
  /** The contract the row is; null on an offer row. */
  contractId: string | null
  /** KAN-928: a contract row's signature (`DealRead.contractSignedAt`). */
  contractSignedAt?: string | null
}

/**
 * KAN-953 (ADR-061) — a deal row's whole menu, the ONE definition the Sales
 * list and the embedded deals grid (Contact 360, the stock car's «Offerten &
 * Verträge») render: «Öffnen», «Übernehmen», and on an offer row
 * «Vertrag erstellen» for a role that may write contracts (hidden otherwise,
 * ADR-104) — same items, order and disabled reasons on every screen.
 * «Übernehmen» writes the row's own deal, so it asks that deal's right (KAN-1649).
 */
export function buildDealRowActions(
  t: (key: string, options?: Record<string, unknown>) => string,
  row: DealRowMenuTarget,
  handlers: {
    currentUserId: string | null
    onOpen: () => void
    onTakeOver: () => void
    canCreateContract: boolean
    creatingContract: boolean
    onCreateContract: (offerId: string) => void
    /** KAN-928 PR-2 — «Wieder öffnen» / «Löschen» on a cancelled offer row,
     * for a role that may write offers. */
    canWriteOffers?: boolean
    offerLifecycleBusy?: boolean
    onReopenOffer?: (offerId: string) => void
    onDeleteOffer?: (offerId: string) => void
    /** KAN-944 — «Offerte stornieren» on a draft or sent offer row, for a role that may write offers. */
    cancellingOffer?: boolean
    onCancelOffer?: (offerId: string) => void
    /** KAN-928 — «Wieder öffnen» on a cancelled contract row, for a role that may write contracts. */
    canWriteContracts?: boolean
    contractLifecycleBusy?: boolean
    onReopenContract?: (contractId: string) => void
  }
): RowMenuGroups {
  const { offerId, contractId } = row
  const canTakeOver = (row.entityType === 'offer' ? handlers.canWriteOffers : handlers.canWriteContracts) === true
  const cancelledContract =
    handlers.canWriteContracts === true && row.entityType === 'contract' && row.status === 'cancelled' && contractId != null
  const cancelledOffer =
    handlers.canWriteOffers === true && row.entityType === 'offer' && row.status === 'cancelled' && offerId != null
  const busy = handlers.offerLifecycleBusy === true
  const cancellableOffer =
    handlers.canWriteOffers === true && row.entityType === 'offer' && isCancellableOffer(row) && offerId != null
  const destructive = [
    ...(cancellableOffer && handlers.onCancelOffer
      ? [buildCancelOfferAction(t, row, handlers.cancellingOffer === true, () => handlers.onCancelOffer?.(offerId))]
      : []),
    ...(cancelledOffer && handlers.onDeleteOffer
      ? [buildDeleteOfferAction(t, busy, () => handlers.onDeleteOffer?.(offerId))]
      : []),
  ]
  return {
    navigate: [{ label: t('salesList.rowActions.open'), icon: <ExternalLink size={16} />, onClick: handlers.onOpen }],
    edit: [
      ...(canTakeOver ? [buildDealTakeOverAction(t, row, handlers.currentUserId, handlers.onTakeOver)] : []),
      ...(cancelledOffer && handlers.onReopenOffer
        ? [buildReopenOfferAction(t, busy, () => handlers.onReopenOffer?.(offerId))]
        : []),
      ...(cancelledContract && handlers.onReopenContract
        ? [
            buildReopenContractAction(
              t,
              { status: row.status, signedAt: row.contractSignedAt },
              handlers.contractLifecycleBusy === true,
              () => handlers.onReopenContract?.(contractId)
            ),
          ]
        : []),
    ],
    // KAN-921 — an offer row's «Vertrag erstellen», the sent offer's own
    // primary (ADR-061). A contract row is the deal already; an offer with a
    // live contract shows as that contract's row.
    ...(handlers.canCreateContract && row.entityType === 'offer' && offerId
      ? {
          createFrom: [
            buildCreateContractFromOfferAction(t, row, handlers.creatingContract, () => handlers.onCreateContract(offerId)),
          ],
        }
      : {}),
    ...(destructive.length > 0 ? { destructive } : {}),
  }
}
