import type { ReactNode } from 'react'
import { Paper, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { slate, typography } from '@nexotec/ui-kit'
import type { BillingPackageLine, BillingRead } from '../../../../api/types'
import { formatCurrencyChf, formatNumber } from '../../../../shared/format'
import { jobTitleOf } from '../../jobTitle'
import { decimal, formatVatRate } from '../../serviceOrderOptions'
import { formatBillMinutes } from '../order-detail/billingTime'
import { termsText } from './billingText'

function Line({ label, amount, strong, testId }: { label: ReactNode; amount: string; strong?: boolean; testId?: string }) {
  return (
    <div
      data-testid={testId}
      style={{ display: 'flex', justifyContent: 'space-between', gap: 24, fontWeight: strong ? 700 : 400, fontSize: 14 }}
    >
      <span>{label}</span>
      <span style={{ fontFamily: typography.mono.family, whiteSpace: 'nowrap' }}>{amount}</span>
    </div>
  )
}

/**
 * KAN-1364: one line of the stored package. The package keeps each line's quantity and unit (KAN-964
 * criterion 7, `_package_lines`); an article line shows them as «Positionen» writes them («2 Stück»),
 * a labour line its minutes. Where the package holds more than one job, each line names its job, built
 * from `jobName` and `jobAdditionNumber` («Ergänzung 1: …»), never from a composed text (ADR-332). A
 * package kept before the quantity was stored shows the line without it. The line's shape is
 * `BillingPackageLine` (types.ts, NARROWED).
 */
function packageLineLabel(t: (key: string, options?: Record<string, unknown>) => string, line: BillingPackageLine, showJob: boolean): ReactNode {
  let text = String(line.text ?? '')
  if (line.kind === 'article' && line.quantity != null) {
    const shown = formatNumber(decimal(line.quantity))
    text = line.unit ? `${text} · ${shown} ${line.unit}` : `${text} · ${shown}`
  } else if (line.minutes != null) {
    text = `${text} · ${formatBillMinutes(t, String(line.minutes))}`
  }
  if (!showJob || line.jobName == null) return text
  return (
    <span>
      {text}
      <Text span size="xs" c="dimmed" display="block" data-testid="billing-package-line-job">
        {jobTitleOf(t, { jobName: line.jobName, jobAdditionNumber: line.jobAdditionNumber })}
      </Text>
    </span>
  )
}

/**
 * KAN-1266 — «Total je Zahler»: the server's one calculation (KAN-816, check 14) while the order is
 * open — with the offered time where none is chosen yet, which it says —, and the package's own lines,
 * total and terms once the order is «Rechnungsbereit». Nothing is added up here.
 */
export function ClosingTotals({ billing, payer }: { billing: BillingRead; payer: string }) {
  const { t } = useTranslation()
  const pkg = billing.package
  const totals = pkg ?? billing.totals
  const lines = (pkg?.lines ?? []) as BillingPackageLine[]
  const showJob = new Set(lines.map((line) => line.jobId ?? null)).size > 1
  const preview = !pkg && billing.times.some((time) => !time.chosen)
  return (
    <Paper component="aside" withBorder radius="md" p="lg" aria-label={t('serviceOrderClosing.totals.title', { name: payer })}>
      <Stack gap={6} data-testid="billing-totals">
        <Text fw={600} mb={4}>
          {t('serviceOrderClosing.totals.title', { name: payer })}
        </Text>
        {pkg && (
          <>
            <Text size="xs" c="dimmed">
              {t('serviceOrderBilling.package.title')}
            </Text>
            {lines.map((line, index) => (
              <Line
                key={String(line.positionId ?? index)}
                label={packageLineLabel(t, line, showJob)}
                amount={line.net != null ? formatCurrencyChf(decimal(String(line.net))) : '—'}
                testId="billing-package-line"
              />
            ))}
            <div style={{ borderTop: `1px solid ${slate[3]}`, marginTop: 4 }} />
          </>
        )}
        {totals ? (
          <>
            <Line label={t('serviceOrder.totals.net')} amount={formatCurrencyChf(decimal(totals.net))} />
            {totals.vatLines.map((line) => (
              <Line key={line.rate} label={t('serviceOrder.totals.vatLine', { rate: formatVatRate(line.rate) })} amount={formatCurrencyChf(decimal(line.vat))} />
            ))}
            <Line label={t('serviceOrder.totals.rounding')} amount={formatCurrencyChf(decimal(totals.rounding))} />
            <div style={{ borderTop: `1px solid ${slate[3]}`, marginTop: 2, paddingTop: 2 }}>
              <Line label={t('serviceOrder.totals.total')} amount={formatCurrencyChf(decimal(totals.roundedTotal))} strong testId="billing-total" />
            </div>
            {!pkg && billing.times.length > 0 && (
              <Text size="xs" c="dimmed" data-testid="billing-totals-note">
                {t(preview ? 'serviceOrderClosing.totals.preview' : 'serviceOrderClosing.totals.chosen')}
              </Text>
            )}
          </>
        ) : (
          <Text size="sm" c="dimmed">
            {t('serviceOrderBilling.totals.none')}
          </Text>
        )}
        {pkg && (
          <Text size="sm" mt="sm" data-testid="billing-terms">
            {t('serviceOrderBilling.terms.label')}: {termsText(t, pkg.paymentTerms, pkg.paymentTermsDays)} (
            {t(`serviceOrderBilling.terms.sources.${pkg.paymentTermsSource}`)})
          </Text>
        )}
      </Stack>
    </Paper>
  )
}
