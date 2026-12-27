import { useState } from 'react'
import { figureOf, type NumberEntry } from './numberEntry'
import { useOptionalNumberEntry } from './useOptionalNumberEntry'

/**
 * KAN-1652 — a figure of a draft in its number field, which may stay empty: the configurator's spec
 * sheet and surcharges. The draft holds figures only, so the entry («0.», «-») is the field's: each
 * figure goes to the draft as it is typed, a beginning never does (it was sent as «-»). Left so, it is
 * refused, and the save goes back to it (`focusRefusedEntry`). Another figure from outside — a re-sync,
 * another variant, a colour picked — replaces what the field shows.
 */
export function useDraftFigure(
  stored: string | number | null | undefined,
  onFigure: (figure: number | '') => void,
  options?: { whole?: boolean },
) {
  const figure = figureOf(stored ?? '')
  const [entry, setEntry] = useState<NumberEntry>(figure)
  const [last, setLast] = useState(figure)
  if (figure !== last) {
    setLast(figure)
    if (figureOf(entry) !== figure) setEntry(figure)
  }
  return useOptionalNumberEntry(
    entry,
    (next) => {
      setEntry(next)
      const typed = figureOf(next)
      const refused = options?.whole && typed !== '' && !Number.isInteger(typed)
      if ((typed !== '' || next === '') && !refused) onFigure(typed)
    },
    options,
  )
}
