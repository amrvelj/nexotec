import { Card, Group, Stack, Text, UnstyledButton } from '@mantine/core'
import { AlertTriangle, Clock } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, semantic } from '@nexotec/ui-kit'
import type { WorkshopJobCardRead } from '../../../api/types'
import { carNameBesidePlate } from '../carName'
import { jobTitleOf } from '../jobTitle'
import { clockTime } from './workshopTime'

/** A warning a technician must read before he walks to the car: a sentence, so it wraps. */
export function WarningLine({ children }: { children: string }) {
  return (
    <Group gap={6} wrap="nowrap" align="flex-start">
      <AlertTriangle size={14} color={semantic.warning.text} aria-hidden style={{ flexShrink: 0, marginTop: 2 }} />
      <Text size="sm" style={{ color: semantic.warning.ink }}>
        {children}
      </Text>
    </Group>
  )
}

/**
 * A card of P1 or of the search (KAN-814 part 4b): the car's plate as the headline while it is
 * in the house (else the car), the car and the order, the job with his plan of today, and the
 * marks a technician needs before he walks to the car. No price (decision 7).
 */
export function JobCard({ card, onOpen }: { card: WorkshopJobCardRead; onOpen: () => void }) {
  const { t } = useTranslation()
  const planned = card.planned
    .map((slot) =>
      [t('workshop.card.planned', { from: clockTime(slot.startsAt), to: clockTime(slot.endsAt) }), slot.workplaceLabel]
        .filter(Boolean)
        .join(' · '),
    )
    .join(', ')
  const total = card.labourOpen + card.labourDone
  const headline = card.plate ?? card.vehicleLabel
  return (
    <UnstyledButton onClick={onOpen} w="100%" data-testid="workshop-job-card">
      <Card withBorder padding="md">
        <Stack gap={4}>
          <Text fw={700} ff="monospace" size="lg">
            {headline}
          </Text>
          <Text size="sm" c="dimmed">
            {card.plate ? `${carNameBesidePlate(card.vehicleLabel, card.plate)} · ${card.orderNumber}` : card.orderNumber}
          </Text>
          <Text size="sm">{[jobTitleOf(t, card), planned].filter(Boolean).join(' · ')}</Text>
          {card.stopped ? (
            <WarningLine>{t('workshop.card.stopped')}</WarningLine>
          ) : (
            card.answerState !== 'accepted' && <WarningLine>{t('workshop.card.notAccepted')}</WarningLine>
          )}
          <Group gap={6} mt={4}>
            {card.myClockRunningSince && (
              <Badge tone="success" icon={<Clock size={12} />}>
                {t('workshop.running.chip', { time: clockTime(card.myClockRunningSince) })}
              </Badge>
            )}
            {!card.carHere && <Badge tone="informational">{t('workshop.card.carNotHere')}</Badge>}
            {total > 0 && <Badge tone="slate">{t('workshop.card.labour', { done: card.labourDone, total })}</Badge>}
          </Group>
        </Stack>
      </Card>
    </UnstyledButton>
  )
}
