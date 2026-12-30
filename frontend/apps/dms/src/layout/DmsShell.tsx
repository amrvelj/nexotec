import { useState, type ReactNode } from 'react'
import { Alert } from '@mantine/core'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import {
  Activity,
  CalendarDays,
  Car,
  CarFront,
  ChartColumn,
  Clock,
  Cog,
  Database,
  Handshake,
  LayoutDashboard,
  RotateCcw,
  Receipt,
  ServerCog,
  Settings,
  ShieldCheck,
  Users,
  Warehouse,
  Wrench,
} from 'lucide-react'
import {
  AppShell,
  OverlayProvider,
  purple,
  white,
  type GlobalSearchGroup,
  type GlobalSearchProps,
  type NavGroupConfig,
  type SidebarIndicator,
} from '@nexotec/ui-kit'
import { noAnswerText } from '../shared/apiRefusal'
import { useStatusPage } from '../shared/useStatusPage'
import { useAuth } from '../auth/AuthContext'
import { isPlatformStaff, useMayAdministerBetrieb } from '../auth/administrationAccess'
import { STATUS_PATH } from '../shared/routes/ProtectedRoute'
import { LEGAL_PRIVACY_PATH, LEGAL_TERMS_PATH } from '../config/legalPages'
import { UiPreferencesProvider, useUiPreferencesContext } from '../shared/UiPreferencesContext'
import { api, ApiError } from '../api/client'
import { contactName } from '../shared/displayNames'
import type {
  ContactPage,
  PartsArticlePage,
  ReadableModule,
  SalesContractPage,
  SalesDealPage,
  ServiceOrderPage,
  StatusState,
  StockItemPage,
  ValuationPage,
  VehicleSearchResult,
} from '../api/types'
import { ADMINISTRATION_ENTRIES, NEXOTEC_ENTRIES } from '../shared/administrationMenus'
import { readsScreen } from '../auth/moduleScreens'
import { filterNavGroups } from './navEntitlements'
import { PendingTrailContext, pendingTrail } from './pendingTrail'
import { readRecents, useRememberOpened } from './recentRecords'
import { findScreens } from './screenSearch'
import { useNavGroupsOpen } from './useNavGroupsOpen'
import { useUnreadNotificationCount } from '../shared/useNotifications'
import { useCommissioning } from '../shared/commissioning/useCommissioning'
import { useAdministeredDealership } from '../shared/useAdministeredDealership'
import { PerSession, useApplyUiLanguage, useRebindPush, useSessionNotice } from '../shared/sessionDuties'
import { isAnythingTyped } from '../shared/typedEntries'
import { useQuestionBefore } from '../shared/useDiscardQuestion'
import { formatDocumentTitle } from '../shared/documentTitle'
import { ResetGridLayoutsDialog } from './ResetGridLayoutsDialog'
import { StampControl } from '../modules/worktime'
import { NewMenu } from './NewMenu'

/** The ids of the two collapsible groups (KAN-910). */
const ADMINISTRATION_GROUP = 'administration'
const NEXOTEC_GROUP = 'nexotec'

interface NavAudience {
  /** The active Betrieb's Betriebs-Admin flag, or platform staff (`useMayAdministerBetrieb`). */
  mayAdminister: boolean
  isStaff: boolean
  /** A Nexotec employee has a customer's Betrieb open (KAN-914): the menus are its Verwaltung and Nexotec's own. */
  commissioning: boolean
}

/** Whether a collapsible group is open, and how the user toggles it — the app's state (`useNavGroupsOpen`). */
interface NavGroupState {
  isOpen: (id: string) => boolean
  setOpen: (id: string, open: boolean) => void
}

// Translated at render time (not a module-level constant) — labels must
// re-render when the user switches UI language via the top bar.
//
// KAN-910 (D-A-42 … D-A-46): who sees which group is decided here. «Stammdaten»
// and «Module» are everyone's, an entry of a module the Betrieb is not licensed
// for or the user may not read left out (navEntitlements). «Verwaltung» is shown only to the Betriebs-Admin
// of the active Betrieb and to platform staff; «Nexotec» only to platform staff.
// Both are collapsible, closed at sign-in. Hiding a menu is presentation, never
// a permission: every endpoint keeps its own matrix row (FR-A-59, A-RULE-7), and
// a Verwaltung address opened without the flag shows the refusal page
// (`RequireBetriebsAdmin`).
//
// KAN-914 criterion 13: while a Nexotec employee has a customer's Betrieb open, «Verwaltung» is that
// Betrieb's and nothing else of it is offered. The other groups are left out: what they show is
// Nexotec's own tenant, under a banner that names the customer.
function buildNavGroups(t: (key: string, options?: Record<string, unknown>) => string, audience: NavAudience, state: NavGroupState): NavGroupConfig[] {
  const groups: NavGroupConfig[] = audience.commissioning ? [] : [
    {
      // No `label` — top-level entries above Master Data, not a
      // labelled group of their own (§ Sidebar: "a sidebar entry above Master
      // Data", not a section of one).
      items: [
        { label: t('shell.nav.dashboard'), href: '/', icon: LayoutDashboard, status: 'active' },
        // KAN-1873 — everybody's own time, behind no module. A Nexotec account has none: the API answers it 404.
        ...(audience.isStaff ? [] : [{ label: t('shell.nav.time'), href: '/time', icon: Clock, status: 'active' as const }]),
      ],
    },
    {
      label: t('shell.nav.masterData'),
      items: [
        { label: t('shell.nav.contacts'), href: '/contacts', icon: Users, status: 'active' },
        { label: t('shell.nav.vehicles'), href: '/vehicles', icon: Car, status: 'active' },
        // C-B (KAN-40 / FR-C-01) — catalogue browse + the mapping-gap queue,
        // matching the prototype's own `#/catalogue` Master-data entry.
        { label: t('shell.nav.catalogue'), href: '/catalogue', icon: Database, status: 'active' },
      ],
    },
    {
      label: t('shell.nav.modules'),
      items: [
        // WP-8 PR-1: promotes the scaffolded "soon" slot — same shape as
        // WP-7 PR-1's own inventory promotion above.
        { label: t('shell.nav.sales'), href: '/sales', icon: Handshake, status: 'active' },
        // WP-8 PR-9 — "Bewertungen," beneath Verkauf: a judgment call (the
        // prototype confirms only the route #/valuations, not its nav
        // placement) since a valuation is created from within an offer's
        // trade-in container as often as it is from this standalone list.
        { label: t('shell.nav.valuations'), href: '/valuations', icon: CarFront, status: 'active' },
        // KAN-809 — the planner (PL1): one day of a location.
        { label: t('shell.nav.planner'), href: '/planner', icon: CalendarDays, status: 'active' },
        // KAN-810 — the workshop orders (D1), «Aufträge» (slice 1, X7).
        { label: t('shell.nav.orders'), href: '/aftersales', icon: Wrench, status: 'active' },
        // WP-7 PR-1: promotes the scaffolded "soon" slot — href moves from
        // /inventory to /stock, matching the reference prototype's own
        // route. Label stays "shell.nav.inventory" as-is (already "Lager"
        // in de.json, matching the prototype's own label exactly; EN/FR/IT
        // keep their existing strings).
        { label: t('shell.nav.inventory'), href: '/stock', icon: Warehouse, status: 'active' },
        { label: t('shell.nav.parts'), href: '/parts', icon: Cog, status: 'active' },
        { label: t('shell.nav.finance'), href: '/finance', icon: Receipt, status: 'soon' },
        { label: t('shell.nav.reporting'), href: '/reporting', icon: ChartColumn, status: 'soon' },
        { label: t('shell.nav.compliance'), href: '/compliance', icon: ShieldCheck, status: 'soon' },
      ],
    },
  ]

  if (audience.mayAdminister) {
    groups.push({
      // The prototype's "Verwaltung / Administration" group: the Betrieb's own
      // screens (Dealer Administration, A-RULE-0). At most five menus (FR-A-60). Each
      // screen's endpoint keeps its own matrix row — the comments name who reads and
      // writes there.
      collapsible: true,
      id: ADMINISTRATION_GROUP,
      label: t('shell.nav.administration'),
      icon: Settings,
      open: state.isOpen(ADMINISTRATION_GROUP),
      onOpenChange: (open) => state.setOpen(ADMINISTRATION_GROUP, open),
      items: [
        // The menus of revision 1.3 (KAN-910): one entry each, its tabs — for «Erweitert» its
        // sections — on the page. Each tab's endpoints say who reads and who writes. «Verkauf» is
        // an entry of «Module» too, so the accessible name carries the group (criterion 17).
        ...ADMINISTRATION_ENTRIES.map((menu) => ({
          label: t(menu.labelKey),
          accessibleName: t('shell.nav.administrationMenu', { menu: t(menu.labelKey) }),
          href: menu.path,
          icon: menu.icon,
          status: 'active' as const,
        })),
      ],
    })
  }

  if (audience.isStaff) {
    groups.push({
      // KAN-910 — Nexotec's own screens, platform staff's only. The label is the product's
      // name, the same in every language.
      collapsible: true,
      id: NEXOTEC_GROUP,
      label: t('shell.productName'),
      icon: ServerCog,
      open: state.isOpen(NEXOTEC_GROUP),
      onOpenChange: (open) => state.setOpen(NEXOTEC_GROUP, open),
      items: [
        // KAN-910 (criterion 31): five menus; the tabs of two of them are on their page. What each
        // screen is and that the API refuses anyone but staff is said at its route in App.tsx.
        ...NEXOTEC_ENTRIES.map((menu) => ({
          label: t(menu.labelKey),
          href: menu.path,
          icon: menu.icon,
          status: 'active' as const,
        })),
      ],
    })
  }
  return groups
}

const STATUS_TONE: Record<StatusState, SidebarIndicator['tone']> = {
  ok: 'success',
  warning: 'warning',
  blocked: 'destructive',
}

/** The status page's compact indicator (KAN-223; D-A-38): a green dot, or the
 * worst state's colour with the count of items that want attention. None
 * while it loads or failed, and none for anyone but the Betriebs-Admin. Since
 * KAN-910 it sits on the account card, the status page being the account
 * menu's second entry. */
function useStatusIndicator(
  dealershipId: string,
  enabled: boolean,
  t: (key: string, options?: Record<string, unknown>) => string
): SidebarIndicator | undefined {
  const status = useStatusPage(dealershipId, enabled, { poll: true })
  if (!enabled || !status.data) return undefined
  const { state, attentionCount } = status.data
  return {
    tone: STATUS_TONE[state],
    count: attentionCount,
    label:
      attentionCount === 0
        ? t('statusPage.indicator.ok')
        : t('statusPage.indicator.attention', { count: attentionCount }),
  }
}

const GLOBAL_SEARCH_LIMIT_PER_ENTITY = 5
/** What the articles' search can answer: at most 200 characters (its own limit), and more than
 * the dots and dashes it ignores — those alone would list every article. */
const asksForAnArticle = (query: string) => query.length <= 200 && /[\p{L}\p{N}]/u.test(query)

/** The answer of one source, or nothing when the session may not read it. */
async function readable<T>(read: () => Promise<T>): Promise<T | null> {
  try {
    return await read()
  } catch (err) {
    // For every kind but contacts and vehicles: a module closed to the role
    // (403, KAN-872) or taken from the Betrieb (404, D-A-04) since the session
    // was read simply has no group: presentation only, the API stays the
    // boundary. Anything else is a failed search.
    if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return null
    throw err
  }
}

/**
 * § FR-UI-08 — cross-entity search (KAN-922, ADR-255: «it should cover
 * all», Anto). Each kind is read from its own context's list endpoint, in
 * parallel: one hop each, no endpoint that joins contexts, so rule 11 holds
 * and every source applies its own tenant scope and matrix row. Contacts and
 * vehicles always; stock cars, offers and contracts, valuations, workshop
 * orders and articles each when the session reads that screen (navEntitlements'
 * rule, KAN-872). Stock's search finds a car by its Stammnummer and
 * Kontrollschild too (Vehicle names the car, `vehicle.public.search_targets`).
 *
 * KAN-1332 (ADR-445): an article's number is free text, so many articles can hold what was typed: the
 * one whose number it is comes from a read of its own and stands first. A draft offer is found by
 * nothing (KAN-1695).
 *
 * KAN-1641 (ADR-501): a cancelled contract gives the deal's one row on the Sales list back to its
 * offer, so the contract whose number was typed is a read of its own too, and stands first.
 *
 * KAN-910 criterion 33: the screens of «Verwaltung» and «Nexotec» the sidebar shows this user are
 * found by name too, after the records (`screens`, `layout/screenSearch.ts`). `recordsAnswer` is
 * false while the Betrieb is being set up: the API answers its users 404 outside its
 * administration then (D-A-21), so only the screens are searched.
 */
function buildGlobalSearch(
  t: (key: string) => string,
  navigate: (path: string) => void,
  readableModules: readonly ReadableModule[],
  dealershipId: string | undefined,
  screens: (query: string) => GlobalSearchGroup[],
  recordsAnswer: boolean,
): GlobalSearchProps {
  return {
    placeholder: t('shell.globalSearch.placeholder'),
    recentsLabel: t('shell.globalSearch.recents'),
    noResultsLabel: t('shell.globalSearch.noResults'),
    errorLabel: t('shell.globalSearch.error'),
    // KAN-946 (FR-UI-08): the records opened last, while nothing is typed.
    loadRecents: dealershipId ? () => readRecents({ dealershipId, readableModules, t }) : undefined,
    onSearch: async (typed) => {
      // A number pasted with a space around it is still that number.
      const query = typed.trim()
      if (query === '') return []
      if (!recordsAnswer) return screens(query)
      const q = encodeURIComponent(query)
      const limit = GLOBAL_SEARCH_LIMIT_PER_ENTITY
      const articles =
        readsScreen(readableModules, '/parts') && dealershipId && asksForAnArticle(query)
          ? `/dealerships/${dealershipId}/parts/articles`
          : null
      const [contacts, vehicles, stock, deals, contractOfThatNumber, valuations, orders, articleOfThatNumber, articlesFound] = await Promise.all([
        // Contacts and vehicles are every role's and every Betrieb's: any refusal there is a failed search.
        api.get<ContactPage>(`/contacts?q=${q}&limit=${limit}`),
        api.get<VehicleSearchResult>(`/vehicle-mdm/search?q=${q}`),
        readsScreen(readableModules, '/stock') ? readable(() => api.get<StockItemPage>(`/inventory/stock-items?q=${q}&limit=${limit}`)) : null,
        readsScreen(readableModules, '/sales')
          ? readable(() => api.get<SalesDealPage>(`/sales/deals?q=${q}&limit=${limit}`))
          : null,
        // Every contract number holds a figure (its range's counter).
        readsScreen(readableModules, '/sales') && /\d/.test(query)
          ? readable(() => api.get<SalesContractPage>(`/sales/contracts?number=${q}&limit=1`))
          : null,
        readsScreen(readableModules, '/valuations') ? readable(() => api.get<ValuationPage>(`/valuations?q=${q}&limit=${limit}`)) : null,
        readsScreen(readableModules, '/aftersales')
          ? readable(() => api.get<ServiceOrderPage>(`/service-orders?q=${q}&limit=${limit}`))
          : null,
        articles
          ? readable(() =>
              api.get<PartsArticlePage>(`${articles}?filter=${encodeURIComponent(`number:equals:${query}`)}&limit=1`),
            )
          : null,
        articles ? readable(() => api.get<PartsArticlePage>(`${articles}?q=${q}&limit=${limit}`)) : null,
      ])
      const contactGroup: GlobalSearchGroup = {
        key: 'contacts',
        label: t('shell.nav.contacts'),
        items: contacts.items.map((c) => ({
          id: c.id,
          identifier: c.contactNumber,
          label: contactName(c),
          sublabel: c.address ? `${c.address.addressPostalCode} ${c.address.addressLocality}` : undefined,
          href: `/contacts/${c.id}`,
        })),
      }
      const vehicleGroup = buildVehicleGroup(t, vehicles)
      // § FR-UI-08 — identifiers first, best group first: a plate or VIN
      // that resolved is the exact answer, so its group leads.
      const groups: GlobalSearchGroup[] = vehicleGroup.isIdentifierAnswer
        ? [vehicleGroup.group, contactGroup]
        : [contactGroup, vehicleGroup.group]
      if (stock) {
        groups.push({
          key: 'stock',
          label: t('shell.nav.inventory'),
          items: stock.items.map((s) => ({
            id: s.id,
            identifier: s.stockNumber,
            label: s.vehicleLabel,
            // KAN-1270: the plate beside the VIN (ADR-361).
            sublabel: [s.plate, s.vin].filter(Boolean).join(' · ') || undefined,
            href: `/stock/${s.id}`,
          })),
        })
      }
      if (deals) {
        const withoutARow = (contractOfThatNumber?.items ?? [])
          .filter((c) => !deals.items.some((d) => d.contractId === c.id))
          .map((c) => ({ ...c, entityType: 'contract' as const, number: c.contractNumber, contractId: c.id }))
        groups.push({
          key: 'deals',
          label: t('shell.nav.sales'),
          // An offer listed only for its cancelled contract (KAN-1788) is that contract's answer, given above it.
          items: [...withoutARow, ...deals.items.filter((d) => !d.cancelledContractNumber)].slice(0, limit).map((d) => ({
            id: d.id,
            identifier: d.number ?? t('salesEnums.withoutNumber'),
            label: d.contactLabel ?? d.vehicleLabel ?? t(`salesEnums.entityType.${d.entityType}`),
            // The shell reaches no module (module-boundaries.test.ts): the entity type's label by its key.
            sublabel: [
              t(`salesEnums.entityType.${d.entityType}`),
              // Why a contract answers an offer's number: it was made from that offer.
              d.entityType === 'contract' && d.offerNumber?.toLowerCase().includes(query.toLowerCase())
                ? `${t('salesEnums.entityType.offer')} ${d.offerNumber}`
                : null,
              d.status === 'cancelled' ? t('salesEnums.dealStatus.cancelled') : null,
              d.contactLabel ? d.vehicleLabel : null,
            ]
              .filter(Boolean)
              .join(' · '),
            href: d.entityType === 'contract' ? `/sales/contracts/${d.contractId ?? d.id}` : `/sales/offers/${d.offerId ?? d.id}`,
          })),
        })
      }
      if (valuations) {
        groups.push({
          key: 'valuations',
          label: t('shell.nav.valuations'),
          items: valuations.items.map((v) => ({
            id: v.id,
            identifier: v.valuationNumber,
            label: [v.vehicleMake, v.vehicleModel].filter(Boolean).join(' ') || v.vehicleVin || v.valuationNumber,
            sublabel: v.contactLabel ?? undefined,
            href: `/valuations/${v.id}`,
          })),
        })
      }
      if (orders) {
        groups.push({
          key: 'serviceOrders',
          label: t('shell.globalSearch.serviceOrders'),
          items: orders.items.map((o) => ({
            id: o.id,
            identifier: o.orderNumber,
            label: o.contact.label,
            sublabel: o.vehicleLabel || undefined,
            href: `/aftersales/orders/${o.id}`,
          })),
        })
      }
      if (articlesFound) {
        const exact = articleOfThatNumber?.items ?? []
        const others = articlesFound.items.filter((a) => !exact.some((e) => e.id === a.id))
        groups.push({
          key: 'parts',
          label: t('shell.nav.parts'),
          items: [...exact, ...others].slice(0, limit).map((a) => ({
            id: a.id,
            identifier: a.number,
            label: a.name,
            sublabel: [a.manufacturer, a.manufacturerNumber].filter(Boolean).join(' · ') || undefined,
            href: `/parts/articles/${a.id}`,
          })),
        })
      }
      return [...groups.filter((group) => group.items.length > 0), ...screens(query)]
    },
    onSelect: (item) => navigate(item.href),
  }
}

/**
 * KAN-82 — global search is FR-V-06's second entry point: "a plate typed
 * here resolves through the same rules as FR-V-06, ambiguity picker
 * included; global search never guesses either" (FR-UI-08). The server
 * decides from the string's shape whether it is an identifier, so this
 * reads its answer rather than guessing again: the resolved vehicle, or
 * the picker's candidates under the same Wechselschild / conflict
 * headings the Vehicles screen shows, or — for anything else — the
 * ordinary filtered page — which, for an identifier that matches nothing,
 * is filtered by that identifier and so empty: it reads as no match, never
 * as other cars.
 */
function buildVehicleGroup(
  t: (key: string) => string,
  result: VehicleSearchResult,
): { group: GlobalSearchGroup; isIdentifierAnswer: boolean } {
  if (result.resolved) {
    const v = result.resolved
    return {
      isIdentifierAnswer: true,
      group: {
        key: 'vehicles',
        label: t('shell.nav.vehicles'),
        items: [{ id: v.id, identifier: v.vin, label: v.vehicleNumber, sublabel: v.currentPlate ?? undefined, href: `/vehicles/${v.id}` }],
      },
    }
  }
  if (result.pickerCandidates.length > 0) {
    const isWechselschild = result.pickerCandidates.every((c) => !c.isConflict)
    return {
      isIdentifierAnswer: true,
      group: {
        key: 'vehicles',
        label: isWechselschild ? t('vehiclesList.picker.wechselschildTitle') : t('vehiclesList.picker.conflictTitle'),
        items: result.pickerCandidates.map((c) => ({
          id: c.id,
          identifier: c.vin,
          label: c.vehicleNumber,
          sublabel: c.plate ?? undefined,
          href: `/vehicles/${c.id}`,
        })),
      },
    }
  }
  return {
    isIdentifierAnswer: false,
    group: {
      key: 'vehicles',
      label: t('shell.nav.vehicles'),
      items: result.filtered.items.slice(0, GLOBAL_SEARCH_LIMIT_PER_ENTITY).map((v) => ({
        id: v.id,
        identifier: v.vin,
        label: v.vehicleNumber,
        // KAN-1270: an ordinary result names its current plate too (KAN-1168's list column).
        sublabel: v.plate ?? undefined,
        href: `/vehicles/${v.id}`,
      })),
    },
  }
}

function BrandMark() {
  return (
    <div
      aria-hidden="true"
      style={{
        width: 28,
        height: 28,
        borderRadius: 8,
        backgroundColor: purple[6],
        color: white,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        fontSize: 14,
        fontWeight: 700,
        flexShrink: 0,
      }}
    >
      N
    </div>
  )
}

/** The application shell wired up for the DMS app specifically — nav
 * structure, auth, and preference persistence live here; the shell
 * components themselves (@nexotec/ui-kit) know nothing about any of it.
 *
 * Wraps in UiPreferencesProvider so the `ui` preference scope (sidebar
 * state, language, density) is fetched/held once and shared with whatever
 * page renders inside — e.g. the contact grid's density toggle reads
 * the same instance this shell's sidebar collapse does.
 */
export function DmsShell({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  if (!user) return <>{children}</>

  return (
    <UiPreferencesProvider>
      <DmsShellInner>{children}</DmsShellInner>
    </UiPreferencesProvider>
  )
}

function DmsShellInner({ children }: { children: ReactNode }) {
  const {
    user,
    activeDealership,
    memberships,
    entitlements,
    readableModules,
    logout,
    switchDealership,
    mfaEnrolmentRequired,
    isActiveDealershipManager,
  } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const { t } = useTranslation()
  const { sidebarCollapsed, uiLanguage, setSidebarCollapsed, setUiLanguage } = useUiPreferencesContext()
  const [switchError, setSwitchError] = useState<string | null>(null)
  const beforeSwitch = useQuestionBefore(isAnythingTyped)
  // KAN-946 — «Alle Grid-Layouts zurücksetzen» asks first (UI/UX Specification, «Global reset»).
  const [resetGridsOpen, setResetGridsOpen] = useState(false)

  // KAN-223 (Q2 A): the status indicator is the active Betrieb's managers'
  // only — a salesperson cannot fix a bank account or a domain.
  const statusIndicator = useStatusIndicator(
    activeDealership?.id ?? '',
    isActiveDealershipManager && !mfaEnrolmentRequired,
    t
  )
  const commissioning = useCommissioning().chosen !== null
  const administered = useAdministeredDealership()
  const audience = { mayAdminister: useMayAdministerBetrieb(), isStaff: isPlatformStaff(user), commissioning }

  // The sidebar matches `item.href` exactly. Most nav routes are a single
  // segment (`/contacts`, `/stock`), but a couple are two
  // (`/platform/dealerships`) — take the longest nav href that prefixes the
  // current path so those still light up.
  const navSession = { entitlements, readableModules, administeredEntitlements: administered.entitlements }
  const closedState: NavGroupState = { isOpen: () => false, setOpen: () => {} }
  const visibleGroups = filterNavGroups(buildNavGroups(t, audience, closedState), navSession)
  const activeHref =
    visibleGroups
      .flatMap((group) => group.items)
      .map((item) => item.href)
      .filter((href) => location.pathname === href || location.pathname.startsWith(href + '/'))
      .sort((a, b) => b.length - a.length)[0] ?? '/' + (location.pathname.split('/')[1] ?? '')

  // KAN-910 criterion 2: the collapsible groups — closed at mount, open on
  // arrival inside, closed again on leaving; in memory only.
  const collapsibleGroups = visibleGroups.filter((group) => group.collapsible === true)
  const groupState = useNavGroupsOpen(
    collapsibleGroups.map((group) => group.id),
    collapsibleGroups.filter((group) => group.items.some((item) => item.href === activeHref)).map((group) => group.id),
    location.pathname,
  )
  const navGroups = filterNavGroups(buildNavGroups(t, audience, groupState), navSession)

  // FR-13: "UI language is switchable at any time" and persisted on the
  // user profile — the preference already persists (useUiPreferences);
  // this is what makes the switch actually retranslate the app instead of
  // just updating stored state. Its control lives in the sidebar's account
  // cluster, not the top bar (revised 2026-08-16 — see Sidebar's docstring).
  useApplyUiLanguage(uiLanguage)

  // KAN-216 (D-A-40): the bell. A session that still owes a second factor
  // reaches no inbox (the API confines it to enrolment), so it shows none.
  const inboxReachable = !mfaEnrolmentRequired
  const unread = useUnreadNotificationCount(inboxReachable)
  const unreadCount = unread.data?.count ?? 0
  // KAN-221 PR-6 (D-A-05, FR-A-18): a running support session on this person
  // is said on every screen, in the one notice slot (ADR-084), until it ends —
  // the enrolment screen of a session that still owes a factor included (the
  // guard leaves the read and the ending open to it).
  const notice = useSessionNotice()
  // A browser that already pushes binds its subscription to this new
  // session (FR-A-49: the previous session's went with it).
  useRebindPush(inboxReachable)

  // KAN-401 (Anto, 2026-10-30, option 2): the session record says whether the
  // user has a photo; the account card shows it. The same query key as
  // `UserAvatar` on My account, so the two never fetch the one photo twice,
  // and the record's version in it, so a new photo replaces the old one.
  const ownPhoto = useQuery({
    queryKey: ['user-photo', '/me/photo', user?.version],
    queryFn: () => api.getBlobUrl('/me/photo'),
    enabled: !!user?.hasPhoto && !mfaEnrolmentRequired,
    staleTime: Infinity,
  })

  // KAN-1706: with a customer's Betrieb open the address of a record of Nexotec's own opens nothing.
  useRememberOpened(location.pathname, mfaEnrolmentRequired || commissioning ? undefined : activeDealership?.id)

  if (!user) return <>{children}</>
  // KAN-946: only the shortcuts that work (the review). KAN-1101 added the grid's ↑ ↓, ⌘↵ and
  // Space, and Esc clearing a grid's selection from its row. KAN-1130: a form dialog's ⌘↵ — the
  // kit's FormDialog and every form on a bare Modal answer it through `submitShortcut`
  // (`architecture/form-dialogs-answer-the-submit-key.test.ts`).
  const k = (key: string) => t(`shell.shortcuts.${key}`)
  const shortcutSheet = {
    title: k('title'),
    keyColumn: k('keyColumn'),
    actionColumn: k('actionColumn'),
    rows: [
      { keys: ['⌘K', k('keys.ctrlK')], action: k('globalSearch') },
      { keys: ['/'], action: k('screenSearch') },
      { keys: ['['], action: k('sidebar') },
      { keys: ['N'], action: k('primary') },
      { keys: ['E'], action: k('edit') },
      { keys: [k('keys.enter')], action: k('open') },
      { keys: ['⌘↵', k('keys.ctrlEnter')], action: k('newTab') },
      { keys: ['⌘↵', k('keys.ctrlEnter')], action: k('submit') },
      { keys: ['↑', '↓'], action: k('rowFocus') },
      { keys: [k('keys.space')], action: k('select') },
      { keys: [k('keys.escape')], action: k('escape') },
      { keys: ['?'], action: k('sheet') },
    ],
  }

  return (
    <AppShell
      collapsed={sidebarCollapsed}
      onToggleCollapsed={() => setSidebarCollapsed(!sidebarCollapsed)}
      // KAN-924: the browser tab names the screen and «Nexotec».
      documentTitle={(page) => formatDocumentTitle(t, page)}
      // KAN-946: the sheet `?` opens (§ Keyboard).
      shortcutSheet={shortcutSheet}
      sidebar={{
        brand: <BrandMark />,
        productName: 'Nexotec',
        moduleSubtitle: 'DMS',
        groups: navGroups,
        activeHref,
        // KAN-163 — `user.role` is the UserRole enum code (`gm`,
        // `service_advisor`); the sidebar shows its translated job title.
        user: {
          name: `${user.firstName} ${user.lastName}`,
          email: user.email,
          role: t(`userRole.${user.role}`),
          photoUrl: user.hasPhoto ? (ownPhoto.data ?? null) : null,
        },
        uiLanguage,
        onLanguageChange: setUiLanguage,
        onSignOut: () => {
          logout().then(() => navigate('/login'))
        },
        // KAN-910 (D-A-46): My account, then the status page — every user's; the
        // indicator stays the Betriebs-Admin's (on the account card).
        accountEntries: [
          { label: t('shell.sidebar.accountSecurity'), href: '/account/profile', icon: ShieldCheck },
          { label: t('shell.nav.status'), href: STATUS_PATH, icon: Activity },
          // KAN-946 (§ Sidebar: «profile, preferences, reset all grid layouts and sign out»).
          { label: t('shell.resetGridLayouts.menu'), icon: RotateCcw, onSelect: () => setResetGridsOpen(true) },
        ],
        accountIndicator: statusIndicator,
        labels: {
          mainNavigation: t('shell.sidebar.mainNavigation'),
          expandSidebar: t('shell.sidebar.expandSidebar'),
          collapseSidebar: t('shell.sidebar.collapseSidebar'),
          soon: t('shell.sidebar.soon'),
          notifications: t('shell.sidebar.notifications'),
          notificationsSoon: t('shell.sidebar.notificationsSoon'),
          accountMenu: t('shell.sidebar.accountMenu'),
          language: t('shell.sidebar.language'),
          switchDealership: t('shell.sidebar.switchDealership'),
          signOut: t('shell.signOut'),
        },
        activeDealership: activeDealership ?? undefined,
        memberships,
        notifications: inboxReachable
          ? {
              unreadCount,
              onOpen: () => navigate('/notifications'),
              ariaLabel: t('notifications.bellLabel', { count: unreadCount }),
              active: location.pathname === '/notifications',
            }
          : undefined,
        onSwitchDealership: (dealershipId) => {
          // KAN-1655: the page is mounted anew (`PerSession`), so typed entries are asked about first (ADR-401).
          beforeSwitch.leave(() => {
            setSwitchError(null)
            // KAN-237 — a refused switch is said, in the UI language, and
            // the active dealership stays as it was. A 401 has already ended
            // the session (AuthProvider) and routes to the login screen, so
            // it gets no message here.
            switchDealership(dealershipId).catch((err: unknown) => {
              if (err instanceof ApiError && err.status === 401) return
              setSwitchError(
                noAnswerText(t, err) ??
                  t(
                    err instanceof ApiError && err.status === 403
                      ? 'shell.switchDealershipError.notAMember'
                      : 'shell.switchDealershipError.failed',
                  ),
              )
            })
          })
        },
        // KAN-452 — the public Terms of Use and Privacy Policy, at the foot
        // of the account menu (the shell has no footer of its own; account
        // chrome lives in the sidebar's foot). They open in a new tab, so
        // the screen underneath — a half-built offer — is never lost.
        footerLinks: [
          { label: t('legal.termsLink'), href: LEGAL_TERMS_PATH },
          { label: t('legal.privacyLink'), href: LEGAL_PRIVACY_PATH },
        ],
        linkComponent: Link,
      }}
      // KAN-104 item 1 (FR-UI-07): the dashboard is the breadcrumb's root,
      // a link on every other screen.
      topbar={{
        search: buildGlobalSearch(
          t,
          navigate,
          readableModules,
          activeDealership?.id,
          (query) => findScreens(query, { ...audience, entitlements: administered.entitlements }, t),
          // KAN-914: with a customer's Betrieb open no record is looked for — those found would be Nexotec's own.
          !commissioning && (audience.isStaff || activeDealership?.status !== 'pending_onboarding'),
        ),
        // KAN-1259 (ADR-380 (1)): «+ Neu», grouped choices from any screen.
        // KAN-1876: left of it «Kommen» / «Gehen», for who stamps.
        actions: commissioning ? undefined : (
          <>
            <StampControl />
            <NewMenu entitlements={entitlements} />
          </>
        ),
        // With a customer's Betrieb open there is none: the dashboard is Nexotec's own (KAN-1706).
        breadcrumbRoot: commissioning ? undefined : { label: t('shell.nav.dashboard'), href: '/', icon: <LayoutDashboard size={14} /> },
        linkComponent: Link,
      }}
      // KAN-275 — ADR-081 (option D): staging runs no outbox worker, so no
      // event consumer and no nightly job runs there. Say so on every
      // signed-in screen (ADR-084) rather than let a tester read a missing
      // pipeline item as a bug. Build-time setting, never the environment's
      // name.
      // KAN-221 PR-6: the support-access banner shares the slot, stacked above
      // the deployment notice when both apply — never a second banner.
      notice={notice}
    >
      {/* § ADR-059 — mounted once, here, so any screen in the app can open
          an overlay via useOverlay() without knowing where the stack
          itself lives. Inside AppShell (not wrapping it) so overlaid
          content still renders within the same BreadcrumbProvider —
          useSetBreadcrumb(null) on the embedded side is what stops that
          from being a problem, not moving the provider around it. */}
      <PerSession>
        <OverlayProvider closeLabel={t('common.overlay.close')}>
          {/* KAN-237 — the DMS's refused-action pattern: an inline red
              alert above the content, dismissable, never the ADR-084
              notice strip (that slot is for deployment-level notices). */}
          {switchError && (
            <Alert
              color="red"
              role="alert"
              mb="md"
              withCloseButton
              closeButtonLabel={t('shell.switchDealershipError.dismiss')}
              onClose={() => setSwitchError(null)}
            >
              {switchError}
            </Alert>
          )}
          {/* KAN-946: what the breadcrumb says while the screen's code is on its way. */}
          <PendingTrailContext.Provider value={pendingTrail(visibleGroups, activeHref, t)}>{children}</PendingTrailContext.Provider>
          <ResetGridLayoutsDialog opened={resetGridsOpen} onClose={() => setResetGridsOpen(false)} />
        </OverlayProvider>
      </PerSession>
      {beforeSwitch.question}
    </AppShell>
  )
}
