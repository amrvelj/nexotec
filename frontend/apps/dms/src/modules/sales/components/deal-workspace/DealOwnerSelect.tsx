import { Select, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useAdvisorOptions } from '../../../../shared/useAdvisorOptions'

export interface DealOwnerSelectProps {
  deal: { ownerUserId?: string | null; ownerLabel?: string | null }
  /** Sends `ownerUserId` (null = «Nicht zugewiesen») through the host's own
   * PATCH with If-Match; a refusal is the host's to say, so a rejected
   * promise is swallowed here. */
  onChange: (ownerUserId: string | null) => Promise<unknown>
  disabled?: boolean
  /** KAN-1649 (ADR-104): without the right to write the deal the seller is said, not chosen. */
  canWrite?: boolean
}

/**
 * KAN-405 — the responsible seller of an offer or a pending contract
 * (KAN-200's `ownerUserId`). The choices are the acting Betrieb's active
 * users and members (`GET /contacts/advisor-options`, the rule
 * `resolve_owner_change` applies on the server); a seller who is no longer
 * among them stays shown by name, as the contact's advisor does.
 */
export function DealOwnerSelect({ canWrite = true, ...props }: DealOwnerSelectProps) {
  const { t } = useTranslation()
  if (canWrite) return <OwnerSelect {...props} />
  return (
    <Stack gap={2} data-testid="deal-owner">
      <Text size="sm" fw={500}>{t('dealOwner.label')}</Text>
      <Text size="sm">{props.deal.ownerLabel ?? t('dealOwner.unassigned')}</Text>
    </Stack>
  )
}

function OwnerSelect({ deal, onChange, disabled = false }: Omit<DealOwnerSelectProps, 'canWrite'>) {
  const { t } = useTranslation()
  const { options, isLoading } = useAdvisorOptions()
  const current = deal.ownerUserId ?? null
  const data =
    current && !options.some((o) => o.value === current)
      ? [...options, { value: current, label: deal.ownerLabel ?? current }]
      : options

  return (
    <Select
      label={t('dealOwner.label')}
      placeholder={t('dealOwner.unassigned')}
      data={data}
      value={current}
      onChange={(value) => {
        if (value === current) return
        onChange(value).catch(() => {})
      }}
      clearable
      searchable
      nothingFoundMessage={t('common.noMatches')}
      disabled={disabled || isLoading}
      maw={360}
    />
  )
}
