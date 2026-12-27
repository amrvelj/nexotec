import type { CatalogueOptionRead, ConfigurationOptionInput } from '../../../../api/types'
import { toConfigurationOptionInput, type Draft } from './configuratorDraft'

// What the advisor does in the Options tab, each as the draft it leaves behind (pure; KAN-1612 moved
// them out of the overlay unchanged).

const withOptions = (draft: Draft, change: (options: Map<string, ConfigurationOptionInput>) => void): Draft => {
  const selectedOptions = new Map(draft.selectedOptions)
  change(selectedOptions)
  return { ...draft, selectedOptions }
}

/** One tick. An option already in the draft flips `selected` rather than leaving it — an equipment-feature
 * correction the advisor made while this option was checked must survive an uncheck/recheck in the same
 * session, not silently reset to the catalogue's own defaults (Q-C-5: "the user should always be able to
 * correct it"). */
export const withOptionToggled = (draft: Draft, option: CatalogueOptionRead): Draft =>
  withOptions(draft, (options) => {
    const existing = options.get(option.id)
    options.set(option.id, existing ? { ...existing, selected: !existing.selected } : toConfigurationOptionInput(option))
  })

/** A package's contents, all selected; what was corrected on one of them stays. */
export const withOptionsSelected = (draft: Draft, added: CatalogueOptionRead[]): Draft =>
  withOptions(draft, (options) => {
    for (const option of added) {
      const existing = options.get(option.id)
      options.set(option.id, existing ? { ...existing, selected: true } : toConfigurationOptionInput(option))
    }
  })

/** The equipment features corrected on one option. An included option corrected for the first time is
 * snapshotted from its catalogue row, so the correction has somewhere to live (see `OptionsTabProps.selected`);
 * one the catalogue does not hold changes nothing. */
export function withFeaturesCorrected(
  draft: Draft,
  variantOptionId: string,
  features: string[],
  catalogueOptions: CatalogueOptionRead[],
): Draft {
  const existing = draft.selectedOptions.get(variantOptionId)
  const catalogueOption = catalogueOptions.find((o) => o.id === variantOptionId)
  const option = existing ?? (catalogueOption && toConfigurationOptionInput(catalogueOption))
  if (!option) return draft
  return withOptions(draft, (options) => options.set(variantOptionId, { ...option, equipmentFeatures: features }))
}
