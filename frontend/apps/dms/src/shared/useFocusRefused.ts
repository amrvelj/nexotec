import { useCallback, useRef } from 'react'

/** After a refused submit: the first field that says what is wrong gets the focus, so in a dialog
 * longer than the window its sentence is in sight. */
export function useFocusRefused() {
  const ref = useRef<HTMLDivElement>(null)
  const focus = useCallback(() => {
    requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>('[aria-invalid="true"], [data-refused]')?.focus())
  }, [])
  return { ref, focus }
}
