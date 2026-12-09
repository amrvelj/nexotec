import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Anchor, Button, Group, Loader } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { OverviewCard, ValuationStatusBadge, slate, spacing } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../../api/client'
import type { StockItemValuationList, StockItemValuationRead, ValuationRead } from '../../../../api/types'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { formatCurrencyChf, formatDateTime, formatNumber, formatSignedCurrencyChf } from '../../../../utils/format'
import { ValuationCreateDialog, ValuationSourceMarker, translatedValuationStatusLabel } from '../../../valuation'

interface EvaluationTabProps {
  stockItemId: string
  locale: string
  /** What Stock knows of the car, to prefill «Neue Bewertung» when the car
   * has no valuation yet (with one, the new valuation supersedes it). */
  vin?: string | null
  /** KAN-950: the car's vehicle record — its readings check the valuation's mileage. */
  vehicleId?: string | null
  firstRegistrationDate?: string | null
}

function signedPercent(percent: number): string {
  return `${percent >= 0 ? '+' : '−'}${formatNumber(Math.abs(percent), 1)} %`
}

/**
 * § PRD-Stock FR-I-16 (KAN-927 PR-2) — the car's valuations, newest first,
 * each with its date, actor, source and final figure; the newest is current
 * and shows its delta against the previous one, in CHF and %. Read through
 * `valuation.public` (`GET …/stock-items/{id}/valuations`); Stock stores
 * none of it (ADR-048, ADR-066). «Neue Bewertung» opens the valuation
 * module's own dialog here, on the car — hidden without the `valuations`
 * write (ADR-104). An older valuation is read-only: it opens in the
 * valuation module.
 */
export function EvaluationTab({ stockItemId, locale, vin, vehicleId, firstRegistrationDate }: EvaluationTabProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const canWriteValuations = useCanWrite('valuations')
  const [creating, setCreating] = useState(false)
  const queryKey = ['stock-item', stockItemId, 'valuations']
  const query = useQuery({
    queryKey,
    queryFn: () => api.get<StockItemValuationList>(`/inventory/stock-items/${stockItemId}/valuations`),
    retry: (failureCount, error) => !(error instanceof ApiError && error.status === 403) && failureCount < 3,
  })
  const current = query.data?.items[0] ?? null
  // «Neue Bewertung» on a valued car is a revaluation of the current one:
  // the dialog copies its car (never its figures).
  const supersedesQuery = useQuery({
    queryKey: ['valuation', current?.valuationId],
    queryFn: () => api.get<ValuationRead>(`/valuations/${current?.valuationId}`),
    enabled: creating && Boolean(current),
  })

  if (query.isLoading) return <Loader />
  if (query.isError) {
    const refused = query.error instanceof ApiError && query.error.status === 403
    return (
      <Alert color={refused ? 'yellow' : 'red'} role="alert">
        {t(refused ? 'stockDetail.evaluation.notPermitted' : 'stockDetail.evaluation.failedToLoad')}
      </Alert>
    )
  }

  const items = query.data?.items ?? []
  const delta = query.data?.currentDelta ?? null
  const waitingForSupersedes = creating && Boolean(current) && supersedesQuery.isLoading

  return (
    <OverviewCard title={t('stockDetail.evaluation.title')}>
      {canWriteValuations && (
        <Group justify="flex-end">
          <Button size="xs" onClick={() => setCreating(true)} loading={waitingForSupersedes}>
            {t('stockDetail.evaluation.newValuation')}
          </Button>
        </Group>
      )}
      {items.length === 0 ? (
        // KAN-949 (E2E 2026-12-03): the empty tab said nothing a user could do. It names the
        // way: «Neue Bewertung» above for a role that may write valuations, else who can.
        <div data-testid="stock-evaluation-empty" style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <span style={{ fontSize: 14, fontWeight: 600, color: slate[7] }}>{t('stockDetail.evaluation.empty')}</span>
          <span style={{ fontSize: 13, color: slate[5] }}>
            {t(canWriteValuations ? 'stockDetail.evaluation.emptyCanCreate' : 'stockDetail.evaluation.emptyCannotCreate')}
          </span>
        </div>
      ) : (
        <ul aria-label={t('stockDetail.evaluation.listLabel')} style={{ listStyle: 'none', margin: 0, padding: 0 }}>
          {items.map((row) => (
            <ValuationLine key={row.valuationId} row={row} locale={locale} delta={row.isCurrent ? delta : null} />
          ))}
        </ul>
      )}
      <p style={{ fontSize: 12, color: slate[5], marginTop: 12 }}>{t('stockDetail.evaluation.hint')}</p>
      {creating && !waitingForSupersedes && (
        <ValuationCreateDialog
          opened
          onClose={() => setCreating(false)}
          onCreated={() => {
            setCreating(false)
            void queryClient.invalidateQueries({ queryKey })
          }}
          supersedes={current ? (supersedesQuery.data ?? null) : null}
          vehicle={
            !current && vin
              ? { vehicleId, vin, firstRegistrationDate: firstRegistrationDate ?? null, make: null, model: null, trim: null }
              : null
          }
        />
      )}
    </OverviewCard>
  )
}

function ValuationLine({
  row,
  locale,
  delta,
}: {
  row: StockItemValuationRead
  locale: string
  delta: StockItemValuationList['currentDelta']
}) {
  const { t } = useTranslation()
  return (
    <li
      data-testid={`stock-valuation-${row.valuationId}`}
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr) auto',
        gap: spacing.sm,
        padding: `${spacing.sm} 0`,
        borderBottom: `1px solid ${slate[2]}`,
      }}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>
        <Group gap="xs" wrap="wrap">
          <Anchor component={Link} to={`/valuations/${row.valuationId}`} size="sm" fw={600}>
            {row.valuationNumber}
          </Anchor>
          {row.isCurrent && (
            <span style={{ fontSize: 12, color: slate[6] }}>{t('stockDetail.evaluation.current')}</span>
          )}
          <ValuationStatusBadge status={row.status} label={translatedValuationStatusLabel(t, row.status)} />
          <ValuationSourceMarker source={row.source} />
        </Group>
        <span style={{ fontSize: 12, color: slate[5] }}>
          {formatDateTime(row.createdAt, locale)} · {row.createdByLabel ?? t('stockDetail.evaluation.unknownActor')}
        </span>
      </div>
      <div style={{ textAlign: 'right' }}>
        <div style={{ fontWeight: 600 }}>{formatCurrencyChf(Number(row.finalOffer))}</div>
        {delta && (
          <div style={{ fontSize: 12, color: slate[6] }} aria-label={t('stockDetail.evaluation.deltaLabel')}>
            {formatSignedCurrencyChf(delta.amount)}
            {delta.percent != null && ` (${signedPercent(Number(delta.percent))})`}
          </div>
        )}
      </div>
    </li>
  )
}
