import { Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import type { ServiceOrderJobRead, ServiceOrderPositionRead } from '../../../../api/types'
import { formatCurrencyChf } from '../../../../shared/format'
import { decimal } from '../../serviceOrderOptions'
import { jobTitle } from '../../jobTitle'

/**
 * KAN-1005 PR-6 (Anto's D4 follow-up A, check 143): a line on an «Ergänzung» that asks a change of
 * an accepted line as a whole says which line it would replace, and what it costs more than the
 * customer agreed to for it («+CHF x mehr als angenommen», incl. VAT, the agreed figure beside it). A yes moves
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

/**
 * An «Ergänzung» answered yes whose changed lines were taken over into its job: holding nothing
 * more, it says so; still holding lines of its own, it says a no or a stop concerns only those.
 */
export function TakenOverNote({ job, of }: { job: ServiceOrderJobRead; of: ServiceOrderJobRead | undefined }) {
  const { t } = useTranslation()
  if (job.additionNumber == null || job.answerState !== 'accepted') return null
  const tookOver = (job.answers ?? []).some(
    (answer) => answer.result === 'accepted' && (answer.lines ?? []).some((line) => line.replacesPositionId != null),
  )
  if (job.positions.length > 0 && !tookOver) return null
  const name = of ? jobTitle(t, of) : job.name
  return (
    <Text size="sm" c="dimmed" px="md" pb="md" data-testid={`taken-over-${job.id}`}>
      {job.positions.length > 0 ? t('serviceOrder.addition.takenOverPart', { name }) : t('serviceOrder.addition.takenOver', { name })}
    </Text>
  )
}
