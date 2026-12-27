import { createContext } from 'react'
import type { BreadcrumbSegment, NavGroupConfig } from '@nexotec/ui-kit'
import { STATUS_PATH } from '../shared/routes/ProtectedRoute'

/**
 * KAN-946 — the breadcrumb while a screen's code is on its way. The page itself names its trail only once it
 * is there, so a module opened by its address said «Dashboard» until then (the trail's root alone). The shell
 * knows the name already: the sidebar entry the address belongs to. `DmsShell` provides the trail,
 * `RouteSuspense`'s loading state sets it, the page's own replaces it.
 */
export const PendingTrailContext = createContext<BreadcrumbSegment[] | null>(null)

/** The screens the sidebar's foot opens, which are no entry of a group. */
const ACCOUNT_SCREENS: Record<string, string> = {
  '/account': 'shell.sidebar.accountSecurity',
  '/notifications': 'shell.sidebar.notifications',
  [STATUS_PATH]: 'shell.nav.status',
}

/** Only texts of the start-up part (`shell.*`, `common.*`): the screen's own are fetched with it. */
export function pendingTrail(groups: NavGroupConfig[], activeHref: string, t: (key: string) => string): BreadcrumbSegment[] {
  const group = groups.find(({ items }) => items.some(({ href }) => href === activeHref))
  const entry = group?.items.find(({ href }) => href === activeHref)
  if (!entry) return [t(ACCOUNT_SCREENS[activeHref] ?? 'common.loading')]
  // «Stammdaten / Kontakte», «Verwaltung / Betrieb», but «Verkauf» alone, as the pages write their own.
  const named = group?.label === t('shell.nav.masterData') || group?.label === t('shell.nav.administration')
  return named && group?.label ? [group.label, entry.label] : [entry.label]
}
