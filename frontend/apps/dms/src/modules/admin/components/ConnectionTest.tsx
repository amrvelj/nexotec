import { useRef, useState } from 'react'
import { Alert, Group, Loader, Modal, Stack, Text } from '@mantine/core'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { ConnectionStatusBadge, KeyValueRow, useHoldWhileSending } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { IntegrationConnectionRead } from '../../../api/types'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { translatedConnectionStatusLabel } from '../integrationOptions'
import { apiRefusalText } from '../../../shared/apiRefusal'

/** What the card says of a failed test. A failure from before the kind was recorded has none: the next test states it. */
export function connectionFailureText(t: TFunction, connection: IntegrationConnectionRead): string {
  return t(`integrationsList.failures.${connection.lastFailure ?? 'not_recorded'}`)
}

type Probe = NonNullable<IntegrationConnectionRead['entitlementProbes']>[number]

/** The identAPI's licence options in the order the card lists them; another code follows, by name. */
const OPTION_ORDER = ['ident_basis', 'ausstattung', 'bewertung', 'vin', 'pneu', 'energielabel']

function sortedProbes(probes: readonly Probe[]): Probe[] {
  const rank = (code: string) => {
    const index = OPTION_ORDER.indexOf(code)
    return index === -1 ? OPTION_ORDER.length : index
  }
  return [...probes].sort((a, b) => rank(a.capabilityCode) - rank(b.capabilityCode) || a.capabilityCode.localeCompare(b.capabilityCode))
}

function probeText(t: TFunction, probe: Probe): string {
  if (probe.outcome === 'granted') return t('integrationsList.probes.granted')
  if (probe.outcome === 'failed') return t('integrationsList.probes.failed')
  // KAN-918: a refusal is no licence statement — «could not be checked». What the provider answered is
  // in the API's answer to Nexotec staff only (KAN-1637), so a dealer never reads an HTTP status.
  const answer = [probe.httpStatus ? `HTTP ${probe.httpStatus}` : null, probe.providerError].filter(Boolean).join(' · ')
  return answer ? t('integrationsList.probes.declinedWith', { answer }) : t('integrationsList.probes.declined')
}

/**
 * KAN-918 — what the last «Verbindung testen» found per licence option: «Im Vertrag» (the provider
 * answered the feature's own request), «Nicht prüfbar» (it declined the request; auto-i-dat documents
 * no refusal as «not licensed», so this never reads as «nicht im Vertrag») or «Prüfung fehlgeschlagen».
 * Nothing for a provider without probes. `withAdvice` (the dealer's card, KAN-1637) says below the
 * list what an option without an answer means and what to do.
 */
export function ConnectionProbeResults({ connection, withAdvice = false }: { connection: IntegrationConnectionRead; withAdvice?: boolean }) {
  const { t } = useTranslation()
  const probes = sortedProbes(connection.entitlementProbes ?? [])
  if (probes.length === 0) return null
  return (
    <Stack gap={0} mt="xs" aria-label={t('integrationsList.probes.title')} role="group">
      <Text size="xs" fw={600} c="dimmed" tt="uppercase">
        {t('integrationsList.probes.title')}
      </Text>
      {probes.map((probe) => (
        <KeyValueRow key={probe.capabilityCode} label={t(`integrationsList.probes.options.${probe.capabilityCode}`, probe.capabilityCode)}>
          <Text size="sm" c={probe.outcome === 'granted' ? undefined : 'dimmed'}>
            {probeText(t, probe)}
          </Text>
        </KeyValueRow>
      ))}
      {withAdvice && probes.some((probe) => probe.outcome === 'declined') && (
        <Text size="xs" c="dimmed" mt={4}>
          {t('integrationsList.probes.declinedAdvice')}
        </Text>
      )}
      {withAdvice && probes.some((probe) => probe.outcome === 'failed') && (
        <Text size="xs" c="dimmed" mt={4}>
          {t('integrationsList.probes.failedAdvice')}
        </Text>
      )}
    </Stack>
  )
}

export interface ConnectionTestRun {
  /** The connection whose test is in flight, or null. */
  testingId: string | null
  /** The last finished test: the connection as the test left it, or the refusal said in words. */
  result: { connectionId: string; connection: IntegrationConnectionRead | null; error: string | null } | null
  /** The test in flight was left without an answer (KAN-1700): its dialog stays closed when one comes. */
  left: boolean
  run: (connection: IntegrationConnectionRead) => Promise<void>
  dismiss: () => void
}

/**
 * «Verbindung testen» (KAN-918): one request (KAN-266: one Idempotency-Key per submission, renewed on
 * success) whose answer is the connection as the test left it; in flight until it answers — the
 * login, the vocabulary and every licence-option probe take a while.
 */
export function useConnectionTest(onTested: () => Promise<unknown> | void): ConnectionTestRun {
  const { t } = useTranslation()
  const testKey = useIdempotencyKey()
  const [testingId, setTestingId] = useState<string | null>(null)
  const [result, setResult] = useState<ConnectionTestRun['result']>(null)

  const [left, setLeft] = useState(false)
  // Which test the state belongs to: one that was left makes way for the next, and its answer is not shown there.
  const latest = useRef(0)

  const run = async (connection: IntegrationConnectionRead) => {
    if (testingId && !left) return
    const mine = ++latest.current
    const path = `/integrations/connections/${connection.id}/test`
    setTestingId(connection.id)
    setLeft(false)
    setResult(null)
    try {
      const tested = await api.post<IntegrationConnectionRead>(path, undefined, testKey.headers([path]))
      testKey.renew()
      if (mine === latest.current) setResult({ connectionId: connection.id, connection: tested, error: null })
      await onTested()
    } catch (err) {
      if (mine === latest.current)
        setResult({ connectionId: connection.id, connection: null, error: apiRefusalText(t, err, 'integrationsList.testFailed') })
    } finally {
      if (mine === latest.current) setTestingId(null)
    }
  }

  const dismiss = () => {
    setResult(null)
    if (testingId) setLeft(true)
  }
  return { testingId, result, left, run, dismiss }
}

/**
 * The answer of one finished test: the status it left, or why it was refused. A failed one says to
 * Nexotec staff what the provider answered (`lastError`, theirs alone), to a dealer what failed and
 * what to do (KAN-1637).
 */
export function ConnectionTestOutcome({ result }: { result: NonNullable<ConnectionTestRun['result']> }) {
  const { t } = useTranslation()
  if (result.error) {
    return (
      <Alert color="red" variant="light" role="alert" p="xs">
        {result.error}
      </Alert>
    )
  }
  const tested = result.connection
  if (!tested) return null
  return (
    <Stack gap={4} role="status">
      <Group gap="xs">
        <Text size="sm">{t('integrationsList.testDone')}</Text>
        <ConnectionStatusBadge status={tested.status} label={translatedConnectionStatusLabel(t, tested.status)} />
        {tested.lastError && (
          <Text size="sm" c="dimmed">
            {tested.lastError}
          </Text>
        )}
      </Group>
      {tested.status === 'error' && !tested.lastError && <Text size="sm">{connectionFailureText(t, tested)}</Text>}
    </Stack>
  )
}

/**
 * The platform grid has no card, so its row menu's test opens this dialog: in progress while the
 * request is in flight, then the outcome and the licence options (KAN-918). Held while the test runs,
 * and let go when no answer comes (KAN-1700): it could never be closed then.
 */
export function ConnectionTestModal({ run, name }: { run: ConnectionTestRun; name: string | null }) {
  if (run.left || (run.testingId === null && run.result === null)) return null
  return <OpenConnectionTest run={run} name={name} />
}

// Mounted per opening, so a test after one that was left is held for its own thirty seconds.
function OpenConnectionTest({ run, name }: { run: ConnectionTestRun; name: string | null }) {
  const { t } = useTranslation()
  const hold = useHoldWhileSending({ opened: true, submitting: run.testingId !== null, onClose: run.dismiss })
  return (
    <Modal opened onClose={hold.close} closeButtonProps={hold.closeButtonProps} title={t('integrationsList.testModalTitle', { name: name ?? '' })}>
      {run.testingId ? (
        <Stack gap="sm">
          <Group gap="sm" role="status" aria-busy="true">
            <Loader size="sm" />
            <Text size="sm">{t('integrationsList.testInFlight')}</Text>
          </Group>
          {hold.noAnswer}
        </Stack>
      ) : run.result ? (
        <Stack gap="sm">
          <ConnectionTestOutcome result={run.result} />
          {run.result.connection && <ConnectionProbeResults connection={run.result.connection} />}
        </Stack>
      ) : null}
    </Modal>
  )
}
