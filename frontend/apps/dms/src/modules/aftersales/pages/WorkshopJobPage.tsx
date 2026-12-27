import { useState } from 'react'
import { Alert, Button, Card, Group, Loader, Stack, Text, Title } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { Clock, Info, ShieldAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { Badge, FormDialog, PhoneShell, semantic } from '@nexotec/ui-kit'
import { ApiError, api, NoAnswerError } from '../../../api/client'
import type {
  ClockRead,
  ClockStarted,
  ClockStopped,
  PositionDoneRead,
  WorkshopJobRead,
  WorkshopPositionRead,
} from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { closeOnly } from '../../../shared/closeOnly'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { CorrectClockDialog } from '../components/CorrectClockDialog'
import { OrderNotReadAgain } from '../components/OrderNotReadAgain'
import { RefusalAlert } from '../components/order-detail/RefusalAlert'
import { carNameBesidePlate } from '../carName'
import { jobTitleOf } from '../jobTitle'
import { WarningLine } from '../phone/JobCard'
import { PhoneMenu } from '../phone/PhoneMenu'
import { forgetChanges, useClockChange, useRefusedChanges, type JobChange } from '../phone/jobChanges'
import { usePhoneNotice } from '../phone/PhoneNotice'
import { useOrderChange } from '../phone/useOrderChange'
import { clockDateTime, clockDuration, clockTime, isToday, workshopKeys } from '../phone/workshopTime'
import { formatDocumentTitle } from '../../../shared/documentTitle'
import { formatLabourTime } from '../serviceOrderOptions'
import { formatNumber } from '../../../shared/format'
import { LIVE_QUERY } from '../../../api/queryClient'

type ColleaguesAsked = { position: WorkshopPositionRead; names: string }

/** Check 28: a colleague is clocked on the position, so «Fertig» asks first, naming them. */
const colleaguesNamed = (error: unknown): string | null =>
  error instanceof ApiError && error.details?.reason === 'service_order_position_colleague_clocked'
    ? ((error.details.people as Array<{ label: string }> | undefined) ?? []).map((person) => person.label).join(', ')
    : null

/**
 * P2, a job on the phone (KAN-814 part 4b; the slice page, sections 3.3, 3.5 and 4): per labour
 * position start and stop his clock, «Fertig» and «Wieder öffnen» (checks 26–29), who else works
 * on it, the offered, counted and clocked time — never a price (decision 7, check 25) — and his
 * clocks of today on the job with «Korrigieren» (check 30). A refusal says why in one sentence.
 *
 * A clock is clocked per labour position (part 1), so the design's one Start/Stop per job is
 * one per position here. The car's current plate heads the screen, the car in the house or not
 * (ADR-361, KAN-1129 PR-4c; a car not here also says so); the notifications of «done», «corrected» and «job stopped» open this screen.
 * KAN-888: while the order's failed check is open, «Kontrolle nicht bestanden» with the note in full,
 * who and when — the notice of the fail opens this screen and carries only the note's start.
 * KAN-1690: «Fertig» and «Wieder öffnen» take turns, one for all the order's jobs (`useOrderChange`).
 * KAN-1702: what was refused stands under the header of every screen of the phone (`usePhoneNotice`).
 */
export function WorkshopJobPage() {
  const { jobId = '' } = useParams()
  // A refusal leads from one job straight to another: nothing of the first one stays on the screen.
  return <JobScreen key={jobId} jobId={jobId} />
}

function JobScreen({ jobId }: { jobId: string }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { user } = useAuth()
  // A clock and a change of the order may be on their way at once: each kind keeps its own key.
  const clockKey = useIdempotencyKey()
  const changeKey = useIdempotencyKey()
  const [stoppedElsewhere, setStoppedElsewhere] = useState<ClockRead | null>(null)
  const [asked, setAsked] = useState<ColleaguesAsked | null>(null)
  const [correcting, setCorrecting] = useState<ClockRead | null>(null)

  const job = useQuery({
    queryKey: workshopKeys.job(jobId),
    queryFn: () => api.get<WorkshopJobRead>(`/technician/jobs/${jobId}`),
    ...LIVE_QUERY,
    refetchOnWindowFocus: true,
  })
  const reload = () => void queryClient.invalidateQueries({ queryKey: workshopKeys.all })
  const order = useOrderChange(job)
  const clocks = useClockChange()
  const refusedHere = useRefusedChanges().filter(({ change }) => change.job.jobId === jobId)
  // A 403 or 404 takes the job off the screen, a reading that merely failed does not (KAN-1719).
  const closed = job.error instanceof ApiError && (job.error.status === 403 || job.error.status === 404)
  // A dialog says its own refusal; the others wait behind it.
  const notice = usePhoneNotice({ jobId, inDialog: !closed && (asked !== null || correcting !== null) })
  const show = async (next: WorkshopJobRead) => {
    await order.show(next)
    void queryClient.invalidateQueries({ queryKey: workshopKeys.today })
  }

  const named = (key: string, positionText: string, pressed: JobChange['pressed']): JobChange => ({
    key, positionText, pressed, job: job.data!, fallbackKey: 'workshop.job.actionFailed',
  })

  const clockTo = (change: JobChange, post: () => Promise<void>) => {
    forgetChanges(queryClient, jobId)
    const send = async () => {
      try {
        await post()
        clockKey.renew()
      } catch (err) {
        // The clock may run, or stand, all the same (KAN-1719): what the screen shows is read again.
        if (err instanceof NoAnswerError) void job.refetch()
        throw err
      }
    }
    clocks.send({ ...change, send }).catch(() => {}) // said by `usePhoneNotice`
  }

  const start = (position: WorkshopPositionRead) =>
    clockTo(named(`start:${position.id}`, position.text, (words) => words('workshop.job.start')), async () => {
      const path = `/technician/positions/${position.id}/clock`
      const started = await api.post<ClockStarted>(path, {}, clockKey.headers([path]))
      setStoppedElsewhere(started.stoppedClock && started.stoppedClock.jobId !== jobId ? started.stoppedClock : null)
      await show(started.job)
    })

  const stop = (clock: ClockRead) => {
    const pressed = (words: TFunction) => words('workshop.job.stop', { time: clockTime(clock.startedAt) })
    clockTo(named(`stop:${clock.positionId}`, clock.positionText, pressed), async () => {
      const path = `/technician/clocks/${clock.id}/stop`
      const stopped = await api.post<ClockStopped>(path, {}, clockKey.headers([path]))
      await show(stopped.job)
    })
  }

  const done = (position: WorkshopPositionRead, confirmWhileClocked = false) =>
    order.change({
      ...named(`done:${position.id}`, position.text, (words) => words('workshop.job.done')),
      send: async (version) => {
        const path = `/technician/positions/${position.id}/done`
        const body = { confirmWhileClocked }
        try {
          const answer = await api.post<PositionDoneRead>(path, body, {
            'If-Match': String(version),
            ...changeKey.headers([path, body]),
          })
          changeKey.renew()
          setAsked(closeOnly(asked))
          await show(answer.job)
        } catch (err) {
          // Asked here while he is on the job. Until he answers it, the position is not done: gone from
          // the job, he reads that like any refusal (KAN-1702).
          const names = colleaguesNamed(err)
          if (names !== null) setAsked({ position, names })
          throw err
        }
      },
    })

  const reopen = (position: WorkshopPositionRead) =>
    order.change({
      ...named(`reopen:${position.id}`, position.text, (words) => words('workshop.job.reopen')),
      send: async (version) => {
        const path = `/technician/positions/${position.id}/reopen`
        const answer = await api.post<WorkshopJobRead>(path, {}, { 'If-Match': String(version), ...changeKey.headers([path]) })
        changeKey.renew()
        await show(answer)
      },
    })

  const correctionKey = correcting && `correct:${correcting.id}`
  const correct = (clock: ClockRead, send: () => Promise<void>) => {
    const change = named(`correct:${clock.id}`, clock.positionText, (words) => words('workshop.myTimes.correct'))
    forgetChanges(queryClient, jobId, change.key)
    return clocks.send({ ...change, fallbackKey: 'workshop.correct.failed', send })
  }

  const back = { label: t('workshop.back'), onClick: () => navigate('/workshop') }

  if (!job.data || closed) {
    return (
      <PhoneShell title={t('workshop.title')} documentTitle={formatDocumentTitle(t, t('workshop.title'))} back={back} actions={<PhoneMenu />} notice={notice}>
        {job.isPending ? (
          <Loader size="sm" />
        ) : (
          <Alert color="red" role="alert">
            <Stack gap="xs" align="flex-start">
              <span>{t('workshop.job.loadError')}</span>
              {!closed && (
                <Button size="xs" variant="default" loading={job.isFetching} onClick={() => void job.refetch()}>
                  {t('serviceOrder.reload')}
                </Button>
              )}
            </Stack>
          </Alert>
        )}
      </PhoneShell>
    )
  }

  const data = job.data
  const frozenSentence =
    data.orderState === 'ready_for_billing'
      ? t('workshop.job.readyForBilling')
      : data.orderState === 'cancelled'
        ? t('workshop.job.cancelled')
        : null
  const mine = data.myRunningClock
  const myToday = data.myClocks.filter((clock) => isToday(clock.startedAt))
  const parts = data.positions.filter((position) => position.kind === 'article')
  // KAN-942: the plate stands in the title; the VIN beside the car unless its name is the VIN already.
  const carName = carNameBesidePlate(data.vehicleLabel, data.plate)
  const vin = data.vehicleVin && !carName.includes(data.vehicleVin) ? data.vehicleVin : null
  const title = [data.plate, jobTitleOf(t, data)].filter(Boolean).join(' · ')

  return (
    <PhoneShell title={title} documentTitle={formatDocumentTitle(t, title)} back={back} actions={<PhoneMenu />} notice={notice}>
      <Stack gap="md">
        <Text size="sm" c="dimmed" data-testid="workshop-job-subline">
          {[carName, vin, data.orderNumber].filter(Boolean).join(' · ')}
        </Text>
        {data.stopped ? (
          <WarningLine>{t('workshop.card.stopped')}</WarningLine>
        ) : (
          data.answerState !== 'accepted' && <WarningLine>{t('workshop.card.notAccepted')}</WarningLine>
        )}
        {data.failedCheck && (
          <Alert color="red" icon={<ShieldAlert size={16} aria-hidden />} title={t('workshop.job.checkFailed')}
            data-testid="workshop-check-failed">
            <Stack gap={4}>
              <Text size="sm" style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }} data-testid="workshop-check-failed-note">
                {data.failedCheck.note}
              </Text>
              <Text size="xs" c="dimmed">
                {t('workshop.job.checkFailedBy', {
                  who: data.failedCheck.checkedByLabel,
                  when: clockDateTime(data.failedCheck.checkedAt, locale),
                })}
              </Text>
            </Stack>
          </Alert>
        )}
        {!data.carHere && <WarningLine>{t('workshop.card.carNotHere')}</WarningLine>}
        {frozenSentence && <WarningLine>{frozenSentence}</WarningLine>}
        {mine && mine.jobId !== data.jobId && (
          <Alert color="blue" icon={<Clock size={16} aria-hidden />} data-testid="workshop-running-elsewhere">
            {t('workshop.job.elsewhere', { time: clockTime(mine.startedAt), order: mine.orderNumber, position: mine.positionText })}
          </Alert>
        )}
        {stoppedElsewhere && (
          <Alert color="blue" icon={<Info size={16} aria-hidden />} withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setStoppedElsewhere(null)}
            data-testid="workshop-stopped-elsewhere">
            {t('workshop.job.stoppedElsewhere', { order: stoppedElsewhere.orderNumber, position: stoppedElsewhere.positionText })}
          </Alert>
        )}
        {job.isError && <OrderNotReadAgain loading={job.isFetching} onReload={() => void job.refetch()} />}

        {data.positions.map((position) =>
          position.kind === 'article' ? null : position.kind === 'text' ? (
            <Card key={position.id} withBorder padding="md" data-testid="workshop-note">
              <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
                {t('workshop.job.note')}
              </Text>
              <Text size="sm">{position.text}</Text>
            </Card>
          ) : (
            <PositionCard
              key={position.id}
              position={position}
              myClock={mine && mine.positionId === position.id ? mine : null}
              me={user?.id ?? ''}
              busy={[clocks.saving, order.saving]}
              // An unanswered question about a colleague comes first; no other one replaces it.
              changePending={order.pending || asked !== null}
              onStart={() => start(position)}
              onStop={(clock) => stop(clock)}
              onDone={() => done(position)}
              onReopen={() => reopen(position)}
            />
          ),
        )}

        {parts.length > 0 && (
          // KAN-964 PR-7 (P7, check 124): the parts of the job with number and quantity, never a price.
          <Card withBorder padding="md" data-testid="workshop-parts">
            <Title order={2} size="h5" c="dimmed" tt="uppercase" mb="xs">
              {t('workshop.job.parts')}
            </Title>
            <Stack gap={6}>
              {parts.map((position) => (
                <Group key={position.id} justify="space-between" wrap="nowrap" align="flex-start" data-testid="workshop-part">
                  <Stack gap={0} style={{ flex: 1, minWidth: 0 }}>
                    <Text size="sm" fw={500}>
                      {position.text}
                    </Text>
                    <Text size="xs" c="dimmed" ff="monospace">
                      {position.article?.number}
                    </Text>
                  </Stack>
                  <Text size="sm" style={{ whiteSpace: 'nowrap' }}>
                    {position.quantity != null ? formatNumber(Number(position.quantity)) : ''}
                    {position.article?.unit ? ` ${position.article.unit}` : ''}
                  </Text>
                </Group>
              ))}
            </Stack>
          </Card>
        )}

        <Stack gap="xs">
          <Title order={2} size="h5" c="dimmed" tt="uppercase">
            {t('workshop.myTimes.heading')}
          </Title>
          {myToday.length === 0 ? (
            <Text size="sm" c="dimmed">
              {t('workshop.myTimes.none')}
            </Text>
          ) : (
            myToday.map((clock) => (
              <Group key={clock.id} justify="space-between" wrap="nowrap" data-testid="workshop-my-clock">
                <Text size="sm" style={{ flex: 1, minWidth: 0 }}>
                  {clock.positionText} · {clockTime(clock.startedAt)}–
                  {clock.stoppedAt ? clockTime(clock.stoppedAt) : t('workshop.myTimes.running')}
                  {clock.stoppedAt ? ` · ${clockDuration(t, clock.clockedMinutes)}` : ''}
                </Text>
                {clock.stoppedAt && (
                  <Button size="xs" variant="default" style={{ flexShrink: 0 }} onClick={() => setCorrecting(clock)}>
                    {t('workshop.myTimes.correct')}
                  </Button>
                )}
              </Group>
            ))
          )}
        </Stack>
      </Stack>

      <FormDialog
        opened={asked !== null}
        onClose={() => {
          setAsked(null)
          forgetChanges(queryClient, jobId)
        }}
        title={t('workshop.job.colleagueTitle')}
        onSubmit={() => {
          if (asked) done(asked.position, true)
        }}
        submitLabel={t('workshop.job.colleagueConfirm')}
        cancelLabel={t('common.cancel')}
        submitting={asked !== null && order.saving === `done:${asked.position.id}`}
        destructive
      >
        {asked && (
          <Stack>
            <Text size="sm">{t('workshop.job.colleagueText', { names: asked.names })}</Text>
            {refusedHere
              .filter(({ error }) => colleaguesNamed(error) === null)
              .map(({ id, change, error, dismiss }) => (
                <RefusalAlert key={id} error={error} fallbackKey={change.fallbackKey} onReload={() => { dismiss(); reload() }} />
              ))}
          </Stack>
        )}
      </FormDialog>

      <CorrectClockDialog
        opened={correcting !== null}
        clock={correcting}
        path={correcting ? `/technician/clocks/${correcting.id}/corrections` : ''}
        requireReason={false}
        send={(post) => (correcting ? correct(correcting, post) : post())}
        onClose={() => {
          if (correctionKey) forgetChanges(queryClient, jobId, correctionKey)
          setCorrecting(closeOnly(correcting))
        }}
        onSaved={() => {
          setCorrecting(closeOnly(correcting))
          reload()
        }}
        onReload={reload}
      />
    </PhoneShell>
  )
}

function PositionCard({
  position,
  myClock,
  me,
  busy,
  changePending,
  onStart,
  onStop,
  onDone,
  onReopen,
}: {
  position: WorkshopPositionRead
  myClock: ClockRead | null
  me: string
  /** What is being saved: a clock, a change of the order. */
  busy: (string | null)[]
  /** Another change of the order comes first (KAN-1690): «Fertig» and «Wieder öffnen» wait. */
  changePending: boolean
  onStart: () => void
  onStop: (clock: ClockRead) => void
  onDone: () => void
  onReopen: () => void
}) {
  const { t } = useTranslation()
  const isDone = position.state === 'done'
  const others = position.clockedNow.filter((person) => person.userId !== me)
  // The offered time in the unit it was entered in (hours or AW, the slice page 3.3); the clocks'
  // times in hours and minutes, whatever the unit (3.3, check 49).
  const times = [
    position.time
      ? t('workshop.job.offered', {
          time: formatLabourTime(t, position.time.quantity, position.time.unit),
        })
      : null,
    t('workshop.job.counted', { time: clockDuration(t, position.countedMinutes) }),
    t('workshop.job.clocked', { time: clockDuration(t, position.clockedMinutes) }),
  ].filter(Boolean)
  return (
    <Card withBorder padding="md" data-testid="workshop-position" style={myClock ? { borderColor: semantic.success.border } : undefined}>
      <Stack gap={6}>
        <Group gap={6} wrap="wrap">
          <Text fw={600}>{position.text}</Text>
          {/* KAN-1175: «Prüfung nötig» as the desk and the catalogue show it — the work waits for its check. */}
          {position.checkNeeded && <Badge tone="purple">{t('workshop.job.checkBadge')}</Badge>}
        </Group>
        <Text size="sm" c="dimmed">
          {times.join(' · ')}
        </Text>
        {others.length > 0 && (
          <Text size="sm" c="dimmed">
            {t('workshop.job.alsoHere', { names: others.map((person) => person.label).join(', ') })}
          </Text>
        )}
        {isDone ? (
          // KAN-894: the label must never be clipped at phone width (ADR-245): the button keeps
          // its own width and the «Erledigt von …» line wraps beside it.
          <Group justify="space-between" wrap="nowrap" mt={4}>
            <Text size="sm" style={{ flex: 1, minWidth: 0 }} data-testid="workshop-done-by">
              {t('workshop.job.doneBy', {
                name: position.doneByLabel ?? '',
                time: position.doneAt ? clockTime(position.doneAt) : '',
              })}
            </Text>
            <Button
              size="sm"
              variant="default"
              style={{ flexShrink: 0 }}
              loading={busy.includes(`reopen:${position.id}`)}
              disabled={changePending}
              onClick={onReopen}
            >
              {t('workshop.job.reopen')}
            </Button>
          </Group>
        ) : (
          <Group gap="sm" mt={4}>
            {myClock ? (
              <Button size="md" variant="outline" color="red" loading={busy.includes(`stop:${position.id}`)} onClick={() => onStop(myClock)}>
                {t('workshop.job.stop', { time: clockTime(myClock.startedAt) })}
              </Button>
            ) : (
              <Button size="md" loading={busy.includes(`start:${position.id}`)} onClick={onStart}>
                {t('workshop.job.start')}
              </Button>
            )}
            <Button size="md" variant="default" loading={busy.includes(`done:${position.id}`)} disabled={changePending} onClick={onDone}>
              {t('workshop.job.done')}
            </Button>
          </Group>
        )}
      </Stack>
    </Card>
  )
}
