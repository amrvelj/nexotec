import { useEffect, type ReactNode } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { isPlatformStaff } from '../auth/administrationAccess'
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

/** A finger works it: a phone, however it is held, and never a desktop's window made narrow. */
export const TOUCH_QUERY = '(pointer: coarse)'

export const isPhoneWindow = () => typeof window.matchMedia === 'function' && window.matchMedia(PHONE_QUERY).matches

export const isTouchDevice = () => typeof window.matchMedia === 'function' && window.matchMedia(TOUCH_QUERY).matches

const DESKTOP_START = '/'

/** In this tab: the phone screen the start page opened, only from which a wide window leads back. */
const OPENED_BY_START = 'nexotec:phone-start'
/** In this tab: the person who chose «Alle Bereiche». */
const ALL_AREAS = 'nexotec:phone-all-areas'

/** What a browser that closes its storage (a private window) leaves us: it lasts until the page is loaded again. */
const kept = new Map<string, string>()

function remember(key: string, value: string | null) {
  if (value === null) kept.delete(key)
  else kept.set(key, value)
  try {
    if (value === null) window.sessionStorage.removeItem(key)
    else window.sessionStorage.setItem(key, value)
  } catch {
    // `kept` has it.
  }
}

function remembered(key: string): string | null {
  try {
    return window.sessionStorage.getItem(key)
  } catch {
    return kept.get(key) ?? null
  }
}

/** The phone screen a person starts from: P1 for who clocks in a Betrieb with Aftersales; «Meine Zeit» for everybody
 * else with a time of their own, unless they chose «Alle Bereiche» in this tab; else the start page. */
export function usePhoneHome(): string {
  const { user, entitlements } = useAuth()
  const clocks = useCanWrite('workshop_clock')
  const ownTime = useCanWrite('own_time')
  if (clocks && entitlements.includes('aftersales')) return WORKSHOP_PATH
  if (user && ownTime && !isPlatformStaff(user) && remembered(ALL_AREAS) !== user.id) return MY_TIME_PATH
  return DESKTOP_START
}

/** «Alle Bereiche»: from «Meine Zeit», the first screen of most on a phone, to everything else they may open.
 * It holds in this tab; «Zeit» in the sidebar leads back. */
export function useOpenAllAreas() {
  const { user } = useAuth()
  const navigate = useNavigate()
  return () => {
    remember(ALL_AREAS, user?.id ?? null)
    remember(OPENED_BY_START, null)
    void navigate(DESKTOP_START)
  }
}

function ToPhoneHome({ home }: { home: string }) {
  useEffect(() => remember(OPENED_BY_START, home), [home])
  return <Navigate to={home} replace />
}

/**
 * KAN-946 — someone who signed in in a narrow window landed on «Meine Arbeiten» and stayed there once the
 * window was as wide as the desktop, with no entry leading out. The start page opened it, so the start page
 * is what a wide window shows instead: on the screen it opened only (a job he opened stays), and never for
 * someone who opened that address himself.
 */
export function useReturnToDesktopStart() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const desktop = window.matchMedia(DESKTOP_QUERY)
    const leave = () => {
      if (!desktop.matches || remembered(OPENED_BY_START) !== pathname) return
      remember(OPENED_BY_START, null)
      void navigate(DESKTOP_START, { replace: true })
    }
    leave()
    desktop.addEventListener('change', leave)
    return () => desktop.removeEventListener('change', leave)
  }, [navigate, pathname])
}

/**
 * The start page (FR-UI-07's dashboard), except on a phone: there it is the screen the person starts from
 * (`usePhoneHome`), the technician's day (KAN-814 part 4b) or «Meine Zeit» with «Kommen» on top (KAN-1876).
 * Decided by the session's capabilities and the screen's width, never a role table (ADR-104); the desktop is
 * unchanged. The one other address that opens a phone screen instead is `/time` (`modules/worktime`). The way
 * back, once the window is a desktop's: `useReturnToDesktopStart`.
 */
export function PhoneStart({ children }: { children: ReactNode }) {
  const home = usePhoneHome()
  if (isPhoneWindow() && home !== DESKTOP_START) return <ToPhoneHome home={home} />
  return <>{children}</>
}
