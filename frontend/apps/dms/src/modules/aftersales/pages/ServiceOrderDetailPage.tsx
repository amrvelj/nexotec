import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Alert, Button, Loader, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Ban, CalendarCheck, Car, CarFront, KeyRound, Plus, ReceiptText, ShieldCheck, UserCheck, Wrench } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, DetailHeader, DetailTabs, useSetBreadcrumb, type DetailHeaderAction } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import type { ServiceOrderJobCreate, ServiceOrderJobRead, ServiceOrderRead, StayPaymentRead } from '../../../api/types'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useIdempotencyKey } from '../../../hooks/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { clockDateTime } from '../phone/workshopTime'
import { CancelServiceOrderDialog } from '../components/CancelServiceOrderDialog'
import { jobTitle } from '../jobTitle'
import { AnswerDialog } from '../components/order-detail/AnswerDialog'
import { AppointmentDialog, type AppointmentKind } from '../components/order-detail/AppointmentDialog'
import { ArrivalDialog } from '../components/order-detail/ArrivalDialog'
import { BookWorkDialog } from '../components/order-detail/BookWorkDialog'
import { CarLeavesDialog } from '../components/order-detail/CarLeavesDialog'
import { HandoverDialog } from '../components/order-detail/HandoverDialog'
import { PaymentCorrectionDialog } from '../components/order-detail/HandoverPayment'
import { BillingTab } from '../components/order-detail/BillingTab'
import { HistoryTab } from '../components/order-detail/HistoryTab'
import { NoShowDialog } from '../components/order-detail/NoShowDialog'
import { OrderAdvisorSelect } from '../components/order-detail/OrderAdvisorSelect'
import { OrderTopFacts } from '../components/order-detail/OrderTopFacts'
import { JobNameDialog } from '../components/order-detail/OrderDialogs'
import { OverviewTab } from '../components/order-detail/OverviewTab'
import { PartsTab, partLines } from '../components/order-detail/PartsTab'
import { PlanningTab } from '../components/order-detail/PlanningTab'
import { PositionsTab } from '../components/order-detail/PositionsTab'
import { ReceptionTab } from '../components/order-detail/ReceptionTab'
import { QualityCheckDialog, WorkTab } from '../components/order-detail/WorkTab'
import { WorkTimeTab } from '../components/order-detail/WorkTimeTab'
import { OrderStateBadge } from '../components/OrderStateBadge'
import { WorkshopStatusBadge } from '../components/WorkshopStatusBadge'
import { buildServiceOrderRowMenu } from '../components/serviceOrderRowMenu'
import { OPEN_STATES } from '../serviceOrderOptions'
import { carIsHere, checkWaitsForWork, dueStep, type DueStep } from '../serviceOrderDueStep'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'

type Tab = 'positions' | 'parts' | 'overview' | 'planning' | 'reception' | 'work' | 'billing' | 'history'
const TABS: Tab[] = ['positions', 'parts', 'overview', 'planning', 'reception', 'work', 'billing', 'history']

/**
 * KAN-812 (criterion 3, check 20; «the advisor is told»): what a change of the order released
 * in the planner and what it kept because it had begun — read from the order before and after,
 * both the server's.
 */
function releasedByChange(before: ServiceOrderRead, after: ServiceOrderRead): { released: number; kept: number } | null {
  const all = (order: ServiceOrderRead) => [...order.planning.jobs.flatMap((j) => j.bookings), ...(order.planning.detachedBookings ?? [])]
  const statusAfter = new Map(all(after).map((b) => [b.bookingId, b.status]))
  const bookedBefore = all(before).filter((b) => b.status === 'booked')
  // Released: what the server now shows released (a booking it no longer shows is not counted).
  const released = bookedBefore.filter((b) => statusAfter.get(b.bookingId) === 'released').length
  // Kept: the work of a job this change declined, deleted or stopped that stays booked — it had begun.
  const jobsAfter = new Map(after.jobs.map((j) => [j.id, j]))
  const ended = new Set(
    before.jobs
      .filter((j) => {
        const now = jobsAfter.get(j.id)
        return !now || (now.answerState === 'declined' && j.answerState !== 'declined') || (now.stopped && !j.stopped)
      })
      .map((j) => j.id),
  )
  const kept = bookedBefore.filter((b) => b.jobId && ended.has(b.jobId) && statusAfter.get(b.bookingId) === 'booked').length
  return released + kept > 0 ? { released, kept } : null
}

/**
 * D3 — the workshop order (KAN-810 criterion 6): the kit's DetailHeader
 * («<vehicle> · <ordering party>», the number, the state, the workshop status
 * worked out by the server, KAN-813), one primary — the step that is due (KAN-1173,
 * `dueStep`): «Antwort erfassen» (D8, KAN-811) while a group waits for one, «Gruppe
 * hinzufügen» while no group can take an answer (KAN-950), «Fahrzeug ist da» before the car is
 * here, «Qualitätskontrolle» (D10) when a check is due — disabled with its reason while the work
 * still runs and a position needs it (KAN-1258) —, «Rechnungsbereit» (D11, on the tab
 * «Verrechnung»), then «Fahrzeug übergeben» (D12) —
 * one alternative, «Fahrzeug ist da» (D14, KAN-813; «Antwort erfassen» while the arrival is the primary,
 * none once the handover is; neither once the car was handed over, KAN-1333), and the
 * overflow carrying the order's row menu (ADR-061; «Antwort erfassen»,
 * «Fahrzeug ist da», «Auftrag stornieren»). «Gruppe hinzufügen» sits on the
 * positions tab, as the design draws it; «Position» on each job.
 * `?dialog=answer` opens D8, `?dialog=arrival` D14 and `?dialog=no-show` D16 (the list's row menu).
 * Tabs: Positionen, Teile (D17, KAN-964 PR-5), Übersicht, Planung (PL3, KAN-812), Annahme, Arbeit & Zeit (D10, KAN-815), Verrechnung
 * (D11 «Rechnungsbereit», KAN-816), Verlauf
 * (the tab is in the URL). KAN-815, KAN-891: the header carries «Kontrolle nicht bestanden» (a failed check still open).
 * KAN-866: the responsible advisor under the header, changed in place (If-Match).
 * KAN-812: the header carries «Nicht erschienen», «Verspätet», «Abholung gefährdet» and «Abholung
 * überfällig» as the server works them out; the overflow «Einplanen» and «Nicht erschienen»; a
 * change that released bookings in the planner says so (check 20).
 * «Arbeit ohne Antwort» is the server's, worked out (section 3.9). Every change is sent with the order's version (If-Match) and
 * answers the order as it is now; a stale version offers «Neu laden». An
 * action the role may not write is hidden (ADR-104); one the order's state
 * forbids is disabled with its reason. The rules are the server's.
 */
export function ServiceOrderDetailPage() {
  const { id = '' } = useParams<{ id: string }>()
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('service_orders')
  const idempotency = useIdempotencyKey()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const tabParam = searchParams.get('tab') as Tab | null
  const tab: Tab = tabParam && TABS.includes(tabParam) ? tabParam : 'positions'
  const [addJobOpen, setAddJobOpen] = useState(false)
  const [cancelOpen, setCancelOpen] = useState(false)
  const [appointmentKind, setAppointmentKind] = useState<AppointmentKind | null>(null)
  const [bookJob, setBookJob] = useState<ServiceOrderJobRead | null>(null)
  const [correctedPayment, setCorrectedPayment] = useState<StayPaymentRead | null>(null)
  const [checkOpen, setCheckOpen] = useState(false)
  // KAN-1173: the header's «Rechnungsbereit» asks the tab «Verrechnung» to run its button; the tab
  // ends the ask once it ran it, so a later visit to the tab runs nothing.
  const [readyAsked, setReadyAsked] = useState(false)
  // An ask not yet run ends once the URL's tab is not «Verrechnung» (a tab click, back or forward),
  // so a later visit presses nothing by itself. Keyed on the URL, not on the tab's unmount, which
  // StrictMode's double mount would run too.
  useEffect(() => {
    if (tab !== 'billing') setReadyAsked(false)
  }, [tab])
  const [releaseNotice, setReleaseNotice] = useState<{ released: number; kept: number } | null>(null)
  const dialog = searchParams.get('dialog')
  const setDialog = (name: 'answer' | 'arrival' | 'no-show' | 'handover' | 'car-leaves' | null) =>
    patchSearchParams({ dialog: name || null })
  const answerOpen = dialog === 'answer'
  const setAnswerOpen = (open: boolean) => setDialog(open ? 'answer' : null)
  const arrivalOpen = dialog === 'arrival'
  const setArrivalOpen = (open: boolean) => setDialog(open ? 'arrival' : null)
  // KAN-812: D16 «Nicht erschienen», also opened from the list's row menu (`?dialog=no-show`).
  const noShowOpen = dialog === 'no-show'
  const setNoShowOpen = (open: boolean) => setDialog(open ? 'no-show' : null)
  // KAN-817: D12 «Fahrzeug übergeben» and «Fahrzeug geht: festhalten», also from the list's row menu.
  const handoverOpen = dialog === 'handover'
  const setHandoverOpen = (open: boolean) => setDialog(open ? 'handover' : null)
  const carLeavesOpen = dialog === 'car-leaves'
  const setCarLeavesOpen = (open: boolean) => setDialog(open ? 'car-leaves' : null)

  const orderQuery = useQuery({
    queryKey: ['service-order', id],
    queryFn: () => api.get<ServiceOrderRead>(`/service-orders/${id}`),
    enabled: id !== '',
  })
  const order = orderQuery.data

  // KAN-1251: never the route's id — a neutral word until the order is loaded (loading, refused,
  // not found), then its number.
  useSetBreadcrumb([{ label: t('shell.nav.orders'), href: '/aftersales' }, order?.orderNumber ?? t('serviceOrder.breadcrumbFallback')])

  const setOrder = (updated: ServiceOrderRead) => {
    const before = queryClient.getQueryData<ServiceOrderRead>(['service-order', id])
    if (before) setReleaseNotice(releasedByChange(before, updated))
    queryClient.setQueryData(['service-order', id], updated)
    void queryClient.invalidateQueries({ queryKey: ['service-orders'] })
    // A booking made or released from the order is the planner page's too.
    void queryClient.invalidateQueries({ queryKey: ['planner'] })
  }
  const showTab = (next: Tab) =>
    patchSearchParams({ tab: next === 'positions' ? null : next })
  const reload = () => void orderQuery.refetch()

  if (orderQuery.isLoading) return <Loader />
  if (orderQuery.isError || !order) {
    return (
      // KAN-1238: a refused role reads the list's sentence as the title; the reason stays below.
      <Alert color="red" title={orderQuery.error instanceof ApiError && orderQuery.error.status === 403 ? t('serviceOrders.forbidden') : t('serviceOrder.loadError')}>
        {apiRefusalText(t, orderQuery.error, 'serviceOrder.loadError')}
      </Alert>
    )
  }

  const frozen = !OPEN_STATES.has(order.state)
  const menu = buildServiceOrderRowMenu(t, order, {
    onRecordAnswer: canWrite ? () => setAnswerOpen(true) : undefined,
    onArrive: canWrite ? () => setArrivalOpen(true) : undefined,
    onPlan: canWrite ? () => showTab('planning') : undefined,
    onNoShow: canWrite ? () => setNoShowOpen(true) : undefined,
    onHandOver: canWrite ? () => setHandoverOpen(true) : undefined,
    onCarLeaves: canWrite ? () => setCarLeavesOpen(true) : undefined,
    onCancel: canWrite ? () => setCancelOpen(true) : undefined,
  })
  const frozenReason = frozen ? t('serviceOrder.actions.frozen') : undefined
  // Check 23: a car that is here is not received a second time — disabled with its reason.
  const carHere = carIsHere(order)
  const arrivalReason = frozenReason ?? (carHere ? t('serviceOrder.arrival.alreadyHere') : undefined)
  const cancellation = order.cancellation
  // KAN-817 (D12): once the order is ready for billing, the alternative is the handover — the
  // car's one way out; the server's gate waits for every order of its stay (check 39).
  const handoverPhase = order.state === 'ready_for_billing'
  const handoverReason =
    order.workshopStatus === 'handed_over'
      ? t('serviceOrder.handover.alreadyLeft')
      : !carHere
        ? t('serviceOrder.reception.notHere')
        : undefined

  const checkReason = checkWaitsForWork(order) ? t('serviceOrder.qualityCheck.refusal.service_order_check_work_not_done') : undefined

  // KAN-1173: the filled button runs the step that is due; the others stay where they are.
  const addJob = () => setAddJobOpen(true)
  const recordAnswer = () => setAnswerOpen(true)
  const arrive = () => setArrivalOpen(true)
  const checkQuality = () => setCheckOpen(true)
  const askReadyForBilling = () => {
    setReadyAsked(true)
    showTab('billing')
  }
  const handOver = () => setHandoverOpen(true)
  const actions: Record<DueStep, DetailHeaderAction> = {
    // KAN-950: an open order without a group has nothing to answer — its next step is a group.
    addJob: { label: t('serviceOrder.actions.addJob'), icon: <Plus size={16} />, onClick: addJob },
    answer: {
      label: t('serviceOrder.actions.recordAnswer'),
      icon: <UserCheck size={16} />,
      onClick: recordAnswer,
      disabled: frozen,
      disabledReason: frozenReason,
    },
    arrival: {
      label: t('serviceOrder.arrival.title'),
      icon: <Car size={16} />,
      onClick: arrive,
      disabled: arrivalReason !== undefined,
      disabledReason: arrivalReason,
    },
    // D10 opens over the page; the server's refusal is none, so the check can be recorded. KAN-1258:
    // while the work runs and a position needs the check, it leads disabled with the refusal's reason.
    qualityCheck: {
      label: t('serviceOrder.qualityCheck.title'),
      icon: <ShieldCheck size={16} />,
      onClick: checkQuality,
      disabled: checkReason !== undefined,
      disabledReason: checkReason,
    },
    // D11 lives on the tab «Verrechnung», which reads the billing: the tab runs its own button.
    readyForBilling: {
      label: t('serviceOrderBilling.confirm.button'),
      icon: <ReceiptText size={16} />,
      onClick: askReadyForBilling,
    },
    handover: {
      label: t('serviceOrder.handover.title'),
      icon: <KeyRound size={16} />,
      onClick: handOver,
      disabled: handoverReason !== undefined,
      disabledReason: handoverReason,
    },
  }
  const step = dueStep(order)
  // KAN-817 (D12): once the order is ready for billing, the handover is the primary and there is
  // no alternative; before, «Fahrzeug ist da» — or «Antwort erfassen» while the arrival leads.
  // KAN-1333: after the handover no step is due, so neither stands there.
  const alternative = step === null || step === 'handover' ? undefined : step === 'arrival' ? actions.answer : actions.arrival

  return (
    <Stack gap="lg">
      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<Wrench size={24} />}
        title={`${order.vehicleLabel} · ${order.contact.label}`}
        businessKey={order.orderNumber}
        badges={
          <>
            <OrderStateBadge state={order.state} />
            <WorkshopStatusBadge status={order.workshopStatus ?? 'planned'} />
            {/* KAN-862 (ADR-242): the order names no vehicle record yet — no work done or billed before the VIN. */}
            {order.vinMissing && <Badge tone="warning">{t('serviceOrders.vinMissing.badge')}</Badge>}
            {/* KAN-812, criterion 5: worked out by the server from the bookings, the times and the stay. */}
            {order.planning.noShow && <Badge tone="destructive">{t('serviceOrder.noShow.badge')}</Badge>}
            {order.planning.late && <Badge tone="destructive">{t('serviceOrder.planning.late')}</Badge>}
            {order.planning.pickUpAtRisk && <Badge tone="warning">{t('serviceOrder.planning.pickUpAtRisk')}</Badge>}
            {order.planning.pickUpOverdue && <Badge tone="destructive">{t('serviceOrder.planning.pickUpOverdue')}</Badge>}
            {/* KAN-815 (section 3.9): worked out by the server from the latest quality check. */}
            {order.qualityCheckFailed && <Badge tone="destructive">{t('serviceOrders.qualityCheck.failed')}</Badge>}
          </>
        }
        primaryAction={
          // Each step's handler named here, so the tab-switch guard follows every primary (ADR-061).
          !canWrite || step === null
            ? undefined
            : step === 'addJob'
              ? { ...actions.addJob, onClick: addJob }
              : step === 'answer'
                ? { ...actions.answer, onClick: recordAnswer }
                : step === 'arrival'
                  ? { ...actions.arrival, onClick: arrive }
                  : step === 'qualityCheck'
                    ? { ...actions.qualityCheck, onClick: checkQuality }
                    : step === 'readyForBilling'
                      ? { ...actions.readyForBilling, onClick: askReadyForBilling }
                      : { ...actions.handover, onClick: handOver }
        }
        alternativeAction={canWrite ? alternative : undefined}
        overflowActions={menu.destructive || menu.edit ? menu : undefined}
      />

      <OrderTopFacts order={order} />

      <OrderAdvisorSelect order={order} editable={canWrite && !frozen} onOrder={setOrder} onReload={reload} />

      {cancellation && (
        <Alert color="red" icon={<Ban size={18} />} title={t('serviceOrder.cancel.bannerTitle')} data-testid="cancellation">
          {t('serviceOrder.cancel.bannerBody', {
            who: cancellation.cancelledBy ? (cancellation.cancelledByLabel ?? t('serviceOrder.history.unknownUser')) : t('serviceOrder.history.system'),
            when: clockDateTime(cancellation.cancelledAt, locale),
            reason: cancellation.reason,
          })}
        </Alert>
      )}

      {order.carStillHere && (
        <Alert color="orange" icon={<CarFront size={18} />} title={t('serviceOrder.carLeaves.bannerTitle')} data-testid="car-still-here">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{t('serviceOrder.carLeaves.bannerBody')}</Text>
            {canWrite && (
              <Button size="xs" variant="default" leftSection={<CarFront size={14} />} onClick={() => setCarLeavesOpen(true)}>
                {t('serviceOrder.carLeaves.action')}
              </Button>
            )}
          </Stack>
        </Alert>
      )}

      {releaseNotice && (
        <Alert
          color="blue"
          icon={<CalendarCheck size={18} />}
          title={t('serviceOrder.planning.releasedTitle')}
          withCloseButton
          closeButtonLabel={t('common.dismiss')}
          onClose={() => setReleaseNotice(null)}
          data-testid="release-notice"
        >
          {[
            releaseNotice.released > 0 ? t('serviceOrder.planning.releasedCount', { count: releaseNotice.released }) : null,
            releaseNotice.kept > 0 ? t('serviceOrder.planning.keptCount', { count: releaseNotice.kept }) : null,
          ]
            .filter(Boolean)
            .join(' ')}
        </Alert>
      )}

      {order.workWithoutAnswer && (
        <Alert color="orange" icon={<AlertTriangle size={18} />} title={t('serviceOrder.answer.workWithoutAnswerTitle')} data-testid="work-without-answer">
          {t('serviceOrder.answer.workWithoutAnswerBody', {
            jobs: order.jobs.filter((job) => job.workWithoutAnswer).map((job) => jobTitle(t, job)).join(', '),
          })}
        </Alert>
      )}

      <DetailTabs
        tabs={[
          { id: 'positions', label: t('serviceOrder.tabs.positions'), count: order.jobs.reduce((n, job) => n + job.positions.length, 0) },
          // KAN-964 PR-5: D17 «Teile», the order's article lines.
          { id: 'parts', label: t('serviceOrder.tabs.parts'), count: partLines(order).length },
          { id: 'overview', label: t('serviceOrder.tabs.overview') },
          {
            id: 'planning',
            label: t('serviceOrder.tabs.planning'),
            count: order.planning.jobs.reduce((n, job) => n + job.bookings.filter((b) => b.status === 'booked').length, 0),
          },
          { id: 'reception', label: t('serviceOrder.tabs.reception') },
          // KAN-814 part 4c: D3 «Arbeit & Zeit» — the clocks and their corrections (D21); KAN-815: D10 below them.
          { id: 'work', label: t('serviceOrder.tabs.work') },
          { id: 'billing', label: t('serviceOrder.tabs.billing') },
          { id: 'history', label: t('serviceOrder.tabs.history') },
        ]}
        activeTab={tab}
        onTabChange={(next) => showTab(next as Tab)}
      />

      {tab === 'positions' && (
        <PositionsTab order={order} canWrite={canWrite} frozen={frozen} onOrder={setOrder} onReload={reload} onAddJob={() => setAddJobOpen(true)} />
      )}
      {tab === 'parts' && <PartsTab order={order} />}
      {tab === 'overview' && <OverviewTab order={order} canWrite={canWrite} frozen={frozen} onOrder={setOrder} onReload={reload} />}
      {tab === 'planning' && (
        <PlanningTab order={order} canWrite={canWrite} frozen={frozen} onAppointment={setAppointmentKind} onBook={setBookJob} />
      )}
      {tab === 'reception' && (
        <ReceptionTab
          order={order}
          onArrive={canWrite && arrivalReason === undefined ? () => setArrivalOpen(true) : undefined}
          onCorrectPayment={canWrite ? setCorrectedPayment : undefined}
        />
      )}
      {tab === 'work' && (
        <Stack gap="lg">
          <WorkTimeTab order={order} canWrite={canWrite} frozen={frozen} onOrder={setOrder} onReload={reload} />
          <WorkTab order={order} onCheck={canWrite ? () => setCheckOpen(true) : undefined} />
        </Stack>
      )}
      {tab === 'billing' && (
        <BillingTab order={order} canWrite={canWrite} onChanged={reload} onReload={reload} readyAsked={readyAsked} onReadyAskHandled={() => setReadyAsked(false)} />
      )}
      {tab === 'history' && <HistoryTab orderId={order.id} version={order.version} />}

      <JobNameDialog
        opened={addJobOpen}
        title={t('serviceOrder.jobs.dialog.addTitle')}
        submitLabel={t('serviceOrder.jobs.dialog.add')}
        initialName=""
        onClose={() => setAddJobOpen(false)}
        onSave={async (name) => {
          const path = `/service-orders/${order.id}/jobs`
          // Slice 1 has one billing category, «Kunde» (the slice page, section 10).
          const body: ServiceOrderJobCreate = { name, billingCategory: 'customer' }
          const updated = await api.post<ServiceOrderRead>(path, body, {
            'If-Match': String(order.version),
            ...idempotency.headers([path, body]),
          })
          idempotency.renew()
          setOrder(updated)
          setAddJobOpen(false)
          if (tab !== 'positions') navigate({ search: '' }, { replace: true })
        }}
        onReload={reload}
      />
      {canWrite && (
        <ArrivalDialog
          opened={arrivalOpen && arrivalReason === undefined}
          order={order}
          onClose={() => setArrivalOpen(false)}
          onSaved={(updated) => {
            setOrder(updated)
            setArrivalOpen(false)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <AnswerDialog
          opened={answerOpen && !frozen}
          order={order}
          onClose={() => setAnswerOpen(false)}
          onSaved={(updated) => {
            setOrder(updated)
            setAnswerOpen(false)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <AppointmentDialog
          opened={appointmentKind !== null && !frozen}
          kind={appointmentKind ?? 'drop_off'}
          order={order}
          onClose={() => setAppointmentKind(null)}
          onSaved={(updated) => {
            setOrder(updated)
            setAppointmentKind(null)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <BookWorkDialog
          job={frozen ? null : bookJob}
          order={order}
          onClose={() => setBookJob(null)}
          onSaved={(updated) => {
            setOrder(updated)
            setBookJob(null)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <NoShowDialog
          opened={noShowOpen && order.noShowRefusal == null}
          order={order}
          onClose={() => setNoShowOpen(false)}
          onSaved={(updated) => {
            setOrder(updated)
            setNoShowOpen(false)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <QualityCheckDialog
          opened={checkOpen && order.qualityCheckRefusal == null}
          order={order}
          onClose={() => setCheckOpen(false)}
          onSaved={(updated) => {
            setOrder(updated)
            setCheckOpen(false)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <HandoverDialog
          opened={handoverOpen && handoverPhase && handoverReason === undefined}
          order={order}
          onClose={() => setHandoverOpen(false)}
          onSaved={(updated) => {
            setOrder(updated)
            setHandoverOpen(false)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <PaymentCorrectionDialog
          order={order}
          payment={correctedPayment}
          onClose={() => setCorrectedPayment(null)}
          onSaved={(updated) => {
            setOrder(updated)
            setCorrectedPayment(null)
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <CarLeavesDialog
          opened={carLeavesOpen && Boolean(order.carStillHere)}
          order={order}
          onClose={() => setCarLeavesOpen(false)}
          onSaved={(updated) => {
            setOrder(updated)
            setCarLeavesOpen(false)
          }}
          onReload={reload}
        />
      )}
      <CancelServiceOrderDialog
        opened={cancelOpen}
        order={order}
        onClose={() => setCancelOpen(false)}
        onCancelled={(updated) => {
          setOrder(updated)
          setCancelOpen(false)
        }}
        onReload={reload}
      />
    </Stack>
  )
}
