import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { usePressUnderWay } from '@nexotec/ui-kit'
import { entryText, figureOf, isBeginning, type NumberEntry } from './numberEntry'

interface Refused {
  entry: NumberEntry
  /** Its sentence stands on screen; false while the mouse press that left the field lasts. */
  said: boolean
  /** The input has just emptied it, and it is not back in the field yet. */
  returning: boolean
}

/**
 * KAN-1652 — a number field that may stay empty. As it is left, the input takes a lone «-» or «.» out
 * by itself (react-number-format), and in a field that may stay empty that reads as «no figure»: the
 * save would clear the figure it had. Here the entry comes back and is refused, as a date the field
 * cannot read is (KAN-1045): the sentence stands beside the field, and `FormDialog`, `SectionCard` and
 * every form that asks the kit's `focusRefusedEntry` send nothing. A field that must have a figure
 * needs none of this: emptied, its form says what is missing.
 *
 * `whole`: a figure with decimals is refused the same way — a field that only drops the point makes
 * 5 of «0.5».
 *
 * `field(error)` goes on the input with the form's own error, which stands while nothing is refused.
 */
export function useOptionalNumberEntry(entry: NumberEntry, onEntry: (entry: NumberEntry) => void, { whole = false } = {}) {
  const { t } = useTranslation()
  const [refused, setRefused] = useState<Refused | null>(null)
  // Read between renders: the input's tidying up, the blur and the timer below.
  const latest = useRef(entry)
  useEffect(() => {
    latest.current = entry
  })
  // What the last change replaced, until the end of its event: the input tidies up just before the blur.
  const replaced = useRef<NumberEntry | null>(null)
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])

  const refusal = (held: NumberEntry): string | null => {
    if (isBeginning(held)) return t('common.notYetANumber')
    const figure = figureOf(held)
    return whole && figure !== '' && !Number.isInteger(figure) ? t('common.wholeNumber') : null
  }

  const pressed = usePressUnderWay(refusal(entry) !== null || refused !== null, () =>
    setRefused((now) => (now && !now.said ? { ...now, said: true } : now)),
  )

  const change = (next: NumberEntry) => {
    replaced.current = latest.current
    queueMicrotask(() => {
      replaced.current = null
    })
    latest.current = next
    setRefused(null)
    onEntry(next)
  }

  /** True: the entry was refused, so what waits for the field to be left (an inline editor's save) does not run. */
  const onBlur = (): boolean => {
    const typed = replaced.current ?? latest.current
    replaced.current = null
    const emptied = latest.current === '' && isBeginning(typed)
    const left = emptied ? typed : latest.current
    if (refusal(left) === null) return false
    setRefused({ entry: left, said: !pressed.current, returning: emptied })
    if (!emptied) return true
    // A tick later: in the same event the two values batch to the one the input had, and it would go
    // on showing its emptied text.
    timer.current = window.setTimeout(() => {
      if (latest.current !== '') return
      latest.current = typed
      setRefused((now) => (now ? { ...now, returning: false } : now))
      onEntry(typed)
    })
    return true
  }

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    // Enter submits a form (⌘↵ too): refused here, it submits nothing.
    if (event.key !== 'Enter' || refusal(latest.current) === null) return
    event.preventDefault()
    event.stopPropagation()
    setRefused({ entry: latest.current, said: true, returning: false })
  }

  // As text: a draft that is text holds «12.5» where the field hands over the number. And only while the entry
  // is still to be refused: a fraction is not once `whole` has gone (another unit chosen, KAN-1797).
  const standing =
    refused !== null && refusal(refused.entry) !== null && (refused.returning || entryText(refused.entry) === entryText(entry))
      ? refused
      : null
  return {
    field: (error?: ReactNode) => ({
      value: entry,
      onChange: change,
      onBlur,
      onKeyDown,
      error: standing?.said ? refusal(standing.entry) : error,
      'data-refused-entry': standing ? true : undefined,
    }),
  }
}
