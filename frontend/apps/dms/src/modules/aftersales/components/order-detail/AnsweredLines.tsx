import { useState } from 'react'
import { Button, Group, Stack, Table, Text } from '@mantine/core'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import type { ServiceOrderJobAnswerRead, ServiceOrderJobRead } from '../../../../api/types'
import { formatCurrencyChf, formatNumber } from '../../../../shared/format'
import { clockDateTime } from '../../phone/workshopTime'
import { decimal, formatLabourTime } from '../../serviceOrderOptions'
import { PositionKindIcon } from './PositionKindIcon'

export type AnsweredLine = NonNullable<ServiceOrderJobAnswerRead['lines']>[number]

/** The kept lines differ from the job's lines now: a line gone, added, or with another
 * text, quantity or price. Worked out on read, never stored. */
export function linesChangedSince(answer: ServiceOrderJobAnswerRead, job: ServiceOrderJobRead): boolean {
  const kept = answer.lines ?? []
  if (kept.length !== job.positions.length) return true
  return kept.some((line) => {
    const now = job.positions.find((position) => position.id === line.positionId)
    if (!now) return true
    const quantityNow =
      now.kind === 'labour_time'
        ? (now.time?.quantity ?? null)
        : now.kind === 'labour_fixed'
          ? '1'
          : now.kind === 'article'
            ? (now.quantity ?? null)
            : null
    const same = (a: string | null | undefined, b: string | null | undefined) =>
      a == null || b == null ? a == null && b == null : decimal(a) === decimal(b)
    return (
      now.text !== line.text ||
      !same(quantityNow, line.quantity) ||
      !same(now.unitPrice?.amount, line.unitPrice?.amount) ||
      now.unitPrice?.entered !== line.unitPrice?.entered ||
      !same(now.lineGross, line.lineGross)
    )
  })
}

/**
 * KAN-1005 (ADR-278 (1), check 213): what the customer answered — the job's lines as they
 * stood when the latest answer was recorded, kept beside it, read back as kept. Closed by
 * default; a badge says when the lines have changed since. An answer recorded before the
 * lines were kept shows nothing here.
 */
export function AnsweredLines({ job, locale }: { job: ServiceOrderJobRead; locale: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const answers = job.answers ?? []
  const answer = answers[answers.length - 1]
  if (!answer || (answer.lines ?? []).length === 0) return null
  const changed = linesChangedSince(answer, job)

  return (
    <Stack gap={4} px="md" pb="md" data-testid={`answered-lines-${job.id}`}>
      <Group gap="xs">
        <Button
          variant="subtle"
          size="compact-xs"
          leftSection={open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
        >
          {t('serviceOrder.answer.lines.toggle', {
            result: t(`serviceOrder.answer.result.${answer.result}`),
            when: clockDateTime(answer.recordedAt, locale),
          })}
        </Button>
        {changed && (
          <Badge tone="warning" dot>
            {t('serviceOrder.answer.lines.changedSince')}
          </Badge>
        )}
      </Group>
      {open && (
        <AnsweredLinesTable lines={answer.lines ?? []} testId={`answered-lines-table-${job.id}`} />
      )}
    </Stack>
  )
}

/** The lines kept with one answer (ADR-278 (1)), read back as kept: on a live job's
 * «Wie beantwortet» and on a removed job in «Entfernte Gruppen» (KAN-1005 D1 = A). */
export function AnsweredLinesTable({ lines, testId }: { lines: AnsweredLine[]; testId?: string }) {
  const { t } = useTranslation()
  const money = (value: string | null | undefined) => (value == null ? '' : formatCurrencyChf(decimal(value)))
  const quantity = (line: AnsweredLine) => {
    if (line.kind === 'text' || line.quantity == null) return ''
    if (line.kind === 'labour_fixed') return '1'
    // KAN-964 PR-4: an article's quantity in its unit, as kept.
    if (line.kind === 'article') return [formatNumber(decimal(line.quantity)), line.unit].filter(Boolean).join(' ')
    return line.timeUnit ? formatLabourTime(t, line.quantity, line.timeUnit) : line.quantity
  }
  return (
    <Table verticalSpacing={4} horizontalSpacing="md" withTableBorder data-testid={testId}>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>{t('serviceOrder.positions.columns.kind')}</Table.Th>
          <Table.Th>{t('serviceOrder.positions.columns.text')}</Table.Th>
          <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.quantity')}</Table.Th>
          <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.unitPriceNet')}</Table.Th>
          <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.net')}</Table.Th>
          <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.positions.columns.gross')}</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {lines.map((line) => (
          <Table.Tr key={line.id}>
            <Table.Td>
              <Group gap={6} wrap="nowrap">
                <PositionKindIcon kind={line.kind} />
                <Text size="sm">{t(`serviceOrder.kind.${line.kind}`)}</Text>
              </Group>
            </Table.Td>
            <Table.Td>
              <Text size="sm">{line.text}</Text>
            </Table.Td>
            <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{quantity(line)}</Table.Td>
            <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{money(line.unitPrice?.net)}</Table.Td>
            <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{money(line.lineNet)}</Table.Td>
            <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap', fontWeight: 600 }}>{money(line.lineGross)}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  )
}
