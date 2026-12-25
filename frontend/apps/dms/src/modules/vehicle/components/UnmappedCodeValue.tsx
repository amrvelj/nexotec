import type { MouseEvent, ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { CELL_TEXT_ATTRIBUTE, FieldLabel, slate } from '@nexotec/ui-kit'
import { unmappedCodeOf, unmappedCodeText, type UnmappedCodes } from '../unmappedCodes'

/**
 * KAN-1604 — an empty coded value on a read-only surface: «Unbekannt (Code 11)»
 * in muted text with the hint icon when the provider sent a code Nexotec has
 * not mapped, else what the surface shows for a value that is not there (its
 * dash). The one rendering for the catalogue grid, the summary card and the car
 * page's key facts; the configurator's fields say the same in an input.
 */
export function UnmappedCodeValue({ codes, field, absent }: { codes: UnmappedCodes; field: string; absent: ReactNode }) {
  const { t } = useTranslation()
  const unmapped = unmappedCodeOf(codes, field)
  if (!unmapped) return absent
  // The icon is the value's own control: pressing it never presses the grid row around it.
  const keepIconPress = (event: MouseEvent<HTMLElement>) => {
    if ((event.target as Element).closest('[data-field-hint]')) event.stopPropagation()
  }
  return (
    // In a narrow grid cell the text is cut with «…» (and names itself on hover, as every cut cell) and the icon stays;
    // elsewhere the text wraps.
    <span style={{ display: 'grid', gridTemplateColumns: 'minmax(0, max-content)' }} onClick={keepIconPress}>
      <FieldLabel
        label={
          <span style={{ minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', color: slate[5] }} {...{ [CELL_TEXT_ATTRIBUTE]: '' }}>
            {unmappedCodeText(t, unmapped)}
          </span>
        }
        hint={t('configurator.unmapped.hint')}
        labels={{ icon: t('common.fieldHintIcon') }}
      />
    </span>
  )
}
