import { Text } from '@mantine/core'
import { VISUALLY_HIDDEN } from '@nexotec/ui-kit'

/** KAN-923 — the unit sits inside the field at its right edge, never in the
 * label (a label with «(kWh)» wrapped in a narrow column); as the shared
 * mileage field shows «km». The field's description says it too, visually
 * hidden, so a screen reader still says «Leergewicht … kg» now the label no
 * longer does; the unit on screen is hidden from it, so it is said once. */
export function unitSection(unit: string | undefined) {
  if (!unit) return {}
  return {
    description: unit,
    // The whole description element is hidden, so it takes no line. Mantine gives
    // an input a margin on the side its description is on (below: bottom; above:
    // top), which would set unit fields off their row — so it sits above, and the
    // top margin is taken back.
    descriptionProps: { style: VISUALLY_HIDDEN },
    inputWrapperOrder: ['label', 'description', 'input', 'error'] as ('label' | 'description' | 'input' | 'error')[],
    styles: { wrapper: { marginTop: 0 } },
    rightSection: (
      <Text size="sm" c="dimmed" aria-hidden="true" data-spec-unit="" style={{ whiteSpace: 'nowrap' }}>
        {unit}
      </Text>
    ),
    // Wide enough for «l/100 km»; a short unit keeps the default.
    rightSectionWidth: Math.max(36, unit.length * 8 + 16),
    rightSectionPointerEvents: 'none' as const,
  }
}
