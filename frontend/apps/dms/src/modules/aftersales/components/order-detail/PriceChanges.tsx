import { Button, Group, Stack, Text } from '@mantine/core'
import { ArrowRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, type BadgeTone } from '@nexotec/ui-kit'
import type { ServiceOrderPositionRead } from '../../../../api/types'
import { clockDateTime } from '../../phone/workshopTime'
import { chf, type PriceChangeRead } from './Additions'

const STATE_TONE: Record<PriceChangeRead['state'], BadgeTone> = {
  open: 'warning',
  accepted: 'success',
  declined: 'destructive',
  withdrawn: 'slate',
}

/**
 * KAN-1005 PR-6 (check 143): the «Preisänderung» items of a line, under it — the accepted price,
 * the new one and the difference per unit (net, as the line's price column), and what became of
 * each. An open one offers «Antwort erfassen» to a user who may write; until the yes the line is
 * billed at the old price.
 */
export function PriceChanges({
  position,
  locale,
  canAnswer,
  disabledReason,
  onAnswer,
}: {
  position: ServiceOrderPositionRead
  locale: string
  canAnswer: boolean
  disabledReason: string | null
  onAnswer: (change: PriceChangeRead) => void
}) {
  const { t } = useTranslation()
  const changes = position.priceChanges ?? []
  if (changes.length === 0) return null
  return (
    <Stack gap={4} mt={4}>
      {changes.map((change) => (
        <Group key={change.id} gap="xs" wrap="wrap" data-testid={`price-change-${change.id}`}>
          <Text size="xs" fw={600}>
            {t('serviceOrder.priceChange.title', { text: change.text })}
          </Text>
          <Text size="xs">
            {chf(change.oldNet)} <ArrowRight size={10} /> {chf(change.newNet)}
          </Text>
          <Text size="xs" c="dimmed">
            {t('serviceOrder.priceChange.difference', { amount: chf(change.diffNet) })}
          </Text>
          <Badge tone={STATE_TONE[change.state]} dot>
            {t(`serviceOrder.priceChange.state.${change.state}`)}
          </Badge>
          {change.state !== 'open' && change.state !== 'withdrawn' && change.answeredAt && (
            <Text size="xs" c="dimmed">
              {t('serviceOrder.priceChange.answered', {
                channel: change.channel ? t(`serviceOrder.answer.channel.${change.channel}`) : '',
                who: change.answeredByLabel ?? t('serviceOrder.history.unknownUser'),
                when: clockDateTime(change.answeredAt, locale),
              })}
              {change.note ? ` · ${change.note}` : ''}
            </Text>
          )}
          {change.state === 'open' && canAnswer && (
            <Button
              size="compact-xs"
              variant="default"
              disabled={disabledReason !== null}
              title={disabledReason ?? undefined}
              onClick={() => onAnswer(change)}
            >
              {t('serviceOrder.priceChange.answer')}
            </Button>
          )}
        </Group>
      ))}
    </Stack>
  )
}
