import { useState } from 'react'
import { Button, Stack, Text } from '@mantine/core'
import { FieldLabel } from '@nexotec/ui-kit'
import { useQueryClient } from '@tanstack/react-query'
import { Leaf } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { EnergyLabelFetchRead } from '../../../../api/types'
import { apiRefusalText } from '../../../../utils/apiRefusal'
import {
  DETAIL_NOTE_I18N_KEY,
  PROVIDER_CONNECTION_REQUIRED,
  TYPE_APPROVAL_REQUIRED,
  detailStateLabelKey,
} from './detailState'

export interface EnergyLabelFetchProps {
  catalogueVariantId: string
  /** The host's configuration, re-read after the fetch so the card follows the fresh rows. */
  configurationId: string
}

/** What the fetch ended in, as one line: this year's class, «none available», or why nothing was asked. */
function outcomeOf(
  t: (key: string, options?: Record<string, unknown>) => string,
  answer: EnergyLabelFetchRead,
): { text: string; found: boolean } {
  const detail = answer.state
  if (!answer.asked) {
    // Never a class when nothing was asked; the reason is the fetch's own, not a stored state's.
    if (answer.notAskedReason === PROVIDER_CONNECTION_REQUIRED) {
      return { text: t('configurator.details.providerConnectionRequired.title'), found: false }
    }
    if (answer.notAskedReason === TYPE_APPROVAL_REQUIRED) {
      return { text: t('configurator.details.typeApprovalRequired.title'), found: false }
    }
    return { text: t('stockDetail.configuration.energyLabelNotAsked'), found: false }
  }
  if (detail.state !== 'present') return { text: t(detailStateLabelKey(detail.state)), found: false }
  // This year's class wins over a note about another year (gearboxes disagreeing on an older year).
  if (answer.category) {
    return {
      text: t('stockDetail.configuration.energyLabelFound', { category: answer.category.toUpperCase(), year: answer.year }),
      found: true,
    }
  }
  if (detail.note && Object.hasOwn(DETAIL_NOTE_I18N_KEY, detail.note)) {
    return { text: t(DETAIL_NOTE_I18N_KEY[detail.note]), found: false }
  }
  return { text: t('stockDetail.configuration.energyLabelNone', { year: answer.year }), found: false }
}

/**
 * KAN-927 (FR-I-18; Anto, 2026-12-07, D4 = A: the identAPI's label is the Energieetikette) —
 * «Energieetikette abrufen»: one fresh energy-label request at auto-i-dat for this car, nothing
 * else asked. A year the provider now sends is stored (a held year is kept, ADR-042); the line
 * under the button then says the current year's class, «keine Energieetikette verfügbar» for it,
 * or why nothing could be asked (no Typenschein, no connection, not in the contract). Beside «Neu laden», for
 * the same people (the host's `canReloadCatalogueDetails`; the API refuses anyone else).
 */
export function EnergyLabelFetch({ catalogueVariantId, configurationId }: EnergyLabelFetchProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [outcome, setOutcome] = useState<{ text: string; found: boolean } | null>(null)

  const fetchLabel = async () => {
    setBusy(true)
    setError(null)
    setOutcome(null)
    try {
      const answer = await api.post<EnergyLabelFetchRead>(
        `/catalogue/variants/${catalogueVariantId}/details/energy-label/reload`,
        undefined,
        { 'Idempotency-Key': crypto.randomUUID() },
      )
      setOutcome(outcomeOf(t, answer))
      // The card re-reads, so its Energieetikette row and PDF links follow the fresh rows.
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['configuration', configurationId] }),
        queryClient.invalidateQueries({ queryKey: ['catalogue-variant-specification', catalogueVariantId] }),
      ])
    } catch (err) {
      setError(apiRefusalText(t, err, 'stockDetail.configuration.energyLabelFetchError'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Stack gap="xs" data-testid="energy-label-fetch">
      <FieldLabel
        label={
          <Button variant="default" size="xs" leftSection={<Leaf size={14} />} onClick={() => void fetchLabel()} loading={busy}>
            {t('stockDetail.configuration.energyLabelFetch')}
          </Button>
        }
        hint={t('stockDetail.configuration.energyLabelFetchHint')}
        labels={{ icon: t('common.fieldHintIcon') }}
      />
      {error && (
        <Text size="sm" c="red" role="alert">
          {error}
        </Text>
      )}
      {outcome && (
        <Text size="xs" c={outcome.found ? 'dimmed' : 'orange'} data-testid="energy-label-fetch-result">
          {outcome.text}
        </Text>
      )}
    </Stack>
  )
}
