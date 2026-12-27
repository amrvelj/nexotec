import { useEffect, useState, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Alert, Anchor, Button, Grid, Group, List, Loader, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Ban, CircleAlert, KeyRound, OctagonX, ReceiptText, Undo2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, FormDialog, PageTitle, StickyActionFooter, useSetBreadcrumb, type ProcessMainAction } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import type { BillingFindingRead, BillingRead, ServiceOrderRead } from '../../../api/types'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { useDiscardQuestion } from '../../../shared/useDiscardQuestion'
import { PageLoading } from '../../../shared/PageLoading'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { formatCurrencyChf, formatKilometres } from '../../../shared/format'
import { OrderNotReadAgain } from '../components/OrderNotReadAgain'
import { OrderStateBadge } from '../components/OrderStateBadge'
import { WorkshopStatusBadge } from '../components/WorkshopStatusBadge'
import { ClosingTotals } from '../components/order-closing/ClosingTotals'
import { InvoiceToCard } from '../components/order-closing/InvoiceToCard'
import { PackageVersions } from '../components/order-closing/PackageVersions'
import { QualityCheckCard } from '../components/order-closing/QualityCheckCard'
import { QualityCheckList } from '../components/order-closing/QualityCheckList'
import { TakeBackReady } from '../components/order-closing/TakeBackReady'
import { TimesCard, type TypedTimes } from '../components/order-closing/TimesCard'
import { NO_CHECK, type CheckDraft } from '../components/order-closing/checkDraft'
import { checkIsOpen, openPoints, orderStops, otherWarnings, type ClosingPart } from '../components/order-closing/openPoints'
import { useOrderBilling } from '../components/order-closing/useOrderBilling'
import { HandoverDialog } from '../components/order-detail/HandoverDialog'
import { RefusalAlert } from '../components/order-detail/RefusalAlert'
import { WorkTimeTab } from '../components/order-detail/WorkTimeTab'
import { carNameBesidePlate } from '../carName'
import { OrderTurnsContext, usePageTurns } from '../orderTurns'
import { clockDateTime } from '../phone/workshopTime'
import { carIsHere } from '../serviceOrderDueStep'
import { OPEN_STATES, decimal, serviceOrderHref } from '../serviceOrderOptions'

/** The server's findings in words (KAN-816): what holds «Rechnungsbereit», or what is only a hint. */
function Findings({ kind, findings, onToOrder }: { kind: 'stops' | 'warnings'; findings: BillingFindingRead[]; onToOrder?: () => void }) {
  const { t } = useTranslation()
  if (findings.length === 0) return null
  const stop = kind === 'stops'
  return (
    <Alert
      color={stop ? 'red' : 'yellow'}
      icon={stop ? <OctagonX size={18} /> : <CircleAlert size={18} />}
      title={t(`serviceOrderBilling.${kind}.title`)}
      data-testid={`billing-${kind}`}
      {...(stop ? { 'data-closing-part': 'order', tabIndex: -1 } : {})}
    >
      {/* The bullet stands outside the line: inside it, a point that wraps is wider than the box by the bullet. */}
      <List size="sm" spacing={2} pl="md" style={{ listStylePosition: 'outside' }}>
        {findings.map((finding) => (
          <List.Item key={finding.reason} data-testid={`billing-${kind}-${finding.reason}`}>
            {t(`serviceOrderBilling.reasons.${finding.reason}`)}
          </List.Item>
        ))}
      </List>
      {onToOrder && (
        <Anchor component="button" type="button" size="sm" fw={600} mt="xs" onClick={onToOrder}>
          {t('serviceOrderClosing.doInOrder')}
        </Anchor>
      )}
    </Alert>
  )
}

/** Brings a part of the page into view and gives it the focus. */
function goToPart(part: ClosingPart) {
  const element = document.querySelector<HTMLElement>(`[data-closing-part="${part}"]`)
  element?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
  element?.focus({ preventScroll: true })
}

/** The refusal of «Rechnungsbereit» that names the open stops (check 35, `billing.py`). */
function namesTheStops(error: unknown): boolean {
  return error instanceof ApiError && error.details?.reason === 'service_order_not_ready_for_billing'
}

/** Later than a closed dialog gives the focus back to the button that opened it (Mantine: 10 ms). */
const FOCUS_IS_BACK_MS = 50

function Closing({
  order,
  notReadAgain,
  onOrder,
  reloadOrder,
}: {
  order: ServiceOrderRead
  /** Said when the order could not be read again. */
  notReadAgain: ReactNode
  onOrder: (order: ServiceOrderRead) => void
  reloadOrder: () => Promise<unknown>
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const navigate = useNavigate()
  const canWrite = useCanWrite('service_orders')
  const idempotency = useIdempotencyKey()
  const review = useOrderBilling(order, reloadOrder)
  const [typed, setTyped] = useState<TypedTimes>({})
  const [check, setCheck] = useState<CheckDraft>(NO_CHECK)
  const [takeBackReason, setTakeBackReason] = useState('')
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [handoverOpen, setHandoverOpen] = useState(false)

  const billing = review.billing
  const pkg = billing?.package ?? null
  const open = OPEN_STATES.has(order.state)
  const checkTouched = check.result !== null || check.note.trim() !== '' || check.selfCheckReason.trim() !== ''
  const typing = Object.entries(typed).filter(([, draft]) => draft.minutes !== '')
  const discard = useDiscardQuestion(typing.length > 0 || checkTouched || takeBackReason.trim() !== '')
  const toOrder = (tab?: string) => discard.leave(() => navigate(tab ? `${serviceOrderHref(order.id)}?tab=${tab}` : serviceOrderHref(order.id)))

  const confirm = async () => {
    const path = `/service-orders/${order.id}/ready-for-billing`
    const done = await review.write('ready', (version) =>
      api.post<BillingRead>(path, {}, { 'If-Match': String(version), ...idempotency.headers([path, version]) }),
    )
    if (done) idempotency.renew()
    setConfirmOpen(false)
  }

  const points = billing && open ? openPoints(t, order, billing, { typed: new Set(Object.keys(typed)), check: checkTouched }) : []
  const words = points.map((point) => point.words).join(', ')

  // KAN-1333: refused for the open stops, the page lists them itself (`write` has read the review again),
  // so no second red box says so: the user is taken to the first one, and with that the refusal is dealt
  // with — kept, it would come up as a red box once the last point is settled. Nothing open any more on
  // the fresh read: the refusal is said, never silence.
  const readyError = review.errorAt('ready')
  const heldBy = namesTheStops(readyError) ? points[0]?.part : undefined
  const { clearError } = review
  useEffect(() => {
    if (heldBy === undefined || confirmOpen) return
    const timer = window.setTimeout(() => {
      goToPart(heldBy)
      clearError()
    }, FOCUS_IS_BACK_MS)
    return () => window.clearTimeout(timer)
  }, [heldBy, confirmOpen, clearError])
  let mainAction: ProcessMainAction | undefined
  if (canWrite && billing && open) {
    mainAction = {
      label: t('serviceOrderBilling.confirm.button'),
      notReady:
        points.length > 0
          ? { words: t('serviceOrderClosing.bar.open', { points: words }), pressedWords: t('serviceOrderClosing.bar.missing', { points: words }) }
          : null,
      readyWords: t('serviceOrderClosing.bar.ready'),
      loading: review.pending,
      onClick: () => setConfirmOpen(true),
      // Pressed too early: to the first open point, and the review is asked again — what is open may
      // have been settled elsewhere (a technician who has just finished).
      onNotReady: () => {
        goToPart(points[0].part)
        void review.reload()
      },
    }
  } else if (canWrite && order.state === 'ready_for_billing' && carIsHere(order)) {
    // D12, today's handover: the server's gate waits for every order of the car's stay (check 39).
    mainAction = { label: t('serviceOrder.handover.title'), notReady: null, loading: review.pending, onClick: () => setHandoverOpen(true), onNotReady: () => {} }
  }

  const { stay } = order
  const versions = billing?.packageVersions ?? []
  const lastVersion = versions.at(-1)
  // The plate first, and once: the workshop's name for a car leads with it (ADR-242, KAN-942), one stored before may not yet.
  const car = [order.vehiclePlate, carNameBesidePlate(order.vehicleLabel, order.vehiclePlate)].filter(Boolean).join(' · ')

  const page = (
    // ADR-378: the page is a column filling the window, so the process bar sits at its bottom.
    <Stack gap="lg" style={{ minHeight: '100%' }}>
      <Group justify="space-between" align="flex-start" data-testid="closing-header">
        <Stack gap={4}>
          <PageTitle>{t('serviceOrderClosing.heading', { car })}</PageTitle>
          <Group gap="sm">
            <Text c="dimmed">
              {order.contact.label} · {order.orderNumber}
            </Text>
            <OrderStateBadge state={order.state} />
            {order.workshopStatus && <WorkshopStatusBadge status={order.workshopStatus} />}
            {order.qualityCheckFailed && <Badge tone="destructive">{t('serviceOrders.qualityCheck.failed')}</Badge>}
          </Group>
        </Stack>
        <Anchor component="button" type="button" fw={600} onClick={() => toOrder()}>
          {t('serviceOrderClosing.backToOrder')}
        </Anchor>
      </Group>

      {notReadAgain}

      {order.state === 'cancelled' && (
        <Alert color="red" icon={<Ban size={18} />} title={t('serviceOrder.cancel.bannerTitle')} data-testid="cancellation">
          {t('serviceOrder.actions.frozen')}
        </Alert>
      )}

      {review.loadError !== null && (
        <RefusalAlert error={review.loadError} fallbackKey="serviceOrderBilling.loadError" onReload={() => void review.reload()} />
      )}
      {/* KAN-1365: while the billing loads, the page says so, never an empty one. */}
      {!billing && review.loadError === null && <Loader size="sm" />}

      {billing && (
        <Grid gutter="lg" data-testid="order-closing">
          <Grid.Col span={{ base: 12, lg: 8 }}>
            <Stack gap="lg">
              {open && (
                <>
                  {lastVersion?.takenBack && (
                    <Alert color="yellow" icon={<Undo2 size={18} />} data-testid="billing-taken-back">
                      {t('serviceOrderClosing.ready.takenBack', {
                        reason: lastVersion.takenBack.reason,
                        version: lastVersion.version,
                        next: lastVersion.version + 1,
                      })}
                    </Alert>
                  )}
                  {orderStops(billing).length === 0 ? (
                    <Text c="dimmed">{t('serviceOrderClosing.intro')}</Text>
                  ) : (
                    <Findings kind="stops" findings={orderStops(billing)} onToOrder={() => toOrder()} />
                  )}
                  <TimesCard number={1} orderId={order.id} billing={{ ...review, billing }} editable={canWrite} typed={typed} onTyped={setTyped} />
                  {/* Below the times: a warning can come with the choice pressed (the cost ceiling), and above them it
                      would push the row away under the pointer. */}
                  <Findings kind="warnings" findings={otherWarnings(billing)} />
                  {/* The order's own list of clocks, so a forgotten clock-out is corrected here too (Anto, 24.12.2026). */}
                  <WorkTimeTab order={order} canWrite={canWrite} frozen={false} onOrder={onOrder} onReload={() => void review.reload()} />
                  <QualityCheckCard
                    number={2}
                    order={order}
                    open={checkIsOpen(billing)}
                    canWrite={canWrite}
                    draft={check}
                    onDraft={setCheck}
                    onSaved={onOrder}
                    onReload={() => void review.reload()}
                    onToOrder={() => toOrder('work')}
                  />
                  <InvoiceToCard number={3} order={order} billing={billing} onChangeInOrder={canWrite ? () => toOrder('overview') : undefined} />
                </>
              )}
              {pkg && (
                <Alert color="green" icon={<ReceiptText size={18} />} title={t('serviceOrderBilling.ready.title')} data-testid="billing-ready">
                  {t('serviceOrderClosing.ready.saved', {
                    version: pkg.version,
                    when: clockDateTime(pkg.madeAt, locale),
                    by: versions.find((version) => version.packageId === pkg.packageId)?.madeByLabel ?? '—',
                  })}
                </Alert>
              )}
              {pkg && canWrite && (
                <TakeBackReady orderId={order.id} version={pkg.version} billing={review} reason={takeBackReason} onReason={setTakeBackReason} />
              )}
              {!open && stay?.departedAt && stay.departureKind === 'handover' && (
                <Alert color="green" icon={<KeyRound size={18} />} data-testid="closing-handed-over">
                  {[
                    t('serviceOrderClosing.ready.handedOver', { name: stay.takenByName ?? '—' }),
                    clockDateTime(stay.departedAt, locale),
                    stay.departureMileage != null ? formatKilometres(stay.departureMileage) : null,
                  ]
                    .filter(Boolean)
                    .join(', ')}
                </Alert>
              )}
              {/* Check 34: a fail stays readable after a later pass, also once nothing is left to check. */}
              {!open && (order.qualityChecks ?? []).length > 0 && (
                <Stack gap={0}>
                  <Text fw={600}>{t('serviceOrder.qualityCheck.title')}</Text>
                  <QualityCheckList checks={order.qualityChecks ?? []} />
                </Stack>
              )}
              {versions.length > 0 && <PackageVersions versions={versions} />}
            </Stack>
          </Grid.Col>
          <Grid.Col span={{ base: 12, lg: 4 }}>
            <ClosingTotals billing={billing} payer={pkg?.invoiceRecipientLabel ?? order.invoiceRecipient.label} />
          </Grid.Col>
        </Grid>
      )}

      {readyError !== null && heldBy === undefined && review.busy !== 'ready' && (
        <RefusalAlert error={readyError} fallbackKey="serviceOrder.saveError" onReload={() => void review.reload()} onDismiss={review.clearError} />
      )}

      <StickyActionFooter
        exitAction={
          <Button variant="subtle" onClick={() => toOrder()}>
            {t('serviceOrderClosing.backToOrder')}
          </Button>
        }
        mainAction={mainAction}
      />

      {discard.question}
      <FormDialog
        opened={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title={t('serviceOrderBilling.confirm.title')}
        onSubmit={() => void confirm()}
        submitLabel={t('serviceOrderBilling.confirm.submit')}
        cancelLabel={t('common.cancel')}
        submitting={review.busy === 'ready'}
        submitDisabled={review.pending}
      >
        <Stack gap="sm">
          <Text size="sm">
            {t('serviceOrderBilling.confirm.body', { total: billing?.totals ? formatCurrencyChf(decimal(billing.totals.roundedTotal)) : '—' })}
          </Text>
          <Findings kind="warnings" findings={billing?.warnings ?? []} />
        </Stack>
      </FormDialog>
      {canWrite && (
        <HandoverDialog
          opened={handoverOpen && order.state === 'ready_for_billing' && carIsHere(order)}
          order={order}
          onClose={() => setHandoverOpen(false)}
          onSaved={(updated) => {
            onOrder(updated)
            setHandoverOpen(false)
          }}
          onReload={() => void review.reload()}
        />
      )}
    </Stack>
  )
  // KAN-1686: the page's changes take turns, those of its cards and dialogs too.
  return <OrderTurnsContext.Provider value={review}>{page}</OrderTurnsContext.Provider>
}

/**
 * KAN-1266 (ADR-378, ADR-380 (9)) — «Abschluss», the workshop order's page for what is left once the
 * work is done: a process that ends in «Rechnungsbereit» (D11, KAN-816) and then hands the car over
 * (D12, KAN-817). Its points in their order: the time to bill, with the order's list of clocks below
 * it; the quality check (D10, KAN-815); «Rechnung an», only shown. Beside them the total per payer.
 *
 * What is open is the server's one review (`GET …/billing`), said on the cards and in the process
 * bar; what only the order can settle (the VIN, an answer, the work) stands on top with the way
 * there. Pressed too early, «Rechnungsbereit» says what is missing and goes to it, and so it does when
 * the server refuses it for a stop that came up since (KAN-1333: one red box, never two). It asks once,
 * naming the warnings. Afterwards the page shows the package, «Rechnungsbereit zurücknehmen»
 * (KAN-964) and the handover. A role that may not write reads the page without its actions (ADR-104).
 */
export function ServiceOrderClosingPage() {
  const { id = '' } = useParams<{ id: string }>()
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const orderQuery = useQuery({
    queryKey: ['service-order', id],
    queryFn: () => api.get<ServiceOrderRead>(`/service-orders/${id}`),
    enabled: id !== '',
    // As its billing: somebody may have worked on the order since the page before this one read it.
    refetchOnMount: 'always',
  })
  const order = orderQuery.data
  const turns = usePageTurns(orderQuery)
  const { reload, underWay } = turns

  useSetBreadcrumb([
    { label: t('shell.nav.orders'), href: '/aftersales' },
    { label: order?.orderNumber ?? t('serviceOrder.breadcrumbFallback'), href: serviceOrderHref(id) },
    t('serviceOrderClosing.title'),
  ])

  if (orderQuery.isLoading) return <PageLoading shape="record" />
  if (!order) {
    return (
      <Alert color="red" title={orderQuery.error instanceof ApiError && orderQuery.error.status === 403 ? t('serviceOrders.forbidden') : t('serviceOrder.loadError')}>
        {apiRefusalText(t, orderQuery.error, 'serviceOrder.loadError')}
      </Alert>
    )
  }
  return (
    <OrderTurnsContext.Provider value={turns}>
      <Closing
        key={order.id}
        order={order}
        notReadAgain={orderQuery.isError && <OrderNotReadAgain loading={underWay} onReload={() => void reload()} />}
        onOrder={(updated) => {
          // As on the order's page: an answer made before the order on screen is not shown over it.
          queryClient.setQueryData<ServiceOrderRead>(['service-order', id], (shown) => (shown && updated.version < shown.version ? shown : updated))
          void queryClient.invalidateQueries({ queryKey: ['service-orders'] })
          void queryClient.invalidateQueries({ queryKey: ['planner'] })
        }}
        reloadOrder={reload}
      />
    </OrderTurnsContext.Provider>
  )
}
