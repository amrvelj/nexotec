import type { ConfigurationRead } from '../../api/types'

/** KAN-1265 PR 9b (ADR-417): whether a configuration costs anything on top of its variant — the
 * server's price lines; a host gives `ConfigurationPaidExtras` a card only then. */
export function hasPaidExtras(configuration: ConfigurationRead): boolean {
  return (configuration.priceLines ?? []).length > 0
}
