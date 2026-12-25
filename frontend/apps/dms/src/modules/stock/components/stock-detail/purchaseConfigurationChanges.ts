import type { ConfigurationRead } from '../../../../api/types'

type Option = ConfigurationRead['options'][number]

/** One change to the car's configuration since the purchase was opened (KAN-1265 PR 11, ruling z). */
export type PurchaseConfigurationChange =
  | { kind: 'colour'; from: string | null; to: string | null }
  | { kind: 'added'; option: Option }
  | { kind: 'removed'; option: Option }
  | { kind: 'vin' }

// An option is the same option across saves by its catalogue identity, else its code, else its text:
// a save may write the option rows anew.
const optionKey = (option: Option) => option.variantOptionId ?? option.optionCode ?? option.description

const chosen = (configuration: ConfigurationRead) => configuration.options.filter((option) => option.selected)

/**
 * KAN-1265 PR 11 (Anto, 25.12.2026, ruling z): what changed in the configuration while the purchase was
 * open, against the configuration as it stood when it opened — the exterior colour, each option added or
 * dropped, and the VIN (the one typed against the one the purchase opened with). No stored as-ordered
 * snapshot: Vehicle's audit records each save with its name and time.
 */
export function purchaseConfigurationChanges(
  baseline: ConfigurationRead | null,
  current: ConfigurationRead | null,
  vinChanged: boolean,
): PurchaseConfigurationChange[] {
  const changes: PurchaseConfigurationChange[] = []
  if (baseline && current) {
    if ((baseline.exteriorColour ?? null) !== (current.exteriorColour ?? null)) {
      changes.push({ kind: 'colour', from: baseline.exteriorColour ?? null, to: current.exteriorColour ?? null })
    }
    const before = new Map(chosen(baseline).map((option) => [optionKey(option), option]))
    const after = new Map(chosen(current).map((option) => [optionKey(option), option]))
    for (const [key, option] of after) if (!before.has(key)) changes.push({ kind: 'added', option })
    for (const [key, option] of before) if (!after.has(key)) changes.push({ kind: 'removed', option })
  }
  if (vinChanged) changes.push({ kind: 'vin' })
  return changes
}
