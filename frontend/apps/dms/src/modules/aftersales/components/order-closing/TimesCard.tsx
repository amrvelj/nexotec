import type { Dispatch, ReactNode, SetStateAction } from 'react'
import { Button, Group, NumberInput, Stack, Text } from '@mantine/core'
import { Trans, useTranslation } from 'react-i18next'
import { radius, semantic, slate, typography } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { BillingRead, TimeToBillChoice, TimeToBillChoose, TimeToBillRead } from '../../../../api/types'
import { jobTitleOf } from '../../jobTitle'
import { decimal } from '../../serviceOrderOptions'
import { formatBillMinutes } from '../order-detail/billingTime'
import { useOrderClocks } from '../order-detail/orderClocks'
import { RefusalAlert } from '../order-detail/RefusalAlert'
import { ClosingCard } from './ClosingCard'
import { positionsAboveOffered } from './openPoints'
import type { OrderBilling } from './useOrderBilling'

/** What is typed under «Andere» and not taken yet, per position; `asked` once taken empty. */
export type TypedTimes = Record<string, { minutes: number | ''; asked?: boolean }>

/** One duration as the workshop reads it («1 h 00 min»): one value, so it never breaks across lines (KAN-1234). */
function Duration({ children }: { children?: ReactNode }) {
  return <span style={{ fontFamily: typography.mono.family, whiteSpace: 'nowrap' }}>{children}</span>
}

const timePath = (orderId: string, positionId: string) => `/service-orders/${orderId}/positions/${positionId}/time-to-bill`

/** The most minutes the server takes (`billing.py`, `_MAX_TYPED_MINUTES`: below 100'000). */
const MAX_MINUTES = 99_999.99

/** Takes one choice: a time already chosen is opened first, as the server asks (`service_order_time_to_bill_chosen`). */
async function choose(
  orderId: string,
  time: TimeToBillRead,
  body: TimeToBillChoose,
  version: number,
  accept: (read: BillingRead) => void,
): Promise<BillingRead> {
  const path = timePath(orderId, time.positionId)
  let current = version
  if (time.chosen) {
    const opened = await api.delete<BillingRead>(path, { 'If-Match': String(current) })
    accept(opened)
    current = opened.version
  }
  return api.put<BillingRead>(path, body, { 'If-Match': String(current) })
}

function TimeRow({
  time,
  people,
  above,
  editable,
  draft,
  busy,
  onChoose,
  onReopen,
  onDraft,
}: {
  time: TimeToBillRead
  people: string[]
  above: boolean
  editable: boolean
  draft: TypedTimes[string] | undefined
  busy: string | null
  onChoose: (body: TimeToBillChoose) => void
  onReopen: () => void
  onDraft: (draft: TypedTimes[string] | null) => void
}) {
  const { t } = useTranslation()
  const chosen = time.chosen?.choice ?? null
  const submitting = busy !== null
  const shown = (minutes: string) => formatBillMinutes(t, minutes)
  /** The choice made names the minutes it was made with, which are billed; the server works out
   * today's proposal anew at each read (another billing step, say). */
  const minutesOf = (choice: TimeToBillChoice, proposal: string) => shown(time.chosen?.choice === choice ? time.chosen.minutes : proposal)
  const options: { choice: TimeToBillChoice; label: string }[] = [
    { choice: 'offered', label: t('serviceOrderClosing.times.offered', { time: minutesOf('offered', time.offeredMinutes) }) },
    { choice: 'counted', label: t('serviceOrderClosing.times.counted', { time: minutesOf('counted', time.proposalCountedMinutes) }) },
    ...(time.proposalCountedBeforeFailMinutes != null
      ? [{
          choice: 'counted_before_fail' as const,
          label: t('serviceOrderClosing.times.beforeFail', { time: minutesOf('counted_before_fail', time.proposalCountedBeforeFailMinutes) }),
        }]
      : []),
    {
      choice: 'typed',
      label:
        chosen === 'typed' && time.chosen
          ? t('serviceOrderClosing.times.typedChosen', { time: shown(time.chosen.minutes) })
          : t('serviceOrderClosing.times.typed'),
    },
  ]
  const picked: TimeToBillChoice | null = draft ? 'typed' : chosen
  const pick = (choice: TimeToBillChoice) => {
    if (choice === 'typed') {
      if (!draft) onDraft({ minutes: chosen === 'typed' && time.chosen ? decimal(time.chosen.minutes) : '' })
      return
    }
    // What is typed stays until the other choice is saved (`onChoose`).
    if (choice === chosen) onDraft(null)
    else onChoose({ choice })
  }
  const take = () => {
    if (!draft) return
    if (draft.minutes === '') onDraft({ minutes: '', asked: true })
    else onChoose({ choice: 'typed', minutes: String(draft.minutes) })
  }
  return (
    <Stack
      gap="xs"
      p="sm"
      data-testid={`billing-time-${time.positionId}`}
      style={{ border: `1px solid ${slate[2]}`, borderRadius: radius.lg }}
    >
      <Group justify="space-between" gap="sm">
        <div style={{ flex: '1 1 220px', minWidth: 0 }}>
          <Text size="sm" fw={600}>
            {time.text}
          </Text>
          <Text size="xs" c="dimmed">
            {[jobTitleOf(t, time), ...people].join(' · ')}
          </Text>
          <Text size="xs" c="dimmed">
            <Trans i18nKey="serviceOrderClosing.times.wasOffered" values={{ time: shown(time.offeredMinutes) }} components={{ duration: <Duration /> }} />
            {' · '}
            <Trans i18nKey="serviceOrderClosing.times.wasCounted" values={{ time: shown(time.countedMinutes) }} components={{ duration: <Duration /> }} />
          </Text>
          {time.countedBeforeFailMinutes != null && (
            <Text size="xs" c="dimmed" data-testid={`billing-time-before-fail-${time.positionId}`}>
              <Trans i18nKey="serviceOrderBilling.time.beforeFail" values={{ time: shown(time.countedBeforeFailMinutes) }} components={{ duration: <Duration /> }} />
            </Text>
          )}
        </div>
        {editable ? (
          <Group gap={6} role="group" aria-label={t('serviceOrderClosing.times.group', { position: time.text })}>
            {options.map(({ choice, label }) => (
              <Button
                key={choice}
                size="xs"
                radius="xl"
                variant={picked === choice ? 'light' : 'default'}
                aria-pressed={picked === choice}
                disabled={submitting}
                loading={busy === `${time.positionId}:${choice}`}
                onClick={() => pick(choice)}
              >
                {label}
              </Button>
            ))}
            {/* Its place is kept while nothing is chosen: the pills never move under the press that chooses
                (`e2e-layout/closingTimes.layout.ts`). */}
            <Button
              size="xs"
              variant="subtle"
              disabled={submitting}
              loading={busy === `${time.positionId}:reopen`}
              style={time.chosen ? undefined : { visibility: 'hidden' }}
              onClick={onReopen}
            >
              {t('serviceOrderClosing.times.reopen')}
            </Button>
          </Group>
        ) : (
          <Text size="sm">{options.find((option) => option.choice === chosen)?.label ?? t('serviceOrderBilling.time.notChosen')}</Text>
        )}
      </Group>
      {editable && draft && (
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault()
            take()
          }}
        >
          <Group gap="xs" align="flex-end">
            <NumberInput
              label={t('serviceOrderBilling.time.typedLabel')}
              value={draft.minutes}
              onChange={(value) => onDraft({ minutes: typeof value === 'number' ? value : '' })}
              min={0}
              max={MAX_MINUTES}
              clampBehavior="strict"
              allowNegative={false}
              decimalScale={2}
              size="xs"
              w={140}
              error={draft.asked ? t('serviceOrderBilling.time.typedMissing') : undefined}
              data-testid={`billing-time-typed-${time.positionId}`}
            />
            <Button type="submit" size="xs" variant="outline" disabled={submitting} loading={busy === `${time.positionId}:typed`}>
              {t('serviceOrderBilling.time.take')}
            </Button>
          </Group>
        </form>
      )}
      {above && (
        <Text size="xs" style={{ color: semantic.warning.ink }} data-testid={`billing-time-above-${time.positionId}`}>
          {t('serviceOrderClosing.times.above')}
        </Text>
      )}
    </Stack>
  )
}

/**
 * KAN-1266 — «Zeit zu verrechnen» (KAN-816, table 3.3): per labour position by time the offered time,
 * the counted one as the server proposes it, or another one typed in minutes. Nothing is chosen for
 * the user; a press is saved at once, «Andere» once it is taken; the other presses wait for it,
 * disabled. «Wahl öffnen» sets a choice aside, which unlocks the position's time (decisions 68, 73).
 * More counted than offered is a hint.
 */
export function TimesCard({
  number,
  orderId,
  billing,
  editable,
  typed,
  onTyped,
}: {
  number: number
  orderId: string
  billing: OrderBilling & { billing: BillingRead }
  editable: boolean
  typed: TypedTimes
  onTyped: Dispatch<SetStateAction<TypedTimes>>
}) {
  const { t } = useTranslation()
  const { times, stepMinutes } = billing.billing
  const submitting = billing.busy !== null
  const clocks = useOrderClocks(orderId)
  const above = positionsAboveOffered(billing.billing)
  const draftOf = (positionId: string, draft: TypedTimes[string] | null) =>
    onTyped(({ [positionId]: _was, ...rest }) => (draft ? { ...rest, [positionId]: draft } : rest))
  const all = (choice: 'offered' | 'counted') => {
    const open = times.filter((time) => time.chosen?.choice !== choice)
    if (open.length === 0) {
      onTyped({})
      return
    }
    void billing
      .write(
        'times',
        async (version, accept) => {
          let read = billing.billing
          let current = version
          for (const time of open) {
            read = await choose(orderId, time, { choice }, current, accept)
            accept(read)
            current = read.version
          }
          return read
        },
        `all:${choice}`,
      )
      .then((done) => {
        if (done) onTyped({})
      })
  }
  const open = times.some((time) => !time.chosen || typed[time.positionId])
  const error = billing.errorAt('times')
  return (
    <ClosingCard
      part="times"
      number={number}
      title={t('serviceOrderClosing.times.title')}
      state={open ? 'open' : 'done'}
      aside={
        editable && times.length > 0 ? (
          <Group gap="xs">
            {(['offered', 'counted'] as const).map((choice) => (
              <Button key={choice} size="xs" variant="subtle" disabled={submitting} loading={billing.busy === `all:${choice}`} onClick={() => all(choice)}>
                {t(choice === 'offered' ? 'serviceOrderClosing.times.allOffered' : 'serviceOrderClosing.times.allCounted')}
              </Button>
            ))}
          </Group>
        ) : undefined
      }
    >
      <Text size="sm" c="dimmed">
        {times.length === 0
          ? t('serviceOrderClosing.times.none')
          : stepMinutes != null
            ? t('serviceOrderClosing.times.step', { minutes: stepMinutes })
            : t('serviceOrderClosing.times.noStep')}
      </Text>
      {error !== null && (
        <RefusalAlert error={error} fallbackKey="serviceOrder.saveError" onReload={() => void billing.reload()} onDismiss={billing.clearError} />
      )}
      {times.map((time) => (
        <TimeRow
          key={time.positionId}
          time={time}
          people={[...new Set((clocks.data ?? []).filter((clock) => clock.positionId === time.positionId).map((clock) => clock.userLabel))]}
          above={above.has(time.positionId)}
          editable={editable}
          draft={typed[time.positionId]}
          busy={billing.busy}
          onDraft={(draft) => draftOf(time.positionId, draft)}
          onChoose={(body) =>
            void billing
              .write('times', (version, accept) => choose(orderId, time, body, version, accept), `${time.positionId}:${body.choice}`)
              .then((done) => {
                if (done) draftOf(time.positionId, null)
              })
          }
          onReopen={() =>
            void billing.write(
              'times',
              (version) => api.delete<BillingRead>(timePath(orderId, time.positionId), { 'If-Match': String(version) }),
              `${time.positionId}:reopen`,
            )
          }
        />
      ))}
    </ClosingCard>
  )
}
