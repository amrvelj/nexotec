import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { FieldGrid, FoldableSection } from '@nexotec/ui-kit'
import { SPEC_SECTIONS, type SpecSectionId } from '../../configurationOptions'

export interface SpecSheetContent {
  id: SpecSectionId
  /** The section's cells, in the registry's order: the configurator's
   * inputs, or the read-only card's label-and-value pairs. */
  cells: ReactNode[]
}

/**
 * KAN-923 (Anto, 2026-12-08, option 1) — **the** vehicle spec sheet: the
 * configurator's «Spezifikation» (inputs) and the read-only technical data of
 * the stock page, Vehicle 360 and the offer (`ConfigurationSummaryCard`) both
 * render this component, from the one registry `SPEC_SECTIONS`. Six named
 * sections in the registry's order, each foldable (the kit's
 * `FoldableSection`), each a `FieldGrid` where a field keeps at least ~200 px:
 * more columns at full width, fewer in a 1135 px pane. A section without a
 * cell is left out (the customer's present view, KAN-1042).
 */
export function SpecSheet({ sections, testId }: { sections: SpecSheetContent[]; testId?: string }) {
  const { t } = useTranslation()
  const byId = new Map(sections.map((s) => [s.id, s.cells]))
  return (
    <div data-testid={testId} data-spec-sheet="" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {SPEC_SECTIONS.map((section) => {
        const cells = byId.get(section.id) ?? []
        if (cells.length === 0) return null
        return (
          <FoldableSection key={section.id} title={t(section.titleKey)} sectionId={section.id}>
            <FieldGrid>{cells}</FieldGrid>
          </FoldableSection>
        )
      })}
    </div>
  )
}

/** A cell that takes the whole row of its section's grid (a note). */
export function FullRowCell({ children }: { children: ReactNode }) {
  return <div style={{ gridColumn: '1 / -1' }}>{children}</div>
}
