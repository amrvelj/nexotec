/** Scrolls a card of the deal into view and puts the focus on its first control, or on the card
 * itself (`tabIndex={-1}`) when nothing in it takes one — what a «still open» link does (KAN-1260, KAN-1330). */
export function goToDealPart(element: HTMLElement | null | undefined): void {
  if (!element) return
  element.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
  const focusable = element.querySelector<HTMLElement>('input:not([disabled]), button:not([disabled]), [tabindex]:not([tabindex="-1"])')
  ;(focusable ?? element).focus({ preventScroll: true })
}
