import type { ConfigurationOptionRead, ConfigurationRead } from '../../api/types'

/**
 * Whether an option's price is said beside it: a built configuration's
 * (`build`, priced from the catalogue) option that costs on its own, not one
 * included in the variant or a package. A recorded car's prices are the
 * catalogue's, not what was paid, so they are never said.
 * `ConfigurationSummaryCard` and the car page's «Bestellte Konfiguration»
 * (KAN-1265 PR 9b) both ask this, so the two never disagree.
 */
export function optionPriceShown(configuration: Pick<ConfigurationRead, 'mode'>, option: ConfigurationOptionRead): boolean {
  return configuration.mode === 'build' && option.price != null && !option.isIncluded
}

export interface PaidExtras {
  /** The exterior colour, when it costs extra: its name and surcharge. */
  colour: { name: string; price: string } | null
  /** Each selected option that costs extra, in the configuration's order. */
  options: Array<ConfigurationOptionRead & { price: string }>
}

const costs = (price: string | null): price is string => price != null && Number(price) > 0

/** KAN-1265 PR 9b (Anto, 24.12.2026, ruling s): what was paid on top of the
 * variant — the board's «Bestellte Konfiguration». Nothing for a recorded car. */
export function paidExtras(configuration: ConfigurationRead): PaidExtras {
  if (configuration.mode !== 'build') return { colour: null, options: [] }
  const colour =
    configuration.exteriorColour && costs(configuration.exteriorColourSurcharge)
      ? { name: configuration.exteriorColour, price: configuration.exteriorColourSurcharge }
      : null
  const options = configuration.options
    .filter((option): option is ConfigurationOptionRead & { price: string } =>
      option.selected && optionPriceShown(configuration, option) && costs(option.price))
    .sort((a, b) => a.sequence - b.sequence)
  return { colour, options }
}
