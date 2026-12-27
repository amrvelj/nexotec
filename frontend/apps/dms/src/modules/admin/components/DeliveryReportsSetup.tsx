import { Button, CopyButton, Group, Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import type { IntegrationConnectionRead } from '../../../api/types'

type DeliveryReports = NonNullable<IntegrationConnectionRead['deliveryReports']>

/**
 * KAN-217 PR-8 — whether a messaging connection's delivery reports reach
 * Nexotec: «Eingerichtet», «Nicht eingerichtet» (WhatsApp without its App
 * Secret: the manager can fix it) or «Noch nicht verfügbar» (this deployment
 * has no public API address: nothing on the dealer side fixes it). Until then
 * messages stay «Gesendet» (Anto, 2026-12-11, Q2 option 1).
 */
export function deliveryReportsStateLabel(t: (key: string) => string, reports: DeliveryReports): string {
  if (reports.ready) return t('integrationsList.deliveryReports.ready')
  return reports.webhookUrl
    ? t('integrationsList.deliveryReports.notSetUp')
    : t('integrationsList.deliveryReports.unavailable')
}

/**
 * The WhatsApp webhook's two values the manager copies into the Meta app —
 * the URL and the verify token — and the steps there. Shown on the card and
 * after «Verbinden» (Q2 option 1). Neither is a secret: the App Secret is
 * entered, never shown.
 */
export function MetaWebhookSetup({ reports }: { reports: DeliveryReports }) {
  const { t } = useTranslation()
  if (!reports.webhookUrl || !reports.verifyToken) return null
  return (
    <Stack gap="xs">
      <Text size="sm">{t('integrationsList.deliveryReports.metaSteps')}</Text>
      <CopyField label={t('integrationsList.deliveryReports.webhookUrl')} value={reports.webhookUrl} />
      <CopyField label={t('integrationsList.deliveryReports.verifyToken')} value={reports.verifyToken} />
    </Stack>
  )
}

function CopyField({ label, value }: { label: string; value: string }) {
  const { t } = useTranslation()
  return (
    <Group gap="xs" align="flex-end" wrap="nowrap">
      <TextInput label={label} value={value} readOnly style={{ flex: 1 }} onFocus={(e) => e.currentTarget.select()} />
      <CopyButton value={value}>
        {({ copied, copy }) => (
          <Button size="xs" variant="default" onClick={copy} aria-label={`${t('integrationsList.deliveryReports.copy')}: ${label}`}>
            {copied ? t('integrationsList.deliveryReports.copied') : t('integrationsList.deliveryReports.copy')}
          </Button>
        )}
      </CopyButton>
    </Group>
  )
}
