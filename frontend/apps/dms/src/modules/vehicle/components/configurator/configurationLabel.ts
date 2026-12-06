import type { ConfigurationRead } from '../../../../api/types'

import { vehicleLabel } from '../../vehicleLabels'

/** The one display label of a configuration — brand · model group · variant,
 * each part said once (`vehicleLabel`, KAN-919/KAN-1004). */
export function configurationLabel(c: Pick<ConfigurationRead, 'brandDisplayName' | 'modelGroupName' | 'variantName' | 'catalogueVariantLabel'>): string {
  const label = vehicleLabel([c.brandDisplayName, c.modelGroupName, c.variantName])
  return (label || c.catalogueVariantLabel || '—').slice(0, 200)
}
