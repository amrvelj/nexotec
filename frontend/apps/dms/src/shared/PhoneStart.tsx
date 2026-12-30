import { useEffect, type ReactNode } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { useCanWrite } from '../auth/useCanWrite'

/** A phone held upright: below this width the desktop screens are not laid out (the UI spec's
 * 1280 × 720 minimum; its one exception is the technician's phone, Anto 2026-11-30). */
export const PHONE_QUERY = '(max-width: 767px)'

/** A window with room for the desktop, worked with a mouse: a phone turned on its side is as wide, and
 * must keep the technician's day (KAN-946, ADR-477). */
export const DESKTOP_QUERY = '(min-width: 768px) and (hover: hover) and (pointer: fine)'

const WORKSHOP_PATH = '/workshop'

/** «Meine Zeit» on the phone (KAN-1873): everybody's, where `/time` is the desktop's page of it. */
export const MY_TIME_PATH = '/my-time'

export const isPhoneWindow = () => typeof window.matchMedia === 'function' && window.matchMedia(PHONE_QUERY).matches

/** The phone screen a person starts from: P1 for who clocks in a Betrieb with Aftersales, else the start page. */
export function usePhoneHome(): string {
  const { entitlements } = useAuth()
  const clocks = useCanWrite('workshop_clock')
  return clocks && entitlements.includes('aftersales') ? WORKSHOP_PATH : '/'
}

/** In this tab, the start page opened the phone screens: only then do they lead back to it. */
const OPENED_BY_START = 'nexotec:phone-start'

function remember(opened: boolean) {
  try {
    if (opened) window.sessionStorage.setItem(OPENED_BY_START, '1')
    else window.sessionStorage.removeItem(OPENED_BY_START)
  } catch {
    // Storage closed (a private window): the way back is missing, nothing else.
  }
}

function openedByStart(): boolean {
  try {
    return window.sessionStorage.getItem(OPENED_BY_START) === '1'
  } catch {
    return false
  }
}

function ToWorkshop() {
  useEffect(() => remember(true), [])
  return <Navigate to={WORKSHOP_PATH} replace />
}

/**
 * KAN-946 — someone who signed in in a narrow window landed on «Meine Arbeiten» and stayed there once the
 * window was as wide as the desktop, with no entry leading out. The start page opened it, so the start page
 * is what a wide window shows instead: at P1 only (a job he opened stays), and never for someone who
 * opened `/workshop` himself.
 */
export function useReturnToDesktopStart() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  useEffect(() => {
    if (pathname !== WORKSHOP_PATH || typeof window.matchMedia !== 'function') return
    const desktop = window.matchMedia(DESKTOP_QUERY)
    const leave = () => {
      if (!desktop.matches || !openedByStart()) return
      remember(false)
      void navigate('/', { replace: true })
    }
    leave()
    desktop.addEventListener('change', leave)
    return () => desktop.removeEventListener('change', leave)
  }, [navigate, pathname])
}

/**
 * The start page (FR-UI-07's dashboard), except on a phone for a person who clocks in a Betrieb
 * with Aftersales: there it is P1, his day (KAN-814 part 4b). Decided by the session's
 * capability and the screen's width, never a role table (ADR-104); the desktop is unchanged. The one
 * other address that opens a phone screen instead is `/time` (`modules/worktime`). The way back, once the window is a desktop's: `useReturnToDesktopStart`.
 */
export function PhoneStart({ children }: { children: ReactNode }) {
  const home = usePhoneHome()
  if (isPhoneWindow() && home === WORKSHOP_PATH) return <ToWorkshop />
  return <>{children}</>
}
