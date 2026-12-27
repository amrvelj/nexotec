import { Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { KeyValueRow } from '@nexotec/ui-kit'
import { formatCurrencyChf } from '../../../../shared/format'
import { providerText } from '../../../../shared/providerText'
import type { ConfigurationRead } from '../../../../api/types'

type PriceLine = NonNullable<ConfigurationRead['priceLines']>[number]

/** The board's order: the colours and the rims first, then the options (as the server lists them). */
const KIND_ORDER: Record<PriceLine['kind'], number> = { exterior_colour: 0, interior_colour: 1, wheels: 2, option: 3 }

export interface ConfigurationPaidExtrasProps {
  configuration: ConfigurationRead
  /** The car's list price, gross incl. MWST (ADR-057); its line is left out while there is none. */
  listPrice: string | null
}

/**
 * KAN-1265 PR 9b (ADR-417; Anto, 24.12.2026, rulings s, t): what a built configuration costs on
 * top of its variant — the server's `priceLines`, the very lines an offer itemises from the same
 * configuration (`configuration_host.price_lines`), so the two never disagree: the exterior colour,
 * the interior colour and the rims with their surcharge, then each paid option; a credit reads
 * «− CHF …»; then the list price. Not a second configuration card (KAN-10: one card shows a
 * configuration): a short list the host puts in a card of its own (the car page's «Bestellte
 * Konfiguration»). Nothing to list, nothing drawn.
 */
export function ConfigurationPaidExtras({ configuration, listPrice }: ConfigurationPaidExtrasProps) {
  const { t, i18n } = useTranslation()
  const lines = [...(configuration.priceLines ?? [])]
    .map((line, index) => ({ line, index }))
    .sort((a, b) => KIND_ORDER[a.line.kind] - KIND_ORDER[b.line.kind] || a.index - b.index)
    .map(({ line }) => line)
  if (lines.length === 0) return null
  const amount = (price: string) => {
    const value = Number(price)
    return value < 0
      ? t('configurator.summary.paidCredit', { price: formatCurrencyChf(-value) })
      : t('configurator.summary.paidExtra', { price: formatCurrencyChf(value) })
  }
  return (
    <div data-testid="configuration-paid-extras">
      {lines.map((line, index) => (
        <KeyValueRow key={`${line.kind}-${line.code ?? ''}-${index}`} label={line.kind === 'option' ? providerText(line.labels, i18n.language, line.label) : line.label}>
          {amount(line.price)}
        </KeyValueRow>
      ))}
      {listPrice != null && (
        <Text ta="right" fw={600} size="sm" pt="sm">
          {t('configurator.summary.listPriceInclVat', { price: formatCurrencyChf(Number(listPrice)) })}
        </Text>
      )}
    </div>
  )
}
