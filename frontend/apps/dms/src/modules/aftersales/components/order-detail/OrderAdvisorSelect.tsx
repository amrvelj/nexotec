import { useState } from 'react'
import { Select, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { ServiceOrderPartiesUpdate, ServiceOrderRead } from '../../../../api/types'
import { useAdvisorOptions } from '../../../../shared/useAdvisorOptions'
import { RefusalAlert } from './RefusalAlert'

/**
 * KAN-866 — the order's responsible advisor («Serviceberater»), under the
 * order's header as Sales' responsible seller is under the offer's. The
 * choices are the acting Betrieb's active and invited users and members
 * (`GET /contacts/advisor-options`, the rule the server applies); an advisor
 * who is no longer among them stays shown by name. Cleared = «Nicht
 * zugewiesen». Sent through the order's PATCH with If-Match; a refusal is said
 * in one sentence, a stale version offers «Neu laden». A frozen order, or a
 * role without write, shows it disabled.
 */
export function OrderAdvisorSelect({
  order,
  editable,
  onOrder,
  onReload,
}: {
  order: ServiceOrderRead
  editable: boolean
  onOrder: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const { options, isLoading } = useAdvisorOptions()
  const [error, setError] = useState<unknown>(null)
  const [saving, setSaving] = useState(false)
  const current = order.advisorUserId ?? null
  const data =
    current && !options.some((o) => o.value === current)
      ? [...options, { value: current, label: order.advisorLabel ?? current }]
      : options

  const change = async (advisorUserId: string | null) => {
    if (advisorUserId === current) return
    setError(null)
    setSaving(true)
    try {
      const body: ServiceOrderPartiesUpdate = { advisorUserId }
      onOrder(await api.patch<ServiceOrderRead>(`/service-orders/${order.id}`, body, { 'If-Match': String(order.version) }))
    } catch (err) {
      setError(err)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Stack gap="xs">
      <Select
        label={t('serviceOrder.advisor.label')}
        placeholder={t('serviceOrder.advisor.unassigned')}
        data={data}
        value={current}
        onChange={(value) => void change(value)}
        clearable
        searchable
        nothingFoundMessage={t('common.noMatches')}
        disabled={!editable || isLoading || saving}
        maw={360}
        data-testid="order-advisor"
      />
      {error !== null && (
        <RefusalAlert error={error} fallbackKey="serviceOrder.saveError" onReload={onReload} onDismiss={() => setError(null)} />
      )}
    </Stack>
  )
}
