import type { ReactNode } from 'react'
import { Alert, Button, Stack } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { PhoneNoticeInSight, semantic } from '@nexotec/ui-kit'
import { apiRefusalText, asksToReload } from '../../../shared/apiRefusal'
import { useSessionNotice } from '../../../shared/sessionDuties'
import { jobTitleOf } from '../jobTitle'
import { useRefusedChanges, type RefusedChange } from './jobChanges'
import { workshopKeys } from './workshopTime'

/** The job on the screen, whose own dialog may be saying its refusal already. */
interface OnScreen {
  jobId: string
  inDialog: boolean
}

/**
 * KAN-1702 (ADR-NEW-1702) — the phone's one notice slot (ADR-084): the session's notices, and below them
 * every change of a job that was refused or never answered, on whichever screen the technician is by then.
 * A refusal is no fact of the session: it names its button and its job, leads there, and he closes it.
 * It stays in sight under the header while the screen scrolls.
 */
export function usePhoneNotice(onScreen?: OnScreen): ReactNode | undefined {
  const session = useSessionNotice()
  const refused = useRefusedChanges().filter(
    ({ change }) => !(onScreen?.inDialog && change.job.jobId === onScreen.jobId),
  )
  if (refused.length === 0) return session
  return (
    <>
      {session}
      <PhoneNoticeInSight>
        {refused.map((entry) => (
          <Refused key={entry.id} {...entry} here={entry.change.job.jobId === onScreen?.jobId} />
        ))}
      </PhoneNoticeInSight>
    </>
  )
}

function Refused({ change, error, dismiss, here }: RefusedChange & { here: boolean }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { job } = change
  const subject = [job.plate ?? job.orderNumber, jobTitleOf(t, job), change.positionText].filter(Boolean).join(' · ')
  const reload = () => {
    dismiss()
    void queryClient.invalidateQueries({ queryKey: workshopKeys.all })
  }
  return (
    <Alert
      color="red"
      role="alert"
      radius={0}
      // The kit's own surface: Mantine's is translucent, and the page scrolls through behind it.
      styles={{
        root: { background: semantic.destructive.surface, borderBottom: `1px solid ${semantic.destructive.border}` },
        title: { color: semantic.destructive.ink },
        closeButton: { color: semantic.destructive.ink },
      }}
      title={t('workshop.refused.title', { pressed: change.pressed(t), subject })}
      withCloseButton
      closeButtonLabel={t('common.dismiss')}
      onClose={dismiss}
      data-testid="workshop-refused"
    >
      <Stack gap="xs" align="flex-start">
        <span>{apiRefusalText(t, error, change.fallbackKey)}</span>
        {!here ? (
          // Opened, the job is read again: he sees whether an unanswered change was saved.
          <Button size="xs" variant="default" onClick={() => navigate(`/workshop/jobs/${job.jobId}`)}>
            {t('workshop.refused.open')}
          </Button>
        ) : (
          asksToReload(error) && (
            <Button size="xs" variant="default" onClick={reload}>
              {t('serviceOrder.reload')}
            </Button>
          )
        )}
      </Stack>
    </Alert>
  )
}
