import { useState } from 'react'
import { Alert, Button, Group, Loader, Paper, Stack, Text, Tooltip } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { Clock } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { slate } from '@nexotec/ui-kit'
import type { OrderClockRead, ServiceOrderPositionRead, ServiceOrderRead } from '../../../../api/types'
import { formatNumber } from '../../../../shared/format'
import { formatLabourTime } from '../../serviceOrderOptions'
import { zurichDateTime } from '../../../planning'
import { CorrectClockDialog } from '../CorrectClockDialog'
import type { ChangeTurns } from '../order-closing/useOrderBilling'
import { AddTimeDialog, DoneForDialog } from './DeskFinishDialogs'
import { jobTitle } from '../../jobTitle'
import { orderClocksKey, useOrderClocks } from './orderClocks'
import { clockDuration, clockTime } from '../../phone/workshopTime'
import { wallClock } from '../../../planning'

const LABOUR = new Set(['labour_fixed', 'labour_time'])

/** «30.11.2026 08:35–09:15», the day said once; a span past midnight names both days (the desk
 * corrects clocks of any day). */
function span(from: string, to: string): string {
  return wallClock(from).date === wallClock(to).date
    ? `${zurichDateTime(from)}–${clockTime(to)}`
    : `${zurichDateTime(from)}–${zurichDateTime(to)}`
}

/**
 * D3 «Arbeit & Zeit» (KAN-814 part 4c; the slice page 3.5, checks 31 and 42), the same list in the
 * order's section and in «Abschluss» (KAN-1266): per labour position of the order its offered time
 * in its own unit, and everybody's clocks — the person, from–to (or «läuft»), the clocked time in hours and minutes and, where his technician type counts less, the
 * factor (ruling 46) — with every correction kept beneath its clock: the old times, who, when and
 * why (check 31). «Korrigieren» (D21) on a stopped clock, always with a reason; the desk role and
 * the manager write (`service_orders`), never on a frozen order. A running clock is not corrected:
 * the slice page's table 3.5 says «Stopped» (the click dummy draws it running; the page wins). No
 * price (decision 7).
 */
export function WorkTimeTab({
  order,
  canWrite,
  frozen,
  turns,
  onOrder,
  onReload,
}: {
  order: ServiceOrderRead
  canWrite: boolean
  frozen: boolean
  /** «Abschluss»: «Erledigt für» takes its turn among the page's changes (KAN-1686). */
  turns?: ChangeTurns
  /** KAN-1005: «Erledigt für» answers the whole order (it moves its version). */
  onOrder?: (order: ServiceOrderRead) => void
  onReload?: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [correcting, setCorrecting] = useState<OrderClockRead | null>(null)
  const [doneFor, setDoneFor] = useState<ServiceOrderPositionRead | null>(null)
  const [adding, setAdding] = useState<ServiceOrderPositionRead | null>(null)
  const clocks = useOrderClocks(order.id)
  const reload = () => void queryClient.invalidateQueries({ queryKey: orderClocksKey(order.id) })
  // ADR-061: an action blocked by the entity's state is shown disabled with the reason; a role that
  // may not write does not see it (ADR-104). The server says the same (frozen, `…_clock_running`).
  const blockedReason = (clock: OrderClockRead): string | null =>
    frozen ? t('serviceOrder.actions.frozen') : clock.stoppedAt ? null : t('apiRefusal.reasons.service_order_clock_running')

  // KAN-1005 (ruling 211): «Erledigt für» on an open labour position, «Zeit nachtragen» on any; a
  // frozen order shows both disabled with the reason (ADR-061), a stopped job refuses on the server.
  const frozenReason = frozen ? t('serviceOrder.actions.frozen') : null
  const doneLine = (position: ServiceOrderPositionRead): string =>
    position.state !== 'done' || !position.doneAt
      ? t('serviceOrder.workTime.open')
      : position.doneRecordedByLabel
        ? `${t('serviceOrder.workTime.doneFor', {
            by: position.doneByLabel ?? '—',
            recordedBy: position.doneRecordedByLabel,
            at: zurichDateTime(position.doneAt),
          })}${position.doneReason ? ` · ${t('serviceOrder.history.reason', { reason: position.doneReason })}` : ''}`
        : t('serviceOrder.workTime.done', { by: position.doneByLabel ?? '—', at: zurichDateTime(position.doneAt) })

  const positions = order.jobs.flatMap((job) =>
    job.positions.filter((position) => LABOUR.has(position.kind)).map((position) => ({ job, position })),
  )

  return (
    <Paper withBorder radius="md" p="lg" data-testid="work-time-tab">
      <Group gap="xs" mb="md">
        <Clock size={18} aria-hidden />
        <Text fw={600}>{t('serviceOrder.workTime.title')}</Text>
      </Group>
      {clocks.isPending ? (
        <Loader size="sm" />
      ) : clocks.isError ? (
        <Alert color="red">{t('serviceOrder.workTime.loadError')}</Alert>
      ) : positions.length === 0 ? (
        <Text c="dimmed">{t('serviceOrder.workTime.noLabour')}</Text>
      ) : (
        <Stack gap="md">
          {positions.map(({ job, position }) => {
            const own = clocks.data.filter((clock) => clock.positionId === position.id)
            const clocked = own.reduce((sum, clock) => sum + Number(clock.clockedMinutes), 0)
            const counted = own.reduce((sum, clock) => sum + Number(clock.countedMinutes), 0)
            const summary = [
              jobTitle(t, job),
              position.time
                ? t('workshop.job.offered', {
                    time: formatLabourTime(t, position.time.quantity, position.time.unit),
                  })
                : null,
              t('workshop.job.clocked', { time: clockDuration(t, clocked) }),
              t('workshop.job.counted', { time: clockDuration(t, counted) }),
            ].filter(Boolean)
            return (
              <Stack key={position.id} gap={4} pb="sm" style={{ borderBottom: `1px solid ${slate[1]}` }} data-testid="work-time-position">
                <Text size="sm" fw={600}>
                  {position.text}
                </Text>
                <Text size="xs" c="dimmed">
                  {summary.join(' · ')}
                </Text>
                <Group gap="xs" wrap="nowrap" justify="space-between">
                  <Text size="xs" data-testid="work-time-done">
                    {doneLine(position)}
                  </Text>
                  {canWrite && (
                    <Group gap="xs" wrap="nowrap">
                      {position.state !== 'done' && (
                        <Tooltip label={frozenReason} disabled={frozenReason === null}>
                          <span>
                            <Button size="compact-xs" variant="default" disabled={frozenReason !== null}
                              onClick={() => setDoneFor(position)}>
                              {t('serviceOrder.workTime.doneForAction')}
                            </Button>
                          </span>
                        </Tooltip>
                      )}
                      <Tooltip label={frozenReason} disabled={frozenReason === null}>
                        <span>
                          <Button size="compact-xs" variant="default" disabled={frozenReason !== null}
                            onClick={() => setAdding(position)}>
                            {t('serviceOrder.workTime.addTime')}
                          </Button>
                        </span>
                      </Tooltip>
                    </Group>
                  )}
                </Group>
                {own.map((clock) => (
                  <Stack key={clock.id} gap={2} data-testid="work-time-clock">
                    <Group gap="xs" wrap="nowrap">
                      <Text size="sm">
                        {[
                          clock.userLabel,
                          clock.stoppedAt ? span(clock.startedAt, clock.stoppedAt) : `${zurichDateTime(clock.startedAt)}–${t('workshop.myTimes.running')}`,
                          clockDuration(t, clock.clockedMinutes),
                          clock.countedTimeFactor !== null && Number(clock.countedTimeFactor) !== 1
                            ? t('serviceOrder.workTime.factor', { percent: formatNumber(Number(clock.countedTimeFactor) * 100, 0) })
                            : null,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </Text>
                      {canWrite && (
                        <Tooltip label={blockedReason(clock)} disabled={blockedReason(clock) === null}>
                          <span>
                            <Button size="compact-xs" variant="default" disabled={blockedReason(clock) !== null}
                              onClick={() => setCorrecting(clock)}>
                              {t('workshop.myTimes.correct')}
                            </Button>
                          </span>
                        </Tooltip>
                      )}
                    </Group>
                    {clock.recordedByLabel && clock.recordedAt && (
                      <Text size="xs" c="dimmed" data-testid="work-time-added">
                        {t('serviceOrder.workTime.added', { by: clock.recordedByLabel, at: zurichDateTime(clock.recordedAt) })}
                        {clock.recordedReason ? ` · ${t('serviceOrder.history.reason', { reason: clock.recordedReason })}` : ''}
                      </Text>
                    )}
                    {clock.corrections.map((correction) => (
                      <Text key={correction.id} size="xs" c="dimmed" data-testid="work-time-correction">
                        {t('serviceOrder.workTime.corrected', {
                          from: span(correction.oldStartedAt, correction.oldStoppedAt),
                          to: span(correction.newStartedAt, correction.newStoppedAt),
                          by: correction.correctedByLabel,
                          at: zurichDateTime(correction.correctedAt),
                        })}
                        {correction.reason ? ` · ${t('serviceOrder.history.reason', { reason: correction.reason })}` : ''}
                      </Text>
                    ))}
                  </Stack>
                ))}
              </Stack>
            )
          })}
        </Stack>
      )}
      <CorrectClockDialog
        opened={correcting !== null}
        clock={correcting}
        path={correcting ? `/service-orders/${order.id}/clocks/${correcting.id}/corrections` : ''}
        requireReason
        withDates
        onClose={() => setCorrecting(null)}
        onSaved={() => {
          setCorrecting(null)
          reload()
          // KAN-1266: a corrected clock opens the position's time to bill again (decision 81).
          onReload?.()
        }}
        onReload={reload}
      />
      <DoneForDialog
        order={order}
        position={doneFor}
        turns={turns}
        onClose={() => setDoneFor(null)}
        onOrder={(updated) => {
          setDoneFor(null)
          onOrder?.(updated)
          reload()
        }}
        onReload={() => onReload?.()}
      />
      <AddTimeDialog
        order={order}
        position={adding}
        onClose={() => setAdding(null)}
        onSaved={() => {
          setAdding(null)
          reload()
          // The order's time to bill opens again and its workshop status follows (decision 81).
          onReload?.()
        }}
        onReload={reload}
      />
    </Paper>
  )
}
