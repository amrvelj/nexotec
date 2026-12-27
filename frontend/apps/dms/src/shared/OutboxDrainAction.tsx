import { useState } from 'react'
import { Button, Text } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../api/client'
import type { OutboxDrainRead } from '../api/types'
import { apiRefusalText } from './apiRefusal'

/**
 * KAN-952 (Anto, 2026-12-03, option 1) — «drain on demand»: on an environment
 * without an outbox worker (staging), a platform admin delivers the pending
 * events once before a test session, from the deployment notice itself; since
 * KAN-962 PR-6 (D2 = A) the manager of Nexotec's own test Betrieb too, as the
 * session's `mayDeliverEventsOnDemand` says. The delivery is every Betrieb's. The
 * answer says what was delivered; every screen then reads again, so what one
 * module learnt from another shows at once. Nothing keeps running.
 */
export function OutboxDrainAction() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState<string | null>(null)

  const drain = async () => {
    setPending(true)
    setMessage(null)
    try {
      const drained = await api.post<OutboxDrainRead>('/platform/outbox/drain', undefined, undefined, { outlivesSession: true })
      setMessage(
        t(drained.morePending ? 'shell.environmentNotice.drain.resultMore' : 'shell.environmentNotice.drain.result', {
          published: drained.published,
          retried: drained.retried,
          dead: drained.deadLettered,
        }),
      )
      await queryClient.invalidateQueries()
    } catch (err) {
      setMessage(apiRefusalText(t, err, 'shell.environmentNotice.drain.failed'))
    } finally {
      setPending(false)
    }
  }

  return (
    <>
      {message && (
        <Text size="xs" role="status" data-testid="outbox-drain-result">
          {message}
        </Text>
      )}
      <Button size="compact-xs" variant="white" color="dark" loading={pending} onClick={() => void drain()}>
        {t('shell.environmentNotice.drain.action')}
      </Button>
    </>
  )
}
