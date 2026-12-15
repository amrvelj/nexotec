import { useId, useState } from 'react'
import { Button } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { radius, semantic, slate, spacing } from '@nexotec/ui-kit'
import { formatCurrencyChf, formatDate, formatSignedCurrencyChf } from '../../../../utils/format'
import { translatedLedgerCategoryLabel } from '../../stockOptions'
import { RecordCostDialog } from './RecordCostDialog'
import type { LedgerCategory, LedgerEntryRead } from '../../../../api/types'

interface WagenbuchTabProps {
  entries: LedgerEntryRead[]
  locale: string
  onRecordCost: (data: { category: LedgerCategory; amount: string; occurredAt: string; sourceRef: string }) => Promise<void>
  /** KAN-306 — the date the car left stock, formatted; set, the Wagenbuch
   * is closed to new entries (FR-I-12, refused server-side with a 422), so
   * "record cost" is shown disabled with that reason (ADR-061). */
  leftStockDate?: string | null
  /** KAN-430: whether the user's role may book a cost (`stock_acquisition`).
   * Hidden when not; the stock detail passes the session's answer. */
  canRecordCost?: boolean
}

/** What an entry does to the result: a revenue adds its amount, a cost takes
 * it away. A counter-entry carries the negated amount (KAN-146: the storno of
 * a purchase books `einstandspreis` at −24'500), so it moves the result the
 * other way. */
function effectOnResult(entry: LedgerEntryRead): number {
  const amount = Number(entry.amount)
  return entry.direction === 'revenue' ? amount : -amount
}

/**
 * § FR-I-15a — the Wagenbuch (ADR-029, entity-private, never group-
 * readable). A plain hand-built list, not the full DataGrid: an embedded,
 * entity-scoped, unpaginated few-row history is the same shape as
 * ContactDetail's own HistoryTab, which uses the identical pattern
 * rather than the top-level overview grid machinery.
 */
export function WagenbuchTab({ entries, locale, onRecordCost, leftStockDate = null, canRecordCost = true }: WagenbuchTabProps) {
  const { t } = useTranslation()
  const [dialogOpen, setDialogOpen] = useState(false)
  const closedReasonId = useId()

  const total = entries.reduce((sum, e) => sum + effectOnResult(e), 0)
  // KAN-872 PR-3: a role reading Bestand «ohne Preise» gets the entries without their amounts
  // (null): the rows stay, their figures and the result read «—», never CHF 0.
  const withheld = entries.some((e) => e.amount == null)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: spacing.md }}>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          padding: spacing.md,
          borderRadius: radius.md,
          backgroundColor: withheld ? slate[1] : total >= 0 ? semantic.success.surface : semantic.destructive.surface,
          color: withheld ? slate[9] : total >= 0 ? semantic.success.text : semantic.destructive.text,
        }}
      >
        <span style={{ fontWeight: 600 }}>{t('stockDetail.wagenbuch.result')}</span>
        <span style={{ fontWeight: 700, fontSize: 18 }}>{withheld ? '—' : formatCurrencyChf(total)}</span>
      </div>

      {canRecordCost && (
        <div style={{ display: 'flex', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' }}>
          <Button
            variant="default"
            onClick={() => setDialogOpen(true)}
            disabled={Boolean(leftStockDate)}
            aria-describedby={leftStockDate ? closedReasonId : undefined}
          >
            {t('stockDetail.wagenbuch.recordButton')}
          </Button>
          {leftStockDate && (
            <span id={closedReasonId} style={{ color: slate[5], fontSize: 13 }}>
              {t('stockDetail.wagenbuch.closed', { date: leftStockDate })}
            </span>
          )}
        </div>
      )}

      {entries.length === 0 ? (
        <span style={{ color: slate[5], fontSize: 14 }}>{t('stockDetail.wagenbuch.empty')}</span>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
            <thead>
              <tr style={{ borderBottom: `1px solid ${slate[2]}`, textAlign: 'left', color: slate[5] }}>
                <th style={{ padding: spacing.sm }}>{t('stockDetail.wagenbuch.columns.occurredAt')}</th>
                <th style={{ padding: spacing.sm }}>{t('stockDetail.wagenbuch.columns.category')}</th>
                <th style={{ padding: spacing.sm, textAlign: 'right' }}>{t('stockDetail.wagenbuch.columns.amount')}</th>
                <th style={{ padding: spacing.sm }}>{t('stockDetail.wagenbuch.columns.source')}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id} style={{ borderBottom: `1px solid ${slate[1]}` }}>
                  <td style={{ padding: spacing.sm }}>{formatDate(entry.occurredAt, locale)}</td>
                  <td style={{ padding: spacing.sm }}>{translatedLedgerCategoryLabel(t, entry.category)}</td>
                  <td
                    style={{
                      padding: spacing.sm,
                      textAlign: 'right',
                      color: effectOnResult(entry) > 0 ? semantic.success.text : slate[9],
                    }}
                  >
                    {/* KAN-949: one sign, spaced as the result's negative amount: «+ CHF 24'500.00»,
                        «− CHF 480.00» (KAN-146: never «−-CHF …»). */}
                    {entry.amount == null ? '—' : formatSignedCurrencyChf(effectOnResult(entry))}
                  </td>
                  <td style={{ padding: spacing.sm, color: slate[5] }}>
                    {entry.isAuto ? t('stockDetail.wagenbuch.auto') : t('stockDetail.wagenbuch.manual')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <RecordCostDialog opened={dialogOpen} onClose={() => setDialogOpen(false)} onSubmit={onRecordCost} />
    </div>
  )
}
