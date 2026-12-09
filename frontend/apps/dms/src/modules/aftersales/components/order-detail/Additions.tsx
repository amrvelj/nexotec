import { Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import type { ServiceOrderJobRead, ServiceOrderPositionRead } from '../../../../api/types'
import { formatCurrencyChf } from '../../../../utils/format'
import { decimal } from '../../serviceOrderOptions'

type Translate = (key: string, options?: Record<string, unknown>) => string

/**
 * KAN-1005 PR-6 (D3 = A, check 136): a job opened by an asked addition reads «Ergänzung n: <name>»
 * in the user's language; every other job reads its name. The server keeps n and the name.
 */
export function jobTitle(t: Translate, job: { name: string; additionNumber?: number | null }): string {
  return job.additionNumber != null
    ? t('serviceOrder.addition.title', { number: job.additionNumber, name: job.name })
    : job.name
}

/**
 * KAN-1005 PR-6 (Anto's D4 follow-up A, check 143): a line on an «Ergänzung» that asks a change of
 * an accepted line as a whole says which line it would replace, and what it costs more than that
 * line now («+CHF x mehr als angenommen», incl. VAT, as the line's figure beside it). A yes moves
 * its figures onto that line; a no leaves the line as it is.
 */
export function ReplacesNote({ position }: { position: ServiceOrderPositionRead }) {
  const { t } = useTranslation()
  if (!position.replacesPositionId) return null
  const before = position.replacesLineGross
  const more = position.replacesMoreGross
  return (
    <Text size="xs" fw={600} data-testid={`replaces-${position.id}`}>
      {t('serviceOrder.addition.replaces', {
        text: position.replacesText ?? '',
        before: before != null ? formatCurrencyChf(decimal(before)) : '—',
        more: more != null ? formatCurrencyChf(decimal(more)) : '—',
      })}
    </Text>
  )
}

/** An «Ergänzung» answered yes whose changed lines were taken over into its job holds nothing. */
export function TakenOverNote({ job, of }: { job: ServiceOrderJobRead; of: ServiceOrderJobRead | undefined }) {
  const { t } = useTranslation()
  if (job.additionNumber == null || job.answerState !== 'accepted' || job.positions.length > 0) return null
  return (
    <Text size="sm" c="dimmed" px="md" pb="md" data-testid={`taken-over-${job.id}`}>
      {t('serviceOrder.addition.takenOver', { name: of ? jobTitle(t, of) : job.name })}
    </Text>
  )
}
