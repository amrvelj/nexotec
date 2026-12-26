import { useCallback, useEffect, useState, type RefObject } from 'react'
import type { OrderSectionId } from './orderSections'

/** What ends it: from here on the reader moves the page. */
const READER = ['wheel', 'touchstart', 'pointerdown', 'keydown'] as const

/**
 * Brings a section of the order page into view (KAN-1266 criterion 3), the caller having opened it.
 * It scrolls once the opened section is drawn, as the page was shorter before; and again while the
 * section still grows, as «Arbeit & Zeit» reads its clocks only then — until the reader does something.
 */
export function useGoToSection(page: RefObject<HTMLElement | null>): (section: OrderSectionId) => void {
  const [target, setTarget] = useState<{ section: OrderSectionId } | null>(null)
  useEffect(() => {
    const section = target && page.current?.querySelector(`[data-section="${target.section}"]`)
    if (!section) return
    const show = () => section.scrollIntoView({ block: 'start' })
    show()
    const growing = new ResizeObserver(show)
    growing.observe(section)
    const stop = () => {
      growing.disconnect()
      READER.forEach((event) => window.removeEventListener(event, stop))
    }
    READER.forEach((event) => window.addEventListener(event, stop, { passive: true }))
    return stop
  }, [target, page])
  return useCallback((section) => setTarget({ section }), [])
}
