import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

/**
 * KAN-1259 (ADR-380 (1)): «+ Neu» in the top bar starts a create flow from any
 * screen. A choice whose flow lives on its list (the configurator overlay of
 * Lager and Bewertungen, the workshop order's dialog) navigates to that list
 * with this router state; the list opens the same flow its own button opens —
 * no second create path — once, and drops the state, so a reload or «Zurück»
 * does not open it again (as the stock row menu's action, ADR-061).
 */
export const CREATE_REQUEST_STATE = { createRequest: true } as const

export function isCreateRequest(state: unknown): boolean {
  return typeof state === 'object' && state !== null && (state as { createRequest?: unknown }).createRequest === true
}

/** Opens the list's own create flow once when the page was reached through «+ Neu». `enabled`
 * false leaves the request to another instance (a list rendering its button twice answers it
 * from one only). */
export function useOpenOnCreateRequest(open: () => void, enabled: boolean = true): void {
  const location = useLocation()
  const navigate = useNavigate()
  const handled = useRef(false)
  const requested = isCreateRequest(location.state)
  useEffect(() => {
    // A request answered and dropped re-arms the hook: «+ Neu» picked again on the same list opens
    // the flow again.
    if (!requested) {
      handled.current = false
      return
    }
    if (!enabled || handled.current) return
    handled.current = true
    navigate(`${location.pathname}${location.search}`, { replace: true, state: null })
    open()
  }, [requested, enabled, open, navigate, location.pathname, location.search])
}
