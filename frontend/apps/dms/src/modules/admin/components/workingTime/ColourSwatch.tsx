import { category, radius } from '@nexotec/ui-kit'
import type { AbsenceColour } from '../../../../api/types'

/** A category's colour as drawn (Z.09). `label` names it where no text beside it does. */
export function ColourSwatch({ colour, label }: { colour: AbsenceColour; label?: string }) {
  return (
    <span
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      style={{ display: 'inline-block', verticalAlign: 'middle', width: 44, height: 16, borderRadius: radius.sm, background: category[colour] }}
    />
  )
}
