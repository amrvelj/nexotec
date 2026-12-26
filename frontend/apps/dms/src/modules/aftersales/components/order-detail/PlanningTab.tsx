import type { ReactNode } from 'react'
import { Alert, Button, Group, Paper, Stack, Table, Text } from '@mantine/core'
import { CalendarClock, CalendarPlus, ExternalLink, RotateCcw, UserX } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Badge, slate } from '@nexotec/ui-kit'
import type {
  AppointmentSlotRead,
  JobPlanningRead,
  OrderBookingRead,
  ServiceOrderJobRead,
  ServiceOrderRead,
} from '../../../../api/types'
import { useReadsScreen } from '../../../../auth/useReadsScreen'
import { wallClock, zurichDateTime, zurichToday } from '../../../planning'
import type { AppointmentKind } from './AppointmentDialog'
import { jobTitle } from '../../jobTitle'
import { formatLabourTime } from '../../serviceOrderOptions'


function span(booking: OrderBookingRead): string {
  const to = wallClock(booking.endsAt)
  const from = wallClock(booking.startsAt)
  return `${zurichDateTime(booking.startsAt)}–${from.date === to.date ? to.time : zurichDateTime(booking.endsAt)}`
}

function BookingTable({ bookings }: { bookings: OrderBookingRead[] }) {
  const { t } = useTranslation()
  return (
    <Table withTableBorder={false} verticalSpacing={6} fz="sm">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>{t('serviceOrder.planning.columns.time')}</Table.Th>
          <Table.Th>{t('serviceOrder.planning.columns.resources')}</Table.Th>
          <Table.Th>{t('serviceOrder.planning.columns.state')}</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {bookings.map((booking) => (
          <Table.Tr key={booking.bookingId} data-testid={`planning-booking-${booking.bookingId}`}>
            <Table.Td>{span(booking)}</Table.Td>
            <Table.Td>{booking.resources.map((r) => r.label).join(', ')}</Table.Td>
            <Table.Td>
              <Group gap={6}>
                {booking.status === 'released' ? (
                  <Badge tone="slate">{t('serviceOrder.planning.released')}</Badge>
                ) : booking.started ? (
                  <Badge tone="purple">{t('serviceOrder.planning.started')}</Badge>
                ) : (
                  <Badge tone="informational">{t('serviceOrder.planning.booked')}</Badge>
                )}
                {booking.status === 'booked' && booking.replanCause && (
                  <Badge tone="destructive" dot>
                    {`${t('serviceOrder.planning.replan')} · ${t(`planner.booking.causes.${booking.replanCause}`)}`}
                  </Badge>
                )}
              </Group>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
}

function Fact({ label, value, testId, children }: { label: string; value: string; testId: string; children?: ReactNode }) {
  return (
    <Stack gap={2} data-testid={testId}>
      <Text size="xs" c={slate[5]} tt="uppercase" fw={600}>
        {label}
      </Text>
      <Text size="sm" fw={600}>
        {value}
      </Text>
      {children}
    </Stack>
  )
}

/**
 * KAN-812 — PL3, the order's section «Planung» (criterion 1): the drop-off
 * and the pick-up with the slots that carry them (criterion 2, decision 12),
 * «fertig laut Plan», and per job its bookings with hours sold, hours planned
 * (each booking's length times its people) and the number of people;
 * «Einplanen» books work on the job with the order's car (decision 17).
 * «Neu einplanen» is the planner's mark, read from its facts (criterion 6).
 * A booking is changed or released on the planner page, which opens on the
 * day of the drop-off. Every figure and mark is the server's, worked out on
 * read (section 3.9).
 */
export function PlanningTab({
  order,
  canWrite,
  frozen,
  onAppointment,
  onBook,
}: {
  order: ServiceOrderRead
  canWrite: boolean
  frozen: boolean
  onAppointment: (kind: AppointmentKind) => void
  onBook: (job: ServiceOrderJobRead) => void
}) {
  const { t } = useTranslation()
  const readsPlanner = useReadsScreen('/planner')
  const planning = order.planning
  const dash = '—'
  // KAN-1274: hours as «Positionen» writes a labour quantity («1 h», «0.75 h», «0 h»), through the
  // same formatter; the server sends four decimals.
  const hours = (value: string | null | undefined) => formatLabourTime(t, value ?? '0', 'hours')
  const writable = canWrite && !frozen
  const plannerDay = order.dropOffAt ? wallClock(order.dropOffAt).date : zurichToday()
  const plannerHref = `/planner?date=${plannerDay}&location=${order.locationId}`

  const slotLine = (slot: AppointmentSlotRead) =>
    slot.at === null || slot.at === undefined ? null : (
      <Text size="xs" c={slot.reserved ? slate[5] : 'orange'}>
        {slot.reserved
          ? t('serviceOrder.planning.slotReserved', { resources: slot.resources.map((r) => r.label).join(', ') })
          : t('serviceOrder.planning.slotMissing')}
      </Text>
    )

  return (
    <Stack gap="md">
      <Paper withBorder radius="md" p="md">
        <Group justify="space-between" align="flex-start" wrap="wrap" gap="lg">
          <Group gap="xl" align="flex-start">
            <CalendarClock size={20} color={slate[5]} />
            <Fact label={t('serviceOrder.planning.dropOff')} value={order.dropOffAt ? zurichDateTime(order.dropOffAt) : dash} testId="planning-drop-off">
              {slotLine(planning.dropOff)}
            </Fact>
            <Fact label={t('serviceOrder.planning.pickUp')} value={order.pickUpAt ? zurichDateTime(order.pickUpAt) : dash} testId="planning-pick-up">
              {slotLine(planning.pickUp)}
            </Fact>
            <Fact
              label={t('serviceOrder.planning.finish')}
              value={planning.plannedFinishAt ? zurichDateTime(planning.plannedFinishAt) : dash}
              testId="planning-finish"
            />
          </Group>
          <Group gap="xs">
            {writable && (
              <>
                <Button variant="default" size="xs" onClick={() => onAppointment('drop_off')}>
                  {t(order.dropOffAt ? 'serviceOrder.planning.changeDropOff' : 'serviceOrder.planning.setDropOff')}
                </Button>
                <Button variant="default" size="xs" onClick={() => onAppointment('pick_up')}>
                  {t(order.pickUpAt ? 'serviceOrder.planning.changePickUp' : 'serviceOrder.planning.setPickUp')}
                </Button>
              </>
            )}
            {/* KAN-872: parts and the auditor read the orders by default, not the planner. */}
            {readsPlanner && (
              <Button component={Link} to={plannerHref} variant="subtle" size="xs" leftSection={<ExternalLink size={14} />}>
                {t('serviceOrder.planning.openPlanner')}
              </Button>
            )}
          </Group>
        </Group>
      </Paper>

      {planning.noShow && (
        <Alert color="red" variant="light" icon={<UserX size={18} />} title={t('serviceOrder.noShow.bannerTitle')} data-testid="no-show-banner">
          {t('serviceOrder.noShow.bannerBody', {
            missed: zurichDateTime(planning.noShow.missedDropOffAt),
            who: planning.noShow.markedByLabel ?? t('serviceOrder.history.unknownUser'),
            when: zurichDateTime(planning.noShow.markedAt),
          })}
        </Alert>
      )}

      {planning.replanCount > 0 && (
        <Alert color="orange" variant="light" icon={<RotateCcw size={18} />} data-testid="replan-banner">
          {t('serviceOrder.planning.replanBanner', { count: planning.replanCount })}
        </Alert>
      )}

      {order.jobs.length === 0 && (
        <Paper withBorder radius="md" p="md">
          <Text size="sm" c="dimmed">
            {/* KAN-1653: on a finished or cancelled order nothing is still to come. */}
            {t(frozen ? 'serviceOrder.planning.noJobsFrozen' : 'serviceOrder.planning.noJobs')}
          </Text>
        </Paper>
      )}

      {order.jobs.map((job) => {
        const row: JobPlanningRead | undefined = planning.jobs.find((j) => j.jobId === job.id)
        if (!row) return null
        return (
          <Paper withBorder radius="md" p="md" key={job.id} data-testid={`planning-job-${job.id}`}>
            <Group justify="space-between" mb="sm" wrap="wrap">
              <Stack gap={2}>
                <Text fw={600}>{jobTitle(t, job)}</Text>
                <Text size="sm" c={slate[5]} data-testid="planning-job-figures">
                  {t('serviceOrder.planning.figures', {
                    sold: row.hoursSold === null || row.hoursSold === undefined ? dash : hours(row.hoursSold),
                    planned: hours(row.hoursPlanned),
                    count: row.people,
                  })}
                </Text>
              </Stack>
              {writable && (
                <Button
                  size="xs"
                  variant="default"
                  leftSection={<CalendarPlus size={14} />}
                  onClick={() => onBook(job)}
                  disabled={!row.bookable}
                  title={row.bookable ? undefined : t('serviceOrder.planning.notBookable')}
                >
                  {t('serviceOrder.planning.book')}
                </Button>
              )}
            </Group>
            {row.bookings.length === 0 ? (
              <Text size="sm" c="dimmed">
                {t(frozen ? 'serviceOrder.planning.nothingPlannedFrozen' : 'serviceOrder.planning.nothingPlanned')}
              </Text>
            ) : (
              <BookingTable bookings={row.bookings} />
            )}
          </Paper>
        )
      })}

      {(planning.detachedBookings ?? []).length > 0 && (
        <Paper withBorder radius="md" p="md" data-testid="planning-detached">
          <Text fw={600} mb={2}>
            {t('serviceOrder.planning.detachedTitle')}
          </Text>
          <Text size="sm" c={slate[5]} mb="sm">
            {t('serviceOrder.planning.detachedNote')}
          </Text>
          <BookingTable bookings={planning.detachedBookings ?? []} />
        </Paper>
      )}

      {planning.noShowHistory.some((n) => n.endedAt) && (
        <Paper withBorder radius="md" p="md" data-testid="no-show-history">
          <Text size="sm" fw={600} mb={4}>
            {t('serviceOrder.noShow.historyTitle')}
          </Text>
          {planning.noShowHistory
            .filter((n) => n.endedAt)
            .map((n) => (
              <Text size="sm" key={n.id}>
                {t('serviceOrder.noShow.historyLine', {
                  missed: zurichDateTime(n.missedDropOffAt),
                  who: n.markedByLabel ?? t('serviceOrder.history.unknownUser'),
                  ended: t(`serviceOrder.noShow.endedReason.${n.endedReason}`),
                })}
              </Text>
            ))}
        </Paper>
      )}
    </Stack>
  )
}
