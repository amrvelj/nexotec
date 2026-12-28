import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Group, Stack, Text } from '@mantine/core'
import { Copy, ExternalLink, Handshake } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { DetailHeader, SalesStatusBadge, SalesTypeBadge, OverlayContent, useOverlay, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { DealOwnerSelect } from '../components/deal-workspace/DealOwnerSelect'
import { InventoryNumberLink } from '../components/deal-workspace/InventoryNumberLink'
import {
  buildCancelOfferAction,
  buildCreateContractFromOfferAction,
  buildDealTakeOverAction,
  buildDeleteOfferAction,
  buildReopenOfferAction,
  isCancellableOffer,
  useCancelOffer,
  useCreateContractRowMenu,
  useOfferLifecycle,
  useTakeOverDeal,
} from '../components/dealRowMenu'
import { useCanWrite } from '../../../auth/useCanWrite'
import { SalesDocumentsSection } from '../components/SalesDocumentsSection'
import { SalesVersionsSection } from '../components/SalesVersionsSection'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { OfferWorkspaceContent } from './OfferWorkspacePage'
import { StockDetailContent } from '../../stock'
import type { SalesOfferRead } from '../../../api/types'
import { apiRefusalText, noAnswerText } from '../../../shared/apiRefusal'
import { translatedSalesDealStatusLabel, translatedSalesEntityTypeLabel } from '../salesOptions'
import { VehicleChangedBanner } from '../components/deal-workspace/InventoryChangedBanner'
import { PageLoading } from '../../../shared/PageLoading'

/** `/sales/offers/new` — an empty draft exists before anything is chosen,
 * as in the reference prototype; it has no number until it is generated
 * (KAN-1695). This route creates it, or takes the user's own empty one
 * again (KAN-1816; POST, then redirect to the real id)
 * rather than rendering a separate "new" form. The container-based generation
 * workspace itself (Kunde/Fahrzeug/Preisaufbau/Eintauschfahrzeug/Leasing)
 * is PR-2 — this page is the minimal PR-1 shell that makes an offer
 * viewable at all.
 */
export function OfferCreateRedirectPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  // KAN-266 — the create carries the mount's key, and the mount sends it
  // once: StrictMode runs this effect twice in development, and a second
  // POST made a second empty offer (and, under the same key, would be a 409
  // while the first is in flight, leaving this page on its loader).
  const idempotency = useIdempotencyKey()
  const created = useRef<Promise<SalesOfferRead> | null>(null)
  // KAN-273 (ADR-035) — a failed create says so instead of leaving the page
  // on its loader for good. "Retry" sends the create again under the same
  // key, so a create whose response was lost replays that offer.
  // The failure itself, not its text: worded at render, so switching the UI
  // language rewords it without running the create again.
  const [failure, setFailure] = useState<{ error: unknown } | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    // KAN-1816: the user's own empty offer again, if there is one. The pages that fill theirs at once ask for a new one.
    created.current ??= api.post<SalesOfferRead>('/sales/offers', { reuseEmpty: true }, idempotency.headers())
    created.current.then(
      (offer) => {
        if (!cancelled) navigate(`/sales/offers/${offer.id}`, { replace: true })
      },
      (err: unknown) => {
        if (cancelled) return
        created.current = null
        setFailure({ error: err })
      },
    )
    return () => {
      cancelled = true
    }
  }, [navigate, idempotency, attempt])

  if (failure) {
    return (
      <Stack gap="sm" align="flex-start">
        {/* The title says what failed; the body says why. Without an answer nobody
            knows whether it did (KAN-1719): the body alone says that. */}
        <Alert color="red" role="alert" title={noAnswerText(t, failure.error) ? undefined : t('offerDetail.errors.createFailed')}>
          {apiRefusalText(t, failure.error, 'common.requestFailed')}
        </Alert>
        <Button
          onClick={() => {
            setFailure(null)
            setAttempt((n) => n + 1)
          }}
        >
          {t('common.retry')}
        </Button>
      </Stack>
    )
  }
  return <PageLoading shape="record" />
}

export function OfferDetailPage() {
  const { id } = useParams<{ id: string }>()
  if (!id) return null
  // Keyed: «Weiterfahren» (KAN-1695) opens another offer here, which starts with none of this one's state.
  return <OfferDetailContent key={id} offerId={id} />
}

export interface OfferDetailContentProps {
  offerId: string
  /** § ADR-059 — true when rendered as an Overlay rather than the real
   * `/sales/offers/:id` route. */
  embedded?: boolean
}

/** PR-1's minimal offer detail — header + business key + status only.
 * Containers (PR-2), pricing (PR-3), trade-in (PR-5), the two-step
 * generation/review flow (PR-8) all extend this same shell.
 */
export function OfferDetailContent({ offerId: id, embedded = false }: OfferDetailContentProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [copying, setCopying] = useState(false)
  const [copyError, setCopyError] = useState<string | null>(null)
  const overlay = useOverlay()
  // KAN-266 — a copy retried after a lost response replays the first copy;
  // a successful copy renews the key (this screen stays mounted when it
  // navigates to the copy).
  const copyKey = useIdempotencyKey()

  const offerQuery = useQuery({
    queryKey: ['sales-offer', id],
    queryFn: () => api.get<SalesOfferRead>(`/sales/offers/${id}`),
    enabled: Boolean(id),
  })

  // KAN-12 / PRD-Sales v2's own lifecycle table: "Pending Offer -> Generate
  // Contract · Copy Offer (new offerId, prefilled) · Cancel". KAN-921 adds
  // «Vertrag erstellen» as the primary, «Offerte kopieren» the alternative;
  // KAN-944 «Offerte stornieren» in the overflow (dealRowMenu.tsx).
  // KAN-273 (ADR-035): a failed copy says so; the retry carries its key.
  const copyOffer = async () => {
    setCopying(true)
    setCopyError(null)
    try {
      const path = `/sales/offers/${id}/copy`
      const copy = await api.post<SalesOfferRead>(path, undefined, copyKey.headers([path]))
      copyKey.renew()
      navigate(`/sales/offers/${copy.id}`)
    } catch (err) {
      setCopyError(apiRefusalText(t, err, 'offerDetail.errors.copyFailed'))
    } finally {
      setCopying(false)
    }
  }

  // KAN-405 (Anto, 2026-10-28, option A): a sent offer is read-only, but its
  // responsible seller may change — a PATCH of `ownerUserId` alone. No save
  // queue here: this shell sends nothing else.
  const queryClient = useQueryClient()
  const [ownerError, setOwnerError] = useState<string | null>(null)
  const changeOwner = async (ownerUserId: string | null) => {
    const current = offerQuery.data
    if (!current) return
    setOwnerError(null)
    try {
      const updated = await api.patch<SalesOfferRead>(`/sales/offers/${id}`, { ownerUserId }, { 'If-Match': String(current.version) })
      queryClient.setQueryData(['sales-offer', id], updated)
      void queryClient.invalidateQueries({ queryKey: ['sales-deals'] })
    } catch (err) {
      setOwnerError(apiRefusalText(t, err, 'dealOwner.errors.saveFailed'))
      void offerQuery.refetch()
      throw err
    }
  }
  const takeOver = useTakeOverDeal()
  // KAN-921 — «Vertrag erstellen», hidden for a role that may not write
  // contracts (ADR-104), the same action as the Sales list's row menu.
  const canCreateContract = useCanWrite('sales_contracts')
  const contractFromOffer = useCreateContractRowMenu()
  // KAN-928 PR-2 (FR-S-10) — a cancelled offer's «Wieder öffnen» / «Löschen»,
  // the same actions as its row in the Sales list. After a delete the offer is
  // gone (every read is a 404), so the screen leaves for the Sales list.
  const canWriteOffers = useCanWrite('sales_offers')
  const offerLifecycle = useOfferLifecycle({
    onDeleted: () => {
      if (embedded) overlay.pop()
      else navigate('/sales')
    },
  })

  // KAN-944 — «Offerte stornieren», the same action as the Sales list's offer row.
  const offerCancel = useCancelOffer()

  // While a draft, the workspace below sets the breadcrumb; once the offer leaves draft in place
  // (KAN-944: a draft cancelled from its overflow), this page's own is set again.
  const workspaceShown = !embedded && offerQuery.data?.status === 'draft'
  useSetBreadcrumb(embedded || workspaceShown ? null : [{ label: t('shell.nav.sales'), href: '/sales' }, offerQuery.data?.offerNumber ?? t('offerDetail.breadcrumbFallback')])

  if (offerQuery.isLoading) return <PageLoading shape="record" />
  if (offerQuery.isError || !offerQuery.data) {
    return (
      <Alert color="red" title={t('offerDetail.errors.failedToLoad')}>
        {apiRefusalText(t, offerQuery.error, 'offerDetail.errors.somethingWentWrong')}
      </Alert>
    )
  }

  const offer = offerQuery.data
  // While a draft, the container workspace (PR-2) IS the detail screen —
  // there is nothing else to show yet. Once it leaves draft (PR-6), this
  // minimal header shell takes over; PR-8's two-step generation/review
  // extends it further.
  if (offer.status === 'draft' && !embedded) {
    return <OfferWorkspaceContent offerId={id} />
  }

  // KAN-944 (ADR-104): a write the role may not make is hidden, the copy too.
  const copyAction = canWriteOffers
    ? {
        label: t('offerDetail.actions.copy'),
        icon: <Copy size={16} />,
        onClick: () => void copyOffer(),
        disabled: copying,
      }
    : undefined
  const liveContractId = offer.liveContractId ?? null
  const cancelAction =
    canWriteOffers && isCancellableOffer(offer)
      ? buildCancelOfferAction(t, offer, offerCancel.pendingOfferId === id, () => offerCancel.askCancel(id, offer.offerNumber, offer))
      : null
  const createContractAction = canCreateContract
    ? buildCreateContractFromOfferAction(t, offer, contractFromOffer.pendingOfferId === id, () => void contractFromOffer.create(id))
    : null
  const cancelledOffer = canWriteOffers && offer.status === 'cancelled'
  const lifecycleBusy = offerLifecycle.pendingOfferId === id
  const reopenAction = cancelledOffer ? buildReopenOfferAction(t, lifecycleBusy, () => void offerLifecycle.reopen(id, offer)) : null
  const deleteAction = cancelledOffer
    ? buildDeleteOfferAction(t, lifecycleBusy, () => offerLifecycle.askDelete(id, offer.offerNumber, offer))
    : null
  // KAN-944 — the header's one primary and one alternative (ADR-061) follow the
  // offer's state: with a live contract «Vertrag öffnen» (the contract is the
  // deal now, KAN-408); a cancelled offer's useful action is «Offerte kopieren»;
  // a sent one's «Vertrag erstellen», the copy beside it. Everything stays in
  // the overflow, disabled with its reason where the state says no.
  const destructive = [...(cancelAction ? [cancelAction] : []), ...(deleteAction ? [deleteAction] : [])]

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<Handshake size={24} />}
        title={offer.vehicleLabel ?? t('offerDetail.untitled')}
        businessKey={offer.offerNumber ?? t('salesEnums.withoutNumber')}
        badges={
          <>
            {/* KAN-1002: the offer says what it is and its state («Offen»,
                «Storniert»), as the contract detail's header does. */}
            <SalesTypeBadge entityType="offer" label={translatedSalesEntityTypeLabel(t, 'offer')} />
            <SalesStatusBadge status={offer.status} label={translatedSalesDealStatusLabel(t, offer.status)} />
            {/* KAN-570: the stock car's number beside the car (the title), the
                stock detail opened as an overlay (ADR-059). */}
            {offer.stockItemId && offer.stockItemLabel && (
              <InventoryNumberLink
                stockNumber={offer.stockItemLabel}
                onOpen={
                  offer.vehicleRemovedFromStockAt
                    ? undefined
                    : () =>
                        overlay.push({
                          key: `stock-overlay-${offer.stockItemId}`,
                          content: <OverlayContent><StockDetailContent stockItemId={offer.stockItemId as string} embedded /></OverlayContent>,
                        })
                }
              />
            )}
          </>
        }
        primaryAction={
          liveContractId
            ? {
                label: t('offerDetail.actions.openContract'),
                icon: <ExternalLink size={16} />,
                onClick: () => navigate(`/sales/contracts/${liveContractId}`),
              }
            : offer.status !== 'cancelled' && createContractAction
              ? { ...createContractAction, onClick: () => void contractFromOffer.create(id) }
              : copyAction
                ? { ...copyAction, onClick: () => void copyOffer() }
                : undefined
        }
        alternativeAction={liveContractId || (offer.status !== 'cancelled' && createContractAction) ? copyAction : undefined}
        overflowActions={{
          edit: [
            ...(canWriteOffers
              ? [buildDealTakeOverAction(t, { entityType: 'offer', ...offer }, takeOver.currentUserId, () => void takeOver.takeOver('offer', id, offer))]
              : []),
            ...(reopenAction ? [reopenAction] : []),
          ],
          ...(createContractAction ? { createFrom: [createContractAction] } : {}),
          ...(destructive.length > 0 ? { destructive } : {}),
        }}
      />

      {/* KAN-944 — the way to the contract, as the draft workspace has it. */}
      {offer.liveContractNumber != null && (
        <Alert color="gray" data-testid="offer-detail-live-contract">
          <Group justify="space-between" wrap="nowrap">
            <Text size="sm">{t('offerDetail.liveContractBanner', { contractNumber: offer.liveContractNumber })}</Text>
            {liveContractId && (
              <Button size="xs" variant="light" onClick={() => navigate(`/sales/contracts/${liveContractId}`)}>
                {t('offerDetail.actions.openContract')}
              </Button>
            )}
          </Group>
        </Alert>
      )}
      {offerCancel.dialog}

      {offerLifecycle.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={offerLifecycle.clearError}>
          {offerLifecycle.error}
        </Alert>
      )}
      {offerLifecycle.dialog}

      {contractFromOffer.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={contractFromOffer.clearError}>
          {contractFromOffer.error}
        </Alert>
      )}

      {takeOver.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={takeOver.clearError}>
          {takeOver.error}
        </Alert>
      )}
      {ownerError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setOwnerError(null)}>
          {ownerError}
        </Alert>
      )}
      {/* KAN-553 (ADR-115): a sent offer says it, without actions. */}
      {offer.status === 'open' && (
        <VehicleChangedBanner
          ownerType="offer"
          vehicleRemovedAt={offer.vehicleRemovedFromStockAt}
          vehicleChangedAt={offer.vehicleChangedAt}
          vehicleChangedFields={offer.vehicleChangedFields}
        />
      )}
      {offer.status === 'open' && (
        <DealOwnerSelect
          deal={offer}
          onChange={changeOwner}
          // KAN-492: the live contract carries the seller (KAN-408); disabled
          // before the click. Disabled is disabled — no reason line under a
          // field (Anto, 2026-10-29); «Übernehmen» names the contract.
          disabled={offer.liveContractNumber != null}
          canWrite={canWriteOffers}
        />
      )}

      {copyError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setCopyError(null)}>
          {copyError}
        </Alert>
      )}

      <SalesDocumentsSection
        ownerType="offer"
        ownerId={id}
        liveContractNumber={offer.liveContractNumber}
        offerCancelled={offer.status === 'cancelled'}
      />
      <SalesVersionsSection ownerType="offer" ownerId={id} current={offer} />
    </div>
  )
}
