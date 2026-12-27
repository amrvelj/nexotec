import { Paper, Stack, Table, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import type { ServiceOrderJobRead, ServiceOrderPositionRead, ServiceOrderRead } from '../../../../api/types'
import { formatCurrencyChf, formatNumber } from '../../../../shared/format'
import { jobTitle } from '../../jobTitle'
import { decimal } from '../../serviceOrderOptions'

interface PartsTabProps {
  order: ServiceOrderRead
}

interface PartLine {
  job: ServiceOrderJobRead
  position: ServiceOrderPositionRead
}

/** The article lines of the order, job by job, in the order the positions tab shows them. */
export function partLines(order: ServiceOrderRead): PartLine[] {
  return order.jobs.flatMap((job) =>
    job.positions.filter((position) => position.kind === 'article').map((position) => ({ job, position })),
  )
}

/**
 * KAN-964 PR-5 — D17 «Teile» (slice 2, AS2-02 criterion 3): the article lines of the order with
 * their job, number, name, quantity in the article's unit, price per unit net with its source, and
 * the line net and incl. VAT — every figure the server's. «Im Haus» marks a line that is never
 * ordered (ruling 192). The cost shows only where the server sent it, which it does only for a
 * reader with «Einkaufspreise sehen» (check 153). No supply yet: whether a part is ordered or here
 * comes with AS2-03, and «Rechnungsbereit» does not wait for it.
 */
export function PartsTab({ order }: PartsTabProps) {
  const { t } = useTranslation()
  const lines = partLines(order)
  const showsCost = lines.some(({ position }) => position.cost != null)
  const money = (value: string | null | undefined) => (value == null ? '' : formatCurrencyChf(decimal(value)))

  if (lines.length === 0) {
    return (
      <Paper withBorder radius="md" p="lg">
        <Text c="dimmed" data-testid="parts-empty">
          {t('serviceOrder.parts.empty')}
        </Text>
      </Paper>
    )
  }

  return (
    <Paper withBorder radius="md">
      <Table verticalSpacing="sm" data-testid="parts-table">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>{t('serviceOrder.parts.columns.job')}</Table.Th>
            <Table.Th>{t('serviceOrder.parts.columns.number')}</Table.Th>
            <Table.Th>{t('serviceOrder.parts.columns.text')}</Table.Th>
            <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.parts.columns.quantity')}</Table.Th>
            <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.parts.columns.unitPriceNet')}</Table.Th>
            <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.parts.columns.lineNet')}</Table.Th>
            <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.parts.columns.lineGross')}</Table.Th>
            {showsCost && <Table.Th style={{ textAlign: 'right' }}>{t('serviceOrder.parts.columns.cost')}</Table.Th>}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {lines.map(({ job, position }) => (
            <Table.Tr key={position.id} data-testid={`part-${position.id}`}>
              <Table.Td>
                <Text size="sm">{jobTitle(t, job)}</Text>
              </Table.Td>
              <Table.Td ff="monospace">{position.article?.number ?? ''}</Table.Td>
              <Table.Td>
                <Stack gap={2}>
                  <Text size="sm">{position.text}</Text>
                  {position.article?.inHouse && (
                    <span>
                      <Badge tone="slate">{t('serviceOrder.articleDialog.inHouse')}</Badge>
                    </span>
                  )}
                </Stack>
              </Table.Td>
              <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                {position.quantity == null
                  ? '—'
                  : `${formatNumber(decimal(position.quantity))}${position.article ? ` ${position.article.unit}` : ''}`}
              </Table.Td>
              <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                {money(position.unitPrice?.net)}
                {position.priceSource && (
                  <Text size="xs" c="dimmed">
                    {t(`serviceOrder.articlePriceSource.${position.priceSource}`)}
                  </Text>
                )}
              </Table.Td>
              <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{money(position.lineNet)}</Table.Td>
              <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap', fontWeight: 600 }}>{money(position.lineGross)}</Table.Td>
              {showsCost && (
                <Table.Td style={{ textAlign: 'right', whiteSpace: 'nowrap' }} data-testid={`part-cost-${position.id}`}>
                  {position.cost ? money(position.cost.lineCost) : ''}
                  {position.cost?.missing && (
                    <Text size="xs" c="dimmed">
                      {t('serviceOrder.parts.costMissing')}
                    </Text>
                  )}
                </Table.Td>
              )}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Paper>
  )
}
