import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ExternalLink, FileSignature, UserCheck } from 'lucide-react'
import type { RowMenuAction, RowMenuGroups } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { useAuth } from '../../../auth/AuthContext'
import type { SalesContractRead, SalesOfferRead } from '../../../api/types'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { useIdempotencyKey } from '../../../hooks/useIdempotencyKey'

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
 * the UI language. */
export function useCreateContractRowMenu() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const key = useIdempotencyKey()
  const [error, setError] = useState<string | null>(null)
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
        queryClient.invalidateQueries({ queryKey: ['sales-deals-counts'] }),
      ])
      navigate(`/sales/contracts/${contract.id}`)
    } catch (err) {
      setError(apiRefusalText(t, err, 'offerDetail.errors.createContractFailed'))
    } finally {
      setPendingOfferId(null)
    }
  }

  return { create, error, clearError: () => setError(null), pendingOfferId }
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
}

/**
 * KAN-953 (ADR-061) — a deal row's whole menu, the ONE definition the Sales
 * list and the embedded deals grid (Contact 360, the stock car's «Offerten &
 * Verträge») render: «Öffnen», «Übernehmen», and on an offer row
 * «Vertrag erstellen» for a role that may write contracts (hidden otherwise,
 * ADR-104) — same items, order and disabled reasons on every screen.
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
  }
): RowMenuGroups {
  const { offerId } = row
  return {
    navigate: [{ label: t('salesList.rowActions.open'), icon: <ExternalLink size={16} />, onClick: handlers.onOpen }],
    edit: [buildDealTakeOverAction(t, row, handlers.currentUserId, handlers.onTakeOver)],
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
  }
}
