import { useEffect, useRef } from 'react'

/**
 * KAN-1331 — a button of the trade-in card goes with what it opened, closed or removed, and the
 * focus fell to the top of the page. `moveFocus`, called in the seller's own act, puts it on the
 * form's first field once the form is open, on the card's first button once the form or the
 * removal question is closed. A colleague's change that arrives moves none.
 */
export function useCardFocus(formOpen: boolean, questionOpen: boolean) {
  const card = useRef<HTMLDivElement>(null)
  const due = useRef(false)
  useEffect(() => {
    if (!due.current) return
    due.current = false
    card.current?.querySelector<HTMLElement>(formOpen ? 'input' : 'button')?.focus()
  }, [formOpen, questionOpen])
  return {
    card,
    moveFocus: () => {
      due.current = true
    },
  }
}
