import { Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { KeyValueRow } from '@nexotec/ui-kit'
import { formatCurrencyChf } from '../../../../utils/format'
import { providerText } from '../../../../utils/providerText'
import { paidExtras } from '../../configurationExtras'
import type { ConfigurationRead } from '../../../../api/types'

export interface ConfigurationPaidExtrasProps {
  configuration: ConfigurationRead
  /** The car's list price, gross incl. MWST (ADR-057); its line is left out while there is none. */
  listPrice: string | null
}

/**
 * KAN-1265 PR 9b (Anto, 24.12.2026, ruling s): what a built configuration cost on
 * top of its variant — the paid colour first, then each selected option that costs
 * extra with its price, then the list price. Not a second configuration card
 * (KAN-10: one card shows a configuration): a short list the host puts in a card
 * of its own (the car page's «Bestellte Konfiguration»), drawn here, beside the
 * summary card, by the same price rule (`paidExtras`, `optionPriceShown`).
 * Nothing to list, nothing drawn; a host asks `paidExtras` before giving it a card.
 */
export function ConfigurationPaidExtras({ configuration, listPrice }: ConfigurationPaidExtrasProps) {
  const { t, i18n } = useTranslation()
  const { colour, options } = paidExtras(configuration)
  if (!colour && options.length === 0) return null
  const extra = (price: string) => t('configurator.summary.paidExtra', { price: formatCurrencyChf(Number(price)) })
  return (
    <div data-testid="configuration-paid-extras">
      {colour && <KeyValueRow label={colour.name}>{extra(colour.price)}</KeyValueRow>}
      {options.map((option) => (
        <KeyValueRow key={option.id} label={providerText(option.descriptions, i18n.language, option.description)}>
          {extra(option.price)}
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
