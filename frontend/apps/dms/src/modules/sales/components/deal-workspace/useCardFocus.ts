import { useEffect, useRef } from 'react'

/**
 * KAN-1331 — a button of the trade-in or the buyer's card goes with what it opened, closed or
 * removed, and the focus fell to the top of the page. `moveFocus`, called in the seller's own act,
 * puts it on the form's first field once the form is open, on the card's first button once the form
 * or the question is closed: when `shown`, what the card shows, changes. A colleague's change that
 * arrives moves none. `saving`: the form's save disables its button, which drops the focus too;
 * refused, it goes to the field the refusal names, else back to the button.
 */
export function useCardFocus(shown: string, formOpen = false, saving = false) {
  const card = useRef<HTMLDivElement>(null)
  const due = useRef(false)
  useEffect(() => {
    if (!due.current) return
    due.current = false
    card.current?.querySelector<HTMLElement>(formOpen ? 'input' : 'button')?.focus()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown])
  useEffect(() => {
    if (saving || !formOpen || document.activeElement !== document.body) return
    const named = card.current?.querySelector<HTMLElement>('input[aria-invalid="true"]')
    ;(named ?? card.current?.querySelector<HTMLElement>('button:not([tabindex="-1"])'))?.focus()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saving])
  return {
    card,
    moveFocus: () => {
      due.current = true
    },
  }
}
