import { useState } from 'react'
import { Alert, Button, Group, Modal, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { formatNumber, SpecGrid, useHoldWhileSending } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { WorktimeAbsenceChangeRequest, WorktimeAbsenceRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { ConfirmDialog } from '../../../shared/ConfirmDialog'
import { formatDate } from '../../../shared/format'
import { PageLoading } from '../../../shared/PageLoading'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useSave } from '../../../shared/useSave'
import { absencePath, absenceQuery, worktimeKey } from '../absenceQueries'
import { periodText } from '../period'
import { AbsenceDialog } from './AbsenceDialog'
import { AbsenceHistory } from './AbsenceHistory'
import { AbsenceLabel } from './AbsenceLabel'
import { AbsenceStateBadge } from './AbsenceStateBadge'
import { RefuseDialog } from './RefuseDialog'

type Step = 'change' | 'askChange' | 'askCancellation' | 'withdraw' | 'withdrawChange' | 'refuse' | 'refuseChange'

/**
 * One absence (`?absence=<id>`, where a notification leads; FR-Z-16, FR-Z-19): what it is, what became of
 * it, and what the reader may do now. The server's `may` says which acts there are; no rule is repeated
 * here. A step that asks something stands in place of the dialog and gives way to it again.
 */
export function AbsenceDetail({ dealershipId, absenceId, onClose }: { dealershipId: string; absenceId: string; onClose: () => void }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const query = absenceQuery(dealershipId, absenceId)
  const read = useQuery(query)
  const [step, setStep] = useState<Step | null>(null)
  const { refusal, reloadLabel, submitting, submit } = useSave('worktime.saveError')
  const hold = useHoldWhileSending({ opened: step === null, submitting, onClose })

  const absence = read.data
  const back = () => setStep(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: worktimeKey(dealershipId) })
  const reload = () => {
    back()
    void refresh()
  }
  const saved = (now: WorktimeAbsenceRead) => {
    queryClient.setQueryData(query.queryKey, now)
    back()
    void refresh()
  }
  const act = async (path: string, body?: { reason: string } | WorktimeAbsenceChangeRequest) => {
    if (!absence) return
    saved(await api.post<WorktimeAbsenceRead>(`${absencePath(dealershipId, absence.id)}/${path}`, body, { 'If-Match': String(absence.version) }))
  }

  if (absence && (step === 'change' || step === 'askChange')) {
    return <AbsenceDialog dealershipId={dealershipId} ask={{ kind: step, absence }} onClose={back} onSaved={saved} onReload={reload} />
  }
  if (absence && (step === 'refuse' || step === 'refuseChange')) {
    return (
      <RefuseDialog
        title={t(`worktime.refuse.${step === 'refuse' ? 'title' : absence.openChange?.period ? 'changeTitle' : 'cancellationTitle'}`)}
        onClose={back}
        onReload={reload}
        onRefuse={(reason) => act(step === 'refuse' ? 'refusal' : 'change-request/refusal', { reason })}
      />
    )
  }
  if (absence && (step === 'withdraw' || step === 'askCancellation' || step === 'withdrawChange')) {
    // A request is taken back; an approved absence is called off.
    const question = step === 'withdraw' && absence.state === 'approved' ? 'cancel' : step
    return (
      <ConfirmDialog
        title={t(`worktime.confirm.${question}.title`)}
        body={t(`worktime.confirm.${question}.body`, { period: periodText(t, absence, locale) })}
        actionLabel={t(`worktime.act.${question}`)}
        fallbackKey="worktime.saveError"
        onClose={back}
        onReload={reload}
        onConfirm={() =>
          step === 'withdraw' ? act('withdrawal') : step === 'withdrawChange' ? act('change-request/withdrawal') : act('change-request', { period: null })
        }
      />
    )
  }

  const own = absence?.userId === user?.id
  const days = (count: string | null) => (count === null ? t('worktime.daysUnknown') : formatNumber(Number(count)))
  const by = (name: string, at: string) => `${name}, ${formatDate(at, locale)}`
  const may = absence?.may
  const change = absence?.openChange
  const decided = absence?.state === 'refused' ? 'worktime.detail.refusedBy' : 'worktime.detail.approvedBy'

  return (
    <Modal
      opened
      onClose={hold.close}
      closeButtonProps={hold.closeButtonProps}
      title={absence && !own ? t('worktime.detail.titleOf', { name: absence.userLabel }) : t('worktime.detail.title')}
      size="lg"
    >
      <Stack gap="md">
        {read.isLoading && <PageLoading shape="record" />}
        {read.isError && !absence && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, read.error, 'worktime.loadError')}
          </Alert>
        )}
        {absence && may && (
          <>
            <Group gap="sm">
              <AbsenceLabel label={absence.category} approved={absence.state === 'approved'} />
              <AbsenceStateBadge absence={absence} />
            </Group>
            <SpecGrid
              items={[
                { label: t('worktime.columns.when'), value: periodText(t, absence, locale) },
                { label: t('worktime.columns.days'), value: days(absence.days) },
                { label: t('worktime.detail.enteredBy'), value: by(absence.enteredByName, absence.enteredAt) },
                ...(absence.decidedByName && absence.decidedAt ? [{ label: t(decided), value: by(absence.decidedByName, absence.decidedAt) }] : []),
                ...(absence.refusalReason ? [{ label: t('worktime.reason'), value: absence.refusalReason }] : []),
                ...(absence.note ? [{ label: t('worktime.detail.note'), value: absence.note }] : []),
              ]}
            />
            {change && (
              <Alert color="yellow" title={t(change.period ? 'worktime.state.changeAsked' : 'worktime.state.cancellationAsked')}>
                {change.period && (
                  <Text fz="sm">
                    {t('worktime.detail.changeTo', { period: periodText(t, change.period, locale), dayCount: days(change.days) })}
                  </Text>
                )}
                <Text fz="sm">{by(change.askedByName, change.askedAt)}</Text>
              </Alert>
            )}
            <AbsenceHistory history={absence.history} />
            {may.change && !own && absence.state === 'approved' && (
              <Text fz="sm" c="dimmed">
                {t('worktime.detail.personIsTold', { name: absence.userLabel })}
              </Text>
            )}
          </>
        )}
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={reload} />
        {hold.noAnswer}
        <Group justify="flex-end">
          <Button variant="default" onClick={hold.close} disabled={hold.stillSubmitting}>
            {t('common.overlay.close')}
          </Button>
          {may?.change && (
            <Button variant="default" onClick={() => setStep('change')}>
              {t('worktime.act.change')}
            </Button>
          )}
          {may?.askChange && (
            <Button variant="default" onClick={() => setStep('askChange')}>
              {t('worktime.act.askChange')}
            </Button>
          )}
          {may?.askCancellation && (
            <Button variant="default" onClick={() => setStep('askCancellation')}>
              {t('worktime.act.askCancellation')}
            </Button>
          )}
          {may?.withdraw && (
            <Button variant="default" onClick={() => setStep('withdraw')}>
              {t(absence?.state === 'approved' ? 'worktime.act.cancel' : 'worktime.act.withdraw')}
            </Button>
          )}
          {may?.withdrawChange && (
            <Button variant="default" onClick={() => setStep('withdrawChange')}>
              {t('worktime.act.withdrawChange')}
            </Button>
          )}
          {(may?.decide || may?.decideChange) && (
            <>
              <Button variant="default" onClick={() => setStep(may.decide ? 'refuse' : 'refuseChange')}>
                {t('worktime.act.refuse')}
              </Button>
              <Button loading={submitting} onClick={() => void submit(() => act(may.decide ? 'approval' : 'change-request/approval'))}>
                {t(`worktime.act.${may.decide ? 'approve' : change?.period ? 'approveChange' : 'approveCancellation'}`)}
              </Button>
            </>
          )}
        </Group>
      </Stack>
    </Modal>
  )
}
