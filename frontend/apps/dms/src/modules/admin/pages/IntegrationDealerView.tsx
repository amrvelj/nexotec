import { useEffect, useMemo, useState } from 'react'
import { Button, Group, Modal, Select, Stack, Text, TextInput } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plug } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { ConnectionStatusBadge, FormDialog, KeyValueRow, OverviewCard, RowMenu } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { buildConnectionRowMenu, connectionAccountIdentifier } from '../components/connectionRowMenu'
import { BindLocationModal } from '../components/BindLocationModal'
import { BusinessProfileSection } from '../components/businessProfile/BusinessProfileSection'
import { ConnectionUsageModal } from '../components/ConnectionUsageModal'
import { ConnectionProbeResults, ConnectionTestOutcome, connectionFailureText, useConnectionTest } from '../components/ConnectionTest'
import { DeleteConnectionModal } from '../components/DeleteConnectionModal'
import { MetaWebhookSetup, deliveryReportsStateLabel } from '../components/DeliveryReportsSetup'
import { RotateSecretModal } from '../components/RotateSecretModal'
import { translatedConnectionStatusLabel } from '../integrationOptions'
import { closeOnly } from '../../../shared/closeOnly'
import { useFieldHint } from '../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDate } from '../../../shared/format'
import type {
  IntegrationConnectionPage,
  IntegrationConnectionRead,
  IntegrationProviderPage,
  IntegrationProviderRead,
} from '../../../api/types'
import { apiRefusalText, noAnswerText } from '../../../shared/apiRefusal'

/**
 * WP-6 PR-7; KAN-222 moved it under Dealer Administration
 * (since KAN-910 `/administration/advanced/integrations`, A-RULE-0). The dealer self-service view:
 * cards by category, one per provider — only the categories with an
 * available provider (Anto, 2026-11-14, Q2 A: the provider list is the
 * catalogue, so a category appears when its first provider ships). Each card
 * names the account at the provider (FR-A-20, «Kennung fehlt» when the
 * configuration lacks it), the location a per-site account serves (FR-A-21)
 * and when it was last verified. A provider with no connection yet shows a "Connect" card; a
 * connected one shows its status, account identifier (never a secret —
 * `config` never carries one, only `username`/non-secret settings) and
 * the shared row menu (Test/Secret/Disable/Enable/Delete/View usage — see
 * connectionRowMenu.tsx's own docstring for why this is a plain
 * RowMenuGroups rather than a full detail-screen action triple: no
 * connection has its own drill-in screen in this PR's scope).
 *
 * Usage is shown as "indicative calls-vs-quota and attributed cost"
 * (I-2/I-3) — never a billing artifact; the API's own `UsageRead.
 * indicative` flag is always true today, rendered as a caption.
 */
export function IntegrationDealerView() {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)

  const providersQuery = useQuery({
    queryKey: ['integrations', 'providers'],
    queryFn: () => api.get<IntegrationProviderPage>('/integrations/providers'),
  })
  const connectionsQuery = useQuery({
    queryKey: ['integrations', 'connections', 'own'],
    queryFn: () => api.get<IntegrationConnectionPage>('/integrations/connections?limit=100'),
  })

  const [connectingProvider, setConnectingProvider] = useState<IntegrationProviderRead | null>(null)
  const [usageFor, setUsageFor] = useState<IntegrationConnectionRead | null>(null)
  const [rotatingFor, setRotatingFor] = useState<IntegrationConnectionRead | null>(null)
  const [deletingFor, setDeletingFor] = useState<IntegrationConnectionRead | null>(null)
  const [bindingFor, setBindingFor] = useState<IntegrationConnectionRead | null>(null)

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['integrations'] })
  // KAN-266 — one key per kind, passed the request: a retry keeps its key and
  // replays the first answer (a test is a logged, possibly billed provider
  // call); every success renews it, so the next click is a new submission.
  // The test's key lives in `useConnectionTest` (KAN-918: in flight, then its answer).
  const connectionTest = useConnectionTest(invalidate)
  const toggleKey = useIdempotencyKey()

  const connectionsByProviderId = useMemo(() => {
    const map = new Map<string, IntegrationConnectionRead>()
    for (const c of connectionsQuery.data?.items ?? []) map.set(c.providerId, c)
    return map
  }, [connectionsQuery.data])

  const providersById = useMemo(
    () => new Map((providersQuery.data?.items ?? []).map((p) => [p.id, p] as const)),
    [providersQuery.data]
  )

  const providersByCategory = useMemo(() => {
    const groups = new Map<string, IntegrationProviderRead[]>()
    for (const p of providersQuery.data?.items ?? []) {
      // KAN-787 (Anto, 2026-11-22: option B): a provider Nexotec connects once
      // for every Betrieb (the mailbox providers, Google Business Profile) is
      // not the dealer's to connect — the backend refuses it — so it is not
      // shown here; its category disappears with it when nothing else is left.
      if (p.platformOnly) continue
      const list = groups.get(p.category) ?? []
      list.push(p)
      groups.set(p.category, list)
    }
    return groups
  }, [providersQuery.data])

  const test = (connection: IntegrationConnectionRead) => connectionTest.run(connection)

  // Enable and disable require If-Match (the backend refuses them without it).
  const toggleEnabled = async (connection: IntegrationConnectionRead) => {
    const path = `/integrations/connections/${connection.id}/${connection.enabled ? 'disable' : 'enable'}`
    await api.post(path, undefined, { 'If-Match': String(connection.version), ...toggleKey.headers([path]) })
    toggleKey.renew()
    await invalidate()
  }

  if (providersQuery.isLoading || connectionsQuery.isLoading) {
    return <Text size="sm" c="dimmed">{t('common.loading')}</Text>
  }

  return (
    <Stack gap="xl">
      {[...providersByCategory.entries()].map(([category, providers]) => (
        <Stack key={category} gap="sm">
          <Text size="sm" fw={600} tt="uppercase" c="dimmed">
            {t(`integrationsList.categories.${category}`, category)}
          </Text>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: 16 }}>
            {providers.map((provider) => {
              const connection = connectionsByProviderId.get(provider.id)
              return connection ? (
                <OverviewCard
                  key={provider.id}
                  title={connection.displayName}
                  badge={<ConnectionStatusBadge status={connection.status} label={translatedConnectionStatusLabel(t, connection.status)} />}
                >
                  <KeyValueRow label={t('integrationsList.fields.provider')}>{provider.displayName}</KeyValueRow>
                  <KeyValueRow label={t('integrationsList.fields.environment')}>
                    {t(`integrationEnums.environment.${connection.environment}`, connection.environment)}
                  </KeyValueRow>
                  <KeyValueRow label={t('integrationsList.fields.accountIdentifier')}>
                    {connectionAccountIdentifier(t, connection)}
                  </KeyValueRow>
                  {connection.locationBindable && (
                    <KeyValueRow label={t('integrationsList.fields.location')}>
                      {connection.locationLabel ?? t('integrationsList.locationWholeBusiness')}
                    </KeyValueRow>
                  )}
                  <KeyValueRow label={t('integrationsList.fields.lastVerified')}>
                    {connection.lastVerifiedAt ? formatDate(connection.lastVerifiedAt, locale) : '—'}
                  </KeyValueRow>
                  {connection.deliveryReports && (
                    <KeyValueRow label={t('integrationsList.deliveryReports.label')}>
                      {deliveryReportsStateLabel(t, connection.deliveryReports)}
                    </KeyValueRow>
                  )}
                  {/* Kept on the card once ready too: «ready» says the App Secret is
                      stored, not that the Meta app was given the URL. */}
                  {connection.deliveryReports && <MetaWebhookSetup reports={connection.deliveryReports} />}
                  <ConnectionProbeResults connection={connection} withAdvice />
                  {connectionTest.result?.connectionId === connection.id ? (
                    <Stack gap={0} mt="xs">
                      <ConnectionTestOutcome result={connectionTest.result} />
                    </Stack>
                  ) : (
                    // KAN-1637: the badge «Fehler» of an earlier test says why, too. The Status page links here.
                    connection.status === 'error' && (
                      <Text size="sm" mt="xs">
                        {connectionFailureText(t, connection)}
                      </Text>
                    )
                  )}
                  <Group justify="space-between" mt="sm">
                    <Button
                      size="xs"
                      variant="light"
                      loading={connectionTest.testingId === connection.id}
                      onClick={() => void test(connection)}
                    >
                      {t('integrationsList.actions.test')}
                    </Button>
                    <Group gap="xs">
                      <Button size="xs" variant="subtle" onClick={() => setUsageFor(connection)}>
                        {t('integrationsList.actions.viewUsage')}
                      </Button>
                      <RowMenu
                        ariaLabel={t('common.rowActionsLabel')}
                        groups={buildConnectionRowMenu(t, connection, {
                          onTest: () => void test(connection),
                          onViewUsage: () => setUsageFor(connection),
                          onRotateSecret: () => setRotatingFor(connection),
                          onToggleEnabled: () => void toggleEnabled(connection),
                          onDelete: () => setDeletingFor(connection),
                          onBindLocation: () => setBindingFor(connection),
                        }, secretSlotsOf(provider))}
                      />
                    </Group>
                  </Group>
                </OverviewCard>
              ) : (
                <OverviewCard key={provider.id} title={provider.displayName}>
                  <Text size="sm" c="dimmed">{t('integrationsList.notConnected')}</Text>
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<Plug size={14} />}
                    mt="sm"
                    onClick={() => setConnectingProvider(provider)}
                  >
                    {t('integrationsList.actions.connect')}
                  </Button>
                </OverviewCard>
              )
            })}
          </div>
        </Stack>
      ))}

      {/* KAN-226 PR-4: a location's link to Google Business Profile — Nexotec's
          client is the platform's, so the provider has no card above. */}
      <BusinessProfileSection />

      <ConnectDialog
        provider={connectingProvider}
        onClose={() => setConnectingProvider(closeOnly(connectingProvider))}
        onConnected={() => {
          setConnectingProvider(closeOnly(connectingProvider))
          void invalidate()
        }}
        onCreatedWithoutSecret={() => void invalidate()}
      />
      <ConnectionUsageModal connection={usageFor} onClose={() => setUsageFor(closeOnly(usageFor))} />
      <BindLocationModal connection={bindingFor} onClose={() => setBindingFor(closeOnly(bindingFor))} onBound={() => void invalidate()} />
      <RotateSecretModal
        connection={rotatingFor}
        requiredSecretSlots={secretSlotsOf(rotatingFor ? providersById.get(rotatingFor.providerId) : undefined)}
        onClose={() => setRotatingFor(closeOnly(rotatingFor))}
        onRotated={() => void invalidate()}
      />
      <DeleteConnectionModal
        connection={deletingFor}
        providerName={deletingFor ? providersById.get(deletingFor.providerId)?.displayName ?? deletingFor.providerCode : ''}
        onClose={() => setDeletingFor(closeOnly(deletingFor))}
        onDeleted={() => void invalidate()}
      />
    </Stack>
  )
}

/** KAN-217 PR-8: every slot a connection may hold — the required, then the optional (the Meta App Secret). */
function secretSlotsOf(provider: IntegrationProviderRead | undefined): string[] {
  return provider ? [...provider.requiredSecretSlots, ...(provider.optionalSecretSlots ?? [])] : []
}

const AUTO_I_DAT_PROVIDER_CODE = 'auto_i_dat'
const AI_CATEGORY = 'ai'
const APP_SECRET_SLOT = 'app_secret'

function ConnectDialog({
  provider,
  onClose,
  onConnected,
  onCreatedWithoutSecret,
}: {
  provider: IntegrationProviderRead | null
  onClose: () => void
  onConnected: () => void
  onCreatedWithoutSecret: () => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const [environment, setEnvironment] = useState<'sandbox' | 'production'>('sandbox')
  // KAN-227: a provider without a sandbox (every AI provider, AutoScout24)
  // starts on production — its sandbox option is disabled, and a sandbox
  // connection is refused on the production server (KAN-489).
  useEffect(() => {
    if (provider) setEnvironment(provider.supportsSandbox ? 'sandbox' : 'production')
  }, [provider])
  const [secrets, setSecrets] = useState<Record<string, string>>({})
  const [configValues, setConfigValues] = useState<Record<string, string>>({})
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-603 — the create succeeded and a secret write was refused: the
  // connection exists without that secret. Said as such (never «konnte nicht
  // erstellt werden»), and the dialog closes onto the card, whose «Secret
  // setzen» repairs it.
  const [secretFailure, setSecretFailure] = useState<string | null>(null)
  useEffect(() => setSecretFailure(null), [provider])
  // KAN-217 PR-8 (Q2 option 1): a WhatsApp connection is followed by its
  // delivery-report setup — the webhook URL and verify token to copy into the
  // Meta app — before the dialog closes onto the card.
  const [connected, setConnected] = useState<IntegrationConnectionRead | null>(null)
  useEffect(() => setConnected(null), [provider])
  // KAN-266 — the create carries one key per connection attempt: a retry of
  // a failed create replays its first answer. Once the create succeeded the
  // key is renewed (KAN-603): a refused secret write is said as such and the
  // dialog closes onto the card, where «Secret setzen» repairs the connection
  // — never a second create. A new provider gets a new key.
  const createKey = useIdempotencyKey()
  useEffect(() => {
    if (provider) createKey.renew()
  }, [provider, createKey])

  if (!provider) return null

  const submit = async () => {
    setSubmitting(true)
    setError(null)
    let created: IntegrationConnectionRead
    try {
      const body = { providerId: provider.id, displayName: provider.displayName, environment, config: configValues }
      created = await api.post<IntegrationConnectionRead>('/integrations/connections', body, createKey.headers(body))
    } catch (err) {
      setError(apiRefusalText(t, err, 'integrationsList.connectError'))
      setSubmitting(false)
      return
    }
    // The connection exists from here on: a new attempt is a new submission.
    createKey.renew()
    try {
      for (const slot of secretSlotsOf(provider)) {
        const value = secrets[slot]
        if (value) await api.put(`/integrations/connections/${created.id}/secrets/${slot}`, { secretValue: value })
      }
      // KAN-227 (FR-A-36) — an AI provider is tested on connect: one small,
      // billed completion proves key and model before anyone presses «Text
      // vorschlagen». Its outcome is the card's status badge; a failed test is
      // not a failed connect.
      if (provider.category === AI_CATEGORY) {
        const path = `/integrations/connections/${created.id}/test`
        await api.post(path, undefined, { 'Idempotency-Key': crypto.randomUUID() }).catch(() => undefined)
      }
      if (created.deliveryReports?.webhookUrl) {
        const fresh = await api.get<IntegrationConnectionRead>(`/integrations/connections/${created.id}`).catch(() => created)
        setConnected(fresh)
        onCreatedWithoutSecret()
        return
      }
      onConnected()
    } catch (err) {
      // Without an answer nobody knows whether the secret is stored (KAN-1719).
      setSecretFailure(
        noAnswerText(t, err) ??
          t('integrationsList.connectModal.secretFailed', { reason: apiRefusalText(t, err, 'integrationsList.connectModal.secretFailedFallback') }),
      )
      onCreatedWithoutSecret()
    } finally {
      setSubmitting(false)
    }
  }

  if (connected?.deliveryReports) {
    const reports = connected.deliveryReports
    return (
      <Modal opened onClose={onConnected} title={t('integrationsList.deliveryReports.title', { provider: provider.displayName })}>
        <Stack gap="sm">
          <Text size="sm">
            {t('integrationsList.deliveryReports.label')}: {deliveryReportsStateLabel(t, reports)}
          </Text>
          <MetaWebhookSetup reports={reports} />
          <Group justify="flex-end">
            <Button onClick={onConnected}>{t('integrationsList.deliveryReports.done')}</Button>
          </Group>
        </Stack>
      </Modal>
    )
  }

  if (secretFailure !== null) {
    return (
      <Modal opened onClose={onClose} title={t('integrationsList.connectModal.title', { provider: provider.displayName })}>
        <Stack gap="sm">
          <Text size="sm" c="red" role="alert">
            {secretFailure}
          </Text>
          <Text size="sm">{t('integrationsList.connectModal.secretFailedRepair')}</Text>
          <Group justify="flex-end">
            <Button onClick={onClose}>{t('integrationsList.connectModal.toConnection')}</Button>
          </Group>
        </Stack>
      </Modal>
    )
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t('integrationsList.connectModal.title', { provider: provider.displayName })}
      onSubmit={submit}
      submitLabel={t('integrationsList.actions.connect')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <Stack gap="sm">
        {error && <Text size="sm" c="red">{error}</Text>}
        <Select
          // KAN-489 / KAN-488 — the auto-i-dat test access is a Sandbox
          // connection: the reminder of what its agreement allows (the service
          // account's client id and secret, never the personal token, test
          // environments only). The gateway refuses it on the production server
          // (services/gateway.py).
          {...hint(
            t('integrationsList.fields.environment'),
            provider.providerCode === AUTO_I_DAT_PROVIDER_CODE ? t('integrationsList.connectModal.testAccessHint') : undefined,
          )}
          data={[
            { value: 'sandbox', label: t('integrationEnums.environment.sandbox'), disabled: !provider.supportsSandbox },
            { value: 'production', label: t('integrationEnums.environment.production') },
          ]}
          value={environment}
          onChange={(v) => setEnvironment((v as 'sandbox' | 'production') ?? 'sandbox')}
        />
        {provider.requiredConfigKeys.map((key) => (
          <TextInput
            key={key}
            label={t(`integrationEnums.configKey.${key}`, key)}
            value={configValues[key] ?? ''}
            onChange={(e) => {
              // KAN-249 — read before the updater: it may run after the event, when currentTarget is null.
              const value = e.currentTarget.value
              setConfigValues((prev) => ({ ...prev, [key]: value }))
            }}
          />
        ))}
        {secretSlotsOf(provider).map((slot) => (
          <TextInput
            key={slot}
            {...hint(
              t(`integrationEnums.secretSlot.${slot}`, slot),
              slot === APP_SECRET_SLOT ? t('integrationsList.deliveryReports.appSecretHint') : undefined,
            )}
            type="password"
            value={secrets[slot] ?? ''}
            onChange={(e) => {
              const value = e.currentTarget.value
              setSecrets((prev) => ({ ...prev, [slot]: value }))
            }}
          />
        ))}
      </Stack>
    </FormDialog>
  )
}
