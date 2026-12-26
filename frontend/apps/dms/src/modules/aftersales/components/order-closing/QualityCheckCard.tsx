import { useId, useState } from 'react'
import { Alert, Anchor, Button, Group, Stack, Text, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { semantic } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { QualityCheckCreate, ServiceOrderRead } from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import { countedLabour } from '../../serviceOrderDueStep'
import { RefusalAlert } from '../order-detail/RefusalAlert'
import { ClosingCard } from './ClosingCard'
import { QualityCheckList } from './QualityCheckList'
import { NO_CHECK, type CheckDraft } from './checkDraft'
import type { ChangeTurns } from './useOrderBilling'

/**
 * D10 «Qualitätskontrolle» (KAN-815; the slice page, section 3.6) as a card of «Abschluss» (KAN-1266):
 * passed, or not passed with a note — the note is required on a fail and said beside the field, never a
 * held-back button (`ui-forms.md`). Offered once the work is done and a position needs it, else why
 * not (`qualityCheckRefusal`, the server's). Somebody who clocked on the order (`qualityCheckSelf`)
 * is asked for a reason and told the check is shown as «Selbstkontrolle» (ruling 227, KAN-1103);
 * without one the server refuses (check 33). Every check stays listed (check 34).
 */
export function QualityCheckCard({
  number,
  order,
  turns,
  open,
  canWrite,
  draft,
  onDraft,
  onSaved,
  onReload,
  onToOrder,
}: {
  number: number
  order: ServiceOrderRead
  /** The page's changes take turns (KAN-1686): the check waits for the others, and they for it. */
  turns: ChangeTurns
  /** The check holds «Rechnungsbereit» (the server's review). */
  open: boolean
  canWrite: boolean
  draft: CheckDraft
  onDraft: (draft: CheckDraft) => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
  onToOrder: () => void
}) {
  const { t } = useTranslation()
  const { user } = useAuth()
  const idempotency = useIdempotencyKey()
  const [asked, setAsked] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const refusal = order.qualityCheckRefusal ?? null
  const due = refusal === null
  const selfCheck = order.qualityCheckSelf === true
  const failed = order.qualityCheckFailed === true
  const checks = order.qualityChecks ?? []
  const needed = countedLabour(order).filter((position) => position.checkNeeded)
  // A position opened again after a passed check: the review holds nothing for the check yet, and
  // once the work is done again a new one is asked.
  const workOpen = refusal === 'service_order_check_work_not_done'
  const checkAhead = open || (workOpen && needed.length > 0)
  const waits = turns.pending && turns.busy !== 'check'
  const waitsId = useId()
  const missing = {
    result: draft.result === null,
    note: draft.result === 'failed' && draft.note.trim() === '',
    reason: selfCheck && draft.selfCheckReason.trim() === '',
  }

  const save = async () => {
    if (missing.result || missing.note || missing.reason) {
      setAsked(true)
      return
    }
    setError(null)
    try {
      const body: QualityCheckCreate = { passed: draft.result === 'passed' }
      if (draft.note.trim()) body.note = draft.note.trim()
      if (selfCheck) body.selfCheckReason = draft.selfCheckReason.trim()
      const path = `/service-orders/${order.id}/quality-checks`
      await turns.takeTurn('check', async () => {
        const updated = await api.post<ServiceOrderRead>(path, body, {
          'If-Match': String(order.version),
          ...idempotency.headers([path, body]),
        })
        idempotency.renew()
        setAsked(false)
        onDraft(NO_CHECK)
        onSaved(updated)
      })
    } catch (err) {
      setError(err)
    }
  }

  return (
    <ClosingCard part="check" number={number} title={t('serviceOrder.qualityCheck.title')} state={failed ? 'failed' : checkAhead ? 'open' : 'done'}>
      {needed.length > 0 && (
        <Text size="sm" data-testid="quality-check-needed">
          {t('serviceOrderClosing.check.needed', {
            positions: needed
              .map((position) =>
                position.doneByLabel ? t('serviceOrderClosing.check.position', { position: position.text, who: position.doneByLabel }) : position.text,
              )
              .join(', '),
          })}
        </Text>
      )}
      {failed && !due && (
        <Text size="sm" style={{ color: semantic.warning.ink }} data-testid="quality-check-rework">
          {t('serviceOrderClosing.check.rework')}{' '}
          <Anchor component="button" type="button" size="sm" onClick={onToOrder}>
            {t('serviceOrderClosing.toOrder')}
          </Anchor>
        </Text>
      )}
      {!due && !failed && (
        <Text size="sm" c="dimmed" data-testid="quality-check-refusal">
          {t(`serviceOrder.qualityCheck.refusal.${workOpen && !checkAhead ? 'service_order_check_not_needed' : refusal}`)}
        </Text>
      )}
      {due && canWrite && (
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault()
            void save()
          }}
        >
          <Stack gap="sm" align="flex-start">
            {user && (
              <Text size="xs" c="dimmed">
                {t('serviceOrderClosing.check.checker', { name: `${user.firstName} ${user.lastName}` })}
              </Text>
            )}
            {selfCheck && (
              <Alert color="yellow" variant="light" data-testid="quality-check-self-notice" w="100%">
                {t('serviceOrder.qualityCheck.selfCheckNotice')}
              </Alert>
            )}
            {selfCheck && (
              <Textarea
                w="100%"
                label={t('serviceOrder.qualityCheck.selfCheckReason')}
                value={draft.selfCheckReason}
                onChange={(event) => onDraft({ ...draft, selfCheckReason: event.currentTarget.value })}
                maxLength={1000}
                autosize
                minRows={2}
                required
                error={asked && missing.reason ? t('serviceOrder.qualityCheck.selfCheckReasonMissing') : undefined}
                data-testid="quality-check-self-reason"
              />
            )}
            <Stack gap={4}>
              <Text size="xs" fw={500}>
                {t('serviceOrderClosing.check.result')}
              </Text>
              <Group gap="xs" role="group" aria-label={t('serviceOrderClosing.check.resultGroup')}>
                {(['passed', 'failed'] as const).map((result) => (
                  <Button
                    key={result}
                    size="xs"
                    radius="xl"
                    variant={draft.result === result ? 'light' : 'default'}
                    aria-pressed={draft.result === result}
                    onClick={() => onDraft({ ...draft, result })}
                  >
                    {t(`serviceOrder.qualityCheck.${result}`)}
                  </Button>
                ))}
              </Group>
              {asked && missing.result && (
                <Text size="xs" role="alert" style={{ color: semantic.destructive.text }}>
                  {t('serviceOrderClosing.check.resultMissing')}
                </Text>
              )}
            </Stack>
            {draft.result !== null && (
              <Textarea
                w="100%"
                label={t(draft.result === 'failed' ? 'serviceOrderClosing.check.failNote' : 'serviceOrder.qualityCheck.note')}
                value={draft.note}
                onChange={(event) => onDraft({ ...draft, note: event.currentTarget.value })}
                maxLength={1000}
                autosize
                minRows={2}
                required={draft.result === 'failed'}
                error={asked && missing.note ? t('serviceOrder.qualityCheck.noteMissing') : undefined}
                data-testid="quality-check-note"
              />
            )}
            {error !== null && (
              <RefusalAlert
                error={error}
                fallbackKey="serviceOrder.saveError"
                onReload={() => {
                  setError(null)
                  onReload()
                }}
              />
            )}
            <Group gap="sm">
              <Button
                type="submit"
                size="sm"
                variant="outline"
                disabled={turns.pending}
                loading={turns.busy === 'check'}
                aria-describedby={waits ? waitsId : undefined}
                data-testid="quality-check-save"
              >
                {t('serviceOrder.qualityCheck.submit')}
              </Button>
              {/* KAN-1653: held for another change of the page (a time being saved), it says so beside it. */}
              {waits && (
                <Text id={waitsId} size="xs" c="dimmed" data-testid="quality-check-waits">
                  {t('serviceOrderClosing.check.waits')}
                </Text>
              )}
            </Group>
          </Stack>
        </form>
      )}
      <QualityCheckList checks={checks} />
    </ClosingCard>
  )
}
