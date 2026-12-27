import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { Alert, Button, Modal, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Ban, CalendarCheck, Car, CarFront, KeyRound, Plus, ReceiptText, UserCheck, Wrench } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, DetailHeader, useSetBreadcrumb, type DetailHeaderAction } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import type { ServiceOrderJobCreate, ServiceOrderJobRead, ServiceOrderRead, StayPaymentRead } from '../../../api/types'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { clockDateTime } from '../phone/workshopTime'
import { CancelServiceOrderDialog } from '../components/CancelServiceOrderDialog'
import { ContactOrdersLine } from '../components/ContactOrdersLine'
import { jobTitle } from '../jobTitle'
import { AnswerDialog } from '../components/order-detail/AnswerDialog'
import { AppointmentDialog, type AppointmentKind } from '../components/order-detail/AppointmentDialog'
import { ArrivalDialog } from '../components/order-detail/ArrivalDialog'
import { BookWorkDialog } from '../components/order-detail/BookWorkDialog'
import { CarLeavesDialog } from '../components/order-detail/CarLeavesDialog'
import { HandoverDialog } from '../components/order-detail/HandoverDialog'
import { PaymentCorrectionDialog } from '../components/order-detail/HandoverPayment'
import { HistoryTab } from '../components/order-detail/HistoryTab'
import { NoShowDialog } from '../components/order-detail/NoShowDialog'
import { OrderAdvisorSelect } from '../components/order-detail/OrderAdvisorSelect'
import { OrderProgressLine } from '../components/order-detail/OrderProgressLine'
import { OrderSection } from '../components/order-detail/OrderSection'
import { OrderTopFacts } from '../components/order-detail/OrderTopFacts'
import { JobNameDialog } from '../components/order-detail/OrderDialogs'
import { OverviewTab } from '../components/order-detail/OverviewTab'
import { PartsTab } from '../components/order-detail/PartsTab'
import { PlanningTab } from '../components/order-detail/PlanningTab'
import { PositionsTab } from '../components/order-detail/PositionsTab'
import { ReceptionTab } from '../components/order-detail/ReceptionTab'
import { WorkTimeTab } from '../components/order-detail/WorkTimeTab'
import { OrderStateBadge } from '../components/OrderStateBadge'
import { WorkshopStatusBadge } from '../components/WorkshopStatusBadge'
import { buildServiceOrderRowMenu } from '../components/serviceOrderRowMenu'
import { OPEN_STATES, serviceOrderClosingHref } from '../serviceOrderOptions'
import { carIsHere, dueStep, type DueStep } from '../serviceOrderDueStep'
import { dueSection, isOrderSection, sectionState, type OrderSectionId } from '../orderSections'
import { OrderTurnsContext, usePageTurns } from '../orderTurns'
import { useGoToSection } from '../useGoToSection'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { PageLoading } from '../../../shared/PageLoading'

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

/** The dialogs the page's address can name (`?dialog=`). */
type AddressDialog = 'answer' | 'arrival' | 'no-show' | 'handover' | 'car-leaves'

/**
 * D3 — the workshop order (KAN-810 criterion 6) on one page instead of tabs (KAN-1266, ADR-380
 * (9)). From top to bottom:
 *
 * - the kit's DetailHeader («<vehicle> · <ordering party>», the number, the state, the workshop
 *   status worked out by the server, KAN-813) with one filled button, the step that is due
 *   (KAN-1173, `dueStep`): «Gruppe hinzufügen», «Antwort erfassen» (D8, KAN-811), «Fahrzeug ist da»
 *   (D14, KAN-813), «Abschluss» (its own page, `ServiceOrderClosingPage`: the quality check, the time
 *   to bill and «Rechnungsbereit»), «Fahrzeug übergeben» (D12, KAN-817); none while the work runs, on
 *   a cancelled order (but «Fahrzeug geht: festhalten» while its car is here) and once the car left.
 *   It is never disabled. Beside it only «Fahrzeug ist da», outlined, while the answer is due and the
 *   car not here (ruling 302). The overflow is the order's row menu (ADR-061), with «Verlauf» over the
 *   page;
 * - the progress line with the order's seven steps (`orderProgress`);
 * - every former tab as a section, in the tabs' order. The positions and the section of the next
 *   step (`dueSection`) are open; the others are folded and say where they stand (`sectionState`).
 *   `?tab=…`, the address of a former tab, opens the page at that section; `?tab=history` opens
 *   «Verlauf» and `?tab=billing` the page «Abschluss». Every other step button in a section is
 *   outlined.
 *
 * `?dialog=answer` opens D8, `?dialog=arrival` D14 and `?dialog=no-show` D16 (the list's row menu).
 * KAN-815, KAN-891: the header carries «Kontrolle nicht bestanden» (a failed check still open).
 * KAN-866: the responsible advisor under the header, changed in place (If-Match).
 * KAN-812: the header carries «Nicht erschienen», «Verspätet», «Abholung gefährdet» and «Abholung
 * überfällig» as the server works them out; the overflow «Einplanen» and «Nicht erschienen»; a
 * change that released bookings in the planner says so (check 20).
 * «Arbeit ohne Antwort» is the server's, worked out (section 3.9). Every change is sent with the order's version (If-Match) and
 * answers the order as it is now; the page's changes take turns (KAN-1689, `orderTurns.ts`), so the
 * version sent is the one on screen; a stale version offers «Neu laden». An
 * action the role may not write is hidden (ADR-104). The rules are the server's.
 */
export function ServiceOrderDetailPage() {
  const { id = '' } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('service_orders')
  const idempotency = useIdempotencyKey()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const tabParam = searchParams.get('tab')
  // The sections the reader opened; the positions and the next step's section are open anyway.
  const [unfolded, setUnfolded] = useState<ReadonlySet<OrderSectionId>>(new Set())
  const page = useRef<HTMLDivElement>(null)
  const [addJobOpen, setAddJobOpen] = useState(false)
  const [cancelOpen, setCancelOpen] = useState(false)
  const [appointmentKind, setAppointmentKind] = useState<AppointmentKind | null>(null)
  const [bookJob, setBookJob] = useState<ServiceOrderJobRead | null>(null)
  const [correctedPayment, setCorrectedPayment] = useState<StayPaymentRead | null>(null)
  const [releaseNotice, setReleaseNotice] = useState<{ released: number; kept: number } | null>(null)
  const dialog = searchParams.get('dialog')
  const openDialog = (name: AddressDialog) => patchSearchParams({ dialog: name })
  // A dialog closes itself, never the one opened after it. An answer later than the 30 seconds a dialog waits (KAN-1688)
  // comes to the `onSaved` of the render it was sent from: the address is read as it is then.
  const address = useRef({ dialog, patchSearchParams })
  address.current = { dialog, patchSearchParams }
  const closeDialog = (name: AddressDialog) => {
    if (address.current.dialog === name) address.current.patchSearchParams({ dialog: null })
  }
  const answerOpen = dialog === 'answer'
  const arrivalOpen = dialog === 'arrival'
  // KAN-812: D16 «Nicht erschienen», also opened from the list's row menu (`?dialog=no-show`).
  const noShowOpen = dialog === 'no-show'
  // KAN-817: D12 «Fahrzeug übergeben» and «Fahrzeug geht: festhalten», also from the list's row menu.
  const handoverOpen = dialog === 'handover'
  const carLeavesOpen = dialog === 'car-leaves'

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
  const unfold = (section: OrderSectionId, open: boolean) =>
    setUnfolded((before) => {
      const next = new Set(before)
      if (open) next.add(section)
      else next.delete(section)
      return next
    })
  /** Opens a section and brings it into view. */
  const showSection = useGoToSection(page)
  const goToSection = (section: OrderSectionId) => {
    unfold(section, true)
    showSection(section)
  }
  // KAN-1266 criterion 3: the address of a former tab opens the page at that section, once the order
  // is there — and again when the address changes.
  const askedSection = order !== undefined && isOrderSection(tabParam) ? tabParam : null
  useEffect(() => {
    if (askedSection) goToSection(askedSection)
  }, [askedSection])
  // KAN-1689: one change of the page at a time (`orderTurns.ts`). A reading asked for that failed holds the
  // changes until the order is read: they would go under the version before.
  const turns = usePageTurns()
  const { whileReading } = turns
  const { refetch } = orderQuery
  const [unreadSince, setUnreadSince] = useState<number | null>(null)
  const unread = unreadSince !== null && unreadSince === orderQuery.dataUpdatedAt
  const reload = useCallback(
    () =>
      whileReading(async () => {
        const read = await refetch()
        setUnreadSince(read.isError ? read.dataUpdatedAt : null)
      }),
    [refetch, whileReading],
  )
  // «Abschluss» sends changes of its own: asked for while one is being saved, it opens right after it.
  const [closingAsked, setClosingAsked] = useState(false)
  useEffect(() => {
    if (closingAsked && !turns.pending) navigate(serviceOrderClosingHref(id))
  }, [closingAsked, turns.pending, navigate, id])

  // KAN-1266 criterion 3: the former tab «Verrechnung» is the page «Abschluss».
  if (tabParam === 'billing') return <Navigate to={serviceOrderClosingHref(id)} replace />
  if (orderQuery.isLoading) return <PageLoading shape="record" />
  const refused = orderQuery.error instanceof ApiError ? orderQuery.error.status : null
  // An order on screen that could not be read again stays, with what is typed, and the page says so (KAN-1689).
  if (!order || refused === 403 || refused === 404) {
    return (
      // KAN-1238: a refused role reads the list's sentence as the title; the reason stays below.
      <Alert color="red" title={refused === 403 ? t('serviceOrders.forbidden') : t('serviceOrder.loadError')}>
        {apiRefusalText(t, orderQuery.error, 'serviceOrder.loadError')}
      </Alert>
    )
  }

  const frozen = !OPEN_STATES.has(order.state)
  const openClosing = () => setClosingAsked(true)
  const menu = buildServiceOrderRowMenu(t, order, {
    onHistory: () => patchSearchParams({ tab: 'history' }),
    onClosing: openClosing,
    onRecordAnswer: canWrite ? () => openDialog('answer') : undefined,
    onArrive: canWrite ? () => openDialog('arrival') : undefined,
    onPlan: canWrite ? () => goToSection('planning') : undefined,
    onNoShow: canWrite ? () => openDialog('no-show') : undefined,
    onHandOver: canWrite ? () => openDialog('handover') : undefined,
    onCarLeaves: canWrite ? () => openDialog('car-leaves') : undefined,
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

  // KAN-1173: the filled button runs the step that is due; the others stay where they are. Each is
  // open whenever it leads (`dueStep`), so none is ever drawn disabled (KAN-1266).
  const addJob = () => setAddJobOpen(true)
  const recordAnswer = () => openDialog('answer')
  const arrive = () => openDialog('arrival')
  const handOver = () => openDialog('handover')
  const recordCarLeaves = () => openDialog('car-leaves')
  const actions: Record<DueStep, DetailHeaderAction> = {
    // KAN-950: an open order without a group has nothing to answer — its next step is a group.
    addJob: { label: t('serviceOrder.actions.addJob'), icon: <Plus size={16} />, onClick: addJob },
    answer: { label: t('serviceOrder.actions.recordAnswer'), icon: <UserCheck size={16} />, onClick: recordAnswer },
    arrival: { label: t('serviceOrder.arrival.title'), icon: <Car size={16} />, onClick: arrive },
    // Its own page: the quality check (D10), the time to bill and «Rechnungsbereit» (D11).
    closing: { label: t('serviceOrderClosing.title'), icon: <ReceiptText size={16} />, onClick: openClosing },
    handover: { label: t('serviceOrder.handover.title'), icon: <KeyRound size={16} />, onClick: handOver },
    carLeaves: { label: t('serviceOrder.carLeaves.action'), icon: <CarFront size={16} />, onClick: recordCarLeaves },
  }
  const step = dueStep(order)
  // Ruling 302: while the answer (or the first group) is due, «Fahrzeug ist da» stays beside it.
  const alternative = (step === 'answer' || step === 'addJob') && !order.stay ? actions.arrival : undefined

  const due = dueSection(order)
  /** One former tab: the positions and the next step's section do not fold. */
  const section = (id: OrderSectionId, content: ReactNode) => (
    <OrderSection
      id={id}
      title={t(`serviceOrder.tabs.${id}`)}
      state={sectionState(t, order, id)}
      open={id === 'positions' || id === due || unfolded.has(id)}
      onOpenChange={id === 'positions' || id === due ? undefined : (open) => unfold(id, open)}
    >
      {content}
    </OrderSection>
  )

  const content = (
    <Stack gap="lg" ref={page}>
      <DetailHeader
        labels={{ moreActions: t('common.moreActions') }}
        entityMark={<Wrench size={24} />}
        title={`${order.vehicleLabel} · ${order.contact.label}`}
        businessKey={order.orderNumber}
        badges={
          <>
            <OrderStateBadge state={order.state} />
            {order.workshopStatus && <WorkshopStatusBadge status={order.workshopStatus} />}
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
        line={<ContactOrdersLine contactId={order.contact.contactId} name={order.contact.label} exceptOrderId={order.id} mt={6} />}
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
                  : step === 'closing'
                    ? { ...actions.closing, onClick: openClosing }
                    : step === 'handover'
                      ? { ...actions.handover, onClick: handOver }
                      : { ...actions.carLeaves, onClick: recordCarLeaves }
        }
        alternativeAction={canWrite ? alternative : undefined}
        overflowActions={menu}
      />

      {orderQuery.isError && (
        <Alert color="red" role="alert" title={t('serviceOrderPage.notReadAgain.title')} data-testid="order-not-read-again">
          <Stack gap="xs" align="flex-start">
            <span>{t('serviceOrderPage.notReadAgain.body')}</span>
            <Button size="xs" variant="default" loading={turns.pending} onClick={() => void reload()}>
              {t('serviceOrder.reload')}
            </Button>
          </Stack>
        </Alert>
      )}

      <OrderProgressLine order={order} />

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
          {/* «Fahrzeug geht: festhalten» is the header's button (KAN-1266). */}
          <Text size="sm">{t('serviceOrder.carLeaves.bannerBody')}</Text>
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

      {section(
        'positions',
        <PositionsTab order={order} canWrite={canWrite} frozen={frozen} onOrder={setOrder} onReload={reload} onAddJob={addJob} />,
      )}
      {/* KAN-964 PR-5: D17 «Teile», the order's article lines. */}
      {section('parts', <PartsTab order={order} />)}
      {section('overview', <OverviewTab order={order} canWrite={canWrite} frozen={frozen} onOrder={setOrder} onReload={reload} />)}
      {section(
        'planning',
        <PlanningTab order={order} canWrite={canWrite} frozen={frozen} onAppointment={setAppointmentKind} onBook={setBookJob} />,
      )}
      {section(
        'reception',
        <ReceptionTab
          order={order}
          onArrive={canWrite && arrivalReason === undefined ? arrive : undefined}
          onCorrectPayment={canWrite ? setCorrectedPayment : undefined}
        />,
      )}
      {/* KAN-814 part 4c: «Arbeit & Zeit» — the clocks and their corrections (D21). */}
      {section('work', <WorkTimeTab order={order} canWrite={canWrite} frozen={frozen} onOrder={setOrder} onReload={reload} />)}

      {/* KAN-1266: «Verlauf» is an entry of «⋯» and opens over the page. */}
      <Modal opened={tabParam === 'history'} onClose={() => patchSearchParams({ tab: null })} title={t('serviceOrder.history.title')} size="xl">
        <HistoryTab orderId={order.id} version={order.version} />
      </Modal>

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
        }}
        onReload={reload}
      />
      {canWrite && (
        <ArrivalDialog
          opened={arrivalOpen && arrivalReason === undefined}
          order={order}
          onClose={() => closeDialog('arrival')}
          onSaved={(updated) => {
            setOrder(updated)
            closeDialog('arrival')
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <AnswerDialog
          opened={answerOpen && !frozen}
          order={order}
          onClose={() => closeDialog('answer')}
          onSaved={(updated) => {
            setOrder(updated)
            closeDialog('answer')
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
            setAppointmentKind((now) => (now === appointmentKind ? null : now))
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
            setBookJob((now) => (now === bookJob ? null : now))
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <NoShowDialog
          opened={noShowOpen && order.noShowRefusal == null}
          order={order}
          onClose={() => closeDialog('no-show')}
          onSaved={(updated) => {
            setOrder(updated)
            closeDialog('no-show')
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <HandoverDialog
          opened={handoverOpen && handoverPhase && handoverReason === undefined}
          order={order}
          onClose={() => closeDialog('handover')}
          onSaved={(updated) => {
            setOrder(updated)
            closeDialog('handover')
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
            setCorrectedPayment((now) => (now === correctedPayment ? null : now))
          }}
          onReload={reload}
        />
      )}
      {canWrite && (
        <CarLeavesDialog
          opened={carLeavesOpen && Boolean(order.carStillHere)}
          order={order}
          onClose={() => closeDialog('car-leaves')}
          onSaved={(updated) => {
            setOrder(updated)
            closeDialog('car-leaves')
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
  return <OrderTurnsContext.Provider value={{ ...turns, pending: turns.pending || unread }}>{content}</OrderTurnsContext.Provider>
}
