import type { ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { useCanWrite } from '../auth/useCanWrite'

/** A phone held upright: below this width the desktop screens are not laid out (the UI spec's
 * 1280 × 720 minimum; its one exception is the technician's phone, Anto 2026-11-30). */
export const PHONE_QUERY = '(max-width: 767px)'

/**
 * The start page (FR-UI-07's dashboard), except on a phone for a person who clocks in a Betrieb
 * with Aftersales: there it is P1, his day (KAN-814 part 4b). Decided by the session's
 * capability and the screen's width, never a role table (ADR-104); the desktop is unchanged and
 * nothing else is redirected.
 */
export function PhoneStart({ children }: { children: ReactNode }) {
  const { entitlements } = useAuth()
  const clocks = useCanWrite('workshop_clock')
  const onPhone = typeof window.matchMedia === 'function' && window.matchMedia(PHONE_QUERY).matches
  if (onPhone && clocks && entitlements.includes('aftersales')) return <Navigate to="/workshop" replace />
  return <>{children}</>
}
