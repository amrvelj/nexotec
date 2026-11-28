import { Alert, Stack, Text } from '@mantine/core'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { PlannerWarningConfirmation } from '../../../../api/types'
import { warningText } from '../../../planning'

/**
 * KAN-812 — the planner's warnings on a booking made from the order (check 18,
 * before the drop-off, after the pick-up, a blocked resource), sentence by
 * sentence, as the planner page says them; booking anyway sends back exactly
 * these and each is recorded with the name and the time (decision 22).
 */
export function PlannerWarnings({
  warnings,
  labels,
}: {
  warnings: PlannerWarningConfirmation[]
  labels: ReadonlyMap<string, string>
}) {
  const { t } = useTranslation()
  return (
    <Alert color="yellow" variant="light" icon={<TriangleAlert size={16} />} title={t('planner.booking.warningsTitle')} role="alert">
      <Stack gap={4}>
        {warnings.map((w, index) => (
          <Text size="sm" key={index}>
            {warningText(t, w, labels)}
          </Text>
        ))}
        <Text size="sm" fw={600}>
          {t('planner.booking.warningsNote')}
        </Text>
      </Stack>
    </Alert>
  )
}
