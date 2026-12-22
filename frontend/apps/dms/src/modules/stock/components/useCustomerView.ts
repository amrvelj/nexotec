import { useState } from 'react'

const KEY = 'dms.stock.customerView'

function read(): boolean {
  try {
    return window.sessionStorage.getItem(KEY) === '1'
  } catch {
    return false
  }
}

/**
 * «Kundenansicht» (KAN-1205; Anto, 22.12.2026, answer 5 «A»): never stored with the user's
 * preferences — it lasts until switched off or the tab is closed (the tab's own session storage),
 * so nobody starts the next morning with half a list. A way of looking, not a permission: what a
 * role may not see stays hidden by the server as before (ADR-104).
 */
export function useCustomerView(): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(read)
  const set = (next: boolean) => {
    setOn(next)
    try {
      if (next) window.sessionStorage.setItem(KEY, '1')
      else window.sessionStorage.removeItem(KEY)
    } catch {
      // A browser that refuses storage keeps the view for this page only.
    }
  }
  return [on, set]
}
