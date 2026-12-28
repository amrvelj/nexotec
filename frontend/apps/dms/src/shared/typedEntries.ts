import { useEffect } from 'react'
import { hasOpenEntry } from '@nexotec/ui-kit'

/** The mounted forms holding something typed that is not saved. */
const typedForms = new Set<symbol>()

/**
 * A form in the page says that it holds typed, unsaved entries (KAN-1655): a switch of the Betrieb mounts
 * the page anew and would throw them away, so the shell asks first (ADR-401). `useDiscardQuestion` says it
 * for a process and `SectionCard` for a section; a dialog need not, for the switcher is behind it.
 */
export function useTypedEntries(typed: boolean): void {
  useEffect(() => {
    if (!typed) return
    const form = Symbol('typed')
    typedForms.add(form)
    return () => {
      typedForms.delete(form)
    }
  }, [typed])
}

/** Whether anything on the screen is typed and not saved, a date half typed included (KAN-1045). */
export const isAnythingTyped = (): boolean => typedForms.size > 0 || hasOpenEntry(document)
