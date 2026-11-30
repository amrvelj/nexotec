import { useState } from 'react'
import { Alert, Button, Group, Loader, Paper, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Clock } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { CorrectedClockRead, ServiceOrderRead } from '../../../../api/types'
import { formatNumber } from '../../../../utils/format'
import { zurichDateTime } from '../../../planning'
import { CorrectClockDialog } from '../CorrectClockDialog'
import { clockDuration, clockTime } from '../../phone/workshopTime'

const LABOUR = new Set(['labour_fixed', 'labour_time'])

export const orderClocksKey = (orderId: string) => ['service-order', orderId, 'clocks'] as const

/**
 * D3 «Arbeit & Zeit» (KAN-814 part 4c; the slice page 3.5, checks 31 and 42): per labour position
 * of the order its offered time in its own unit, and everybody's clocks — the person, from–to (or
 * «läuft»), the clocked time in hours and minutes and, where his technician type counts less, the
 * factor (ruling 46) — with every correction kept beneath its clock: the old times, who, when and
 * why (check 31). «Korrigieren» (D21) on a stopped clock, always with a reason; the desk role and
 * the manager write (`service_orders`), never on a frozen order. A running clock is not corrected:
 * the slice page's table 3.5 says «Stopped» (the click dummy draws it running; the page wins). No
 * price (decision 7).
 */
export function WorkTimeTab({ order, canWrite, frozen }: { order: ServiceOrderRead; canWrite: boolean; frozen: boolean }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [correcting, setCorrecting] = useState<CorrectedClockRead | null>(null)
  const clocks = useQuery({
    queryKey: orderClocksKey(order.id),
    queryFn: () => api.get<CorrectedClockRead[]>(`/service-orders/${order.id}/clocks`),
  })
  const reload = () => void queryClient.invalidateQueries({ queryKey: orderClocksKey(order.id) })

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
              job.name,
              position.time
                ? t('workshop.job.offered', {
                    time: `${formatNumber(Number(position.time.quantity), 2)} ${t(`serviceOrder.timeUnit.${position.time.unit}`)}`,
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
                {own.map((clock) => (
                  <Stack key={clock.id} gap={2} data-testid="work-time-clock">
                    <Group gap="xs" wrap="nowrap">
                      <Text size="sm">
                        {[
                          clock.userLabel,
                          `${clockTime(clock.startedAt)}–${clock.stoppedAt ? clockTime(clock.stoppedAt) : t('workshop.myTimes.running')}`,
                          clockDuration(t, clock.clockedMinutes),
                          clock.countedTimeFactor !== null && Number(clock.countedTimeFactor) !== 1
                            ? t('serviceOrder.workTime.factor', { percent: formatNumber(Number(clock.countedTimeFactor) * 100, 0) })
                            : null,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </Text>
                      {canWrite && !frozen && clock.stoppedAt && (
                        <Button size="compact-xs" variant="default" onClick={() => setCorrecting(clock)}>
                          {t('workshop.myTimes.correct')}
                        </Button>
                      )}
                    </Group>
                    {clock.corrections.map((correction) => (
                      <Text key={correction.id} size="xs" c="dimmed" data-testid="work-time-correction">
                        {t('serviceOrder.workTime.corrected', {
                          from: `${clockTime(correction.oldStartedAt)}–${clockTime(correction.oldStoppedAt)}`,
                          to: `${clockTime(correction.newStartedAt)}–${clockTime(correction.newStoppedAt)}`,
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
        onClose={() => setCorrecting(null)}
        onSaved={() => {
          setCorrecting(null)
          reload()
        }}
        onReload={reload}
      />
    </Paper>
  )
}
