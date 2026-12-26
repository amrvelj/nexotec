import { Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge, slate } from '@nexotec/ui-kit'
import type { QualityCheckRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { clockDateTime } from '../../phone/workshopTime'

/**
 * Every quality check of the order (KAN-815), newest first, with who, when, the result and the note —
 * a later pass never hides an earlier fail (check 34); a «Selbstkontrolle» says so, with its reason
 * (ruling 227, KAN-1103).
 */
export function QualityCheckList({ checks }: { checks: QualityCheckRead[] }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  return checks.map((check) => (
    <div
      key={check.id}
      data-testid="quality-check-entry"
      style={{ display: 'grid', gridTemplateColumns: '150px auto 1fr auto', alignItems: 'start', gap: 16, padding: '8px 0', borderBottom: `1px solid ${slate[1]}` }}
    >
      <Text size="sm" ff="monospace" c="dimmed">
        {clockDateTime(check.checkedAt, locale)}
      </Text>
      <Badge tone={check.passed ? 'success' : 'destructive'}>
        {t(check.passed ? 'serviceOrder.qualityCheck.passed' : 'serviceOrder.qualityCheck.failed')}
      </Badge>
      <Stack gap={2}>
        <Text size="sm">{check.note ?? '—'}</Text>
        {check.selfCheck && (
          <Group gap={8} wrap="nowrap" data-testid="quality-check-self">
            <Badge tone="warning">{t('serviceOrder.qualityCheck.selfCheck')}</Badge>
            <Text size="sm" c="dimmed">
              {check.selfCheckReason}
            </Text>
          </Group>
        )}
      </Stack>
      <Text size="sm" c="dimmed">
        {check.checkedByLabel}
      </Text>
    </div>
  ))
}
