import { useState, type ReactNode } from 'react'
import { Alert } from '@mantine/core'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import {
  Activity,
  Archive,
  Building2,
  Cable,
  CalendarDays,
  Car,
  CarFront,
  ChartColumn,
  Cog,
  Database,
  Globe,
  FileArchive,
  FileText,
  Handshake,
  Headset,
  Hash,
  Languages,
  LayoutDashboard,
  LifeBuoy,
  ListChecks,
  MapPin,
  Palette,
  Megaphone,
  FileImage,
  Plug,
  RotateCcw,
  Receipt,
  Scale,
  ServerCog,
  Settings,
  ShieldCheck,
  ShieldUser,
  Siren,
  SlidersHorizontal,
  Sparkles,
  Mail,
  Tags,
  UserCog,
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
import { useStatusPage } from '../hooks/useStatusPage'
import { useAuth } from '../auth/AuthContext'
import { isPlatformStaff, useMayAdministerBetrieb } from '../auth/administrationAccess'
import { STATUS_PATH } from '../components/ProtectedRoute'
import { LEGAL_PRIVACY_PATH, LEGAL_TERMS_PATH } from '../config/legalPages'
import { UiPreferencesProvider, useUiPreferencesContext } from '../hooks/UiPreferencesContext'
import { api, ApiError } from '../api/client'
import { contactName } from '../shared/displayNames'
import type {
  ContactPage,
  PartsArticlePage,
  SalesDealPage,
  ServiceOrderPage,
  StatusState,
  StockItemPage,
  ValuationPage,
  VehicleSearchResult,
} from '../api/types'
import { filterNavGroupsByEntitlements } from './navEntitlements'
import { useNavGroupsOpen } from './useNavGroupsOpen'
import { useUnreadNotificationCount } from '../hooks/useNotifications'
import { useApplyUiLanguage, useRebindPush, useSessionNotice } from '../shared/sessionDuties'
import { formatDocumentTitle } from '../shared/documentTitle'
import { ResetGridLayoutsDialog } from './ResetGridLayoutsDialog'
import { NewMenu } from './NewMenu'

/** The ids of the two collapsible groups (KAN-910). */
const ADMINISTRATION_GROUP = 'administration'
const NEXOTEC_GROUP = 'nexotec'

interface NavAudience {
  /** The active Betrieb's Betriebs-Admin flag, or platform staff (`useMayAdministerBetrieb`). */
  mayAdminister: boolean
  isStaff: boolean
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
// for left out (navEntitlements). «Verwaltung» is shown only to the Betriebs-Admin
// of the active Betrieb and to platform staff; «Nexotec» only to platform staff.
// Both are collapsible, closed at sign-in. Hiding a menu is presentation, never
// a permission: every endpoint keeps its own matrix row (FR-A-59, A-RULE-7), and
// a Verwaltung address opened without the flag shows the refusal page
// (`RequireBetriebsAdmin`).
function buildNavGroups(t: (key: string) => string, audience: NavAudience, state: NavGroupState): NavGroupConfig[] {
  const groups: NavGroupConfig[] = [
    {
      // No `label` — a single top-level entry above Master Data, not its
      // own labelled group (§ Sidebar: "a sidebar entry above Master
      // Data", not a section of one).
      items: [{ label: t('shell.nav.dashboard'), href: '/', icon: LayoutDashboard, status: 'active' }],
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
        // KAN-809 — the planner (PL1): one day of a location. Shown with the aftersales
        // module (navEntitlements); the API's 403/404 decide who uses it (A-RULE-7).
        { label: t('shell.nav.planner'), href: '/planner', icon: CalendarDays, status: 'active' },
        // KAN-810 — the workshop orders (D1), «Aufträge» (slice 1, X7). Shown with the
        // aftersales module (navEntitlements); the API decides who uses it (A-RULE-7).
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
      // screens (Dealer Administration, A-RULE-0). KAN-910 PR-1 keeps its entries as
      // they were; PR-2 and PR-3 fold them into four menus. Each screen's endpoint
      // keeps its own matrix row — the comments name who reads and writes there.
      collapsible: true,
      id: ADMINISTRATION_GROUP,
      label: t('shell.nav.administration'),
      icon: Settings,
      open: state.isOpen(ADMINISTRATION_GROUP),
      onOpenChange: (open) => state.setOpen(ADMINISTRATION_GROUP, open),
      items: [
        // KAN-214 — Setup: the checklist and «Betrieb aktivieren» (D-A-21). The manager's at the API (`setup_checklist`).
        { label: t('shell.nav.setup'), href: '/administration/setup', icon: ListChecks, status: 'active' },
        // KAN-203 — Business (A-RULE-0: the one place the Betrieb's master data is
        // configured). Any role reads at the API; the writes are the manager's.
        { label: t('shell.nav.business'), href: '/administration/business', icon: Building2, status: 'active' },
        // KAN-204 — Locations. Any role reads at the API; the manager writes (`locations`).
        { label: t('shell.nav.locations'), href: '/administration/locations', icon: MapPin, status: 'active' },
        // KAN-205 — Logo and colours (PRD «Logo and brand assets»). Any role reads, the manager writes.
        { label: t('shell.nav.branding'), href: '/administration/branding', icon: Palette, status: 'active' },
        // KAN-225 — Publishing (PRD «Publishing profile»): what the Betrieb's website shows.
        // Any role reads, inventory and the manager write; shown with `sales` (navEntitlements).
        { label: t('shell.nav.publishing'), href: '/administration/publishing', icon: Megaphone, status: 'active' },
        // KAN-206 — Letterhead and template (PRD «Branding and documents»). Any role reads; the manager writes and previews.
        { label: t('shell.nav.letterhead'), href: '/administration/letterhead', icon: FileImage, status: 'active' },
        // KAN-200 — Users. Manager-only at the API (`dealership_users`).
        { label: t('shell.nav.users'), href: '/administration/users', icon: UserCog, status: 'active' },
        // KAN-221 PR-6 — Support sessions (FR-A-15): every session Nexotec staff held in
        // the Betrieb. Manager-only at the API (`support_session_log`).
        { label: t('shell.nav.supportSessions'), href: '/administration/support-sessions', icon: Headset, status: 'active' },
        // KAN-208 — Standard texts. Any role reads; a category is written by the manager or its delegate (FR-A-28).
        { label: t('shell.nav.standardTexts'), href: '/administration/texts', icon: FileText, status: 'active' },
        // KAN-227 — AI texts (D-A-33): the Betrieb's own AI provider in use and its prompts.
        // Inventory and sales read, the manager writes.
        { label: t('shell.nav.aiTexts'), href: '/administration/ai', icon: Sparkles, status: 'active' },
        // KAN-215 — Mails an Kontakte (D-A-28 as re-cut 2026-11-14): the Betrieb's shared
        // mailbox. Finance and the manager read, the manager connects.
        { label: t('shell.nav.contactMail'), href: '/administration/mail', icon: Mail, status: 'active' },
        // KAN-207 — Number ranges. Any role reads; the manager edits an open range, platform staff a frozen one (A-RULE-3).
        { label: t('shell.nav.numberRanges'), href: '/administration/number-ranges', icon: Hash, status: 'active' },
        // KAN-963 (ruling 197) — Werkstatt (Dealer Administration, revision 1.3): one menu whose
        // tabs are the labour rates (KAN-806, D-A-19), the service catalogue (KAN-818, S1), the
        // planner's resources (KAN-808, S7) and Parts' settings (slice 2, section 5). No
        // sub-entries: the tabs are on the page. Each tab's endpoints say who reads and who
        // writes. Shown with the aftersales module (navEntitlements).
        { label: t('shell.nav.workshop'), href: '/administration/workshop', icon: Wrench, status: 'active' },
        // KAN-466 — Contact groups. Any role reads; the manager switches a group on or off (A-RULE-0).
        { label: t('shell.nav.contactGroups'), href: '/administration/contact-groups', icon: Tags, status: 'active' },
        // KAN-805 — Settings: the areas whose declared settings the Betrieb configures
        // (A-RULE-0). Any role reads; the manager writes; an area of a module the Betrieb lacks is not listed.
        { label: t('shell.nav.settings'), href: '/administration/settings', icon: SlidersHorizontal, status: 'active' },
        // KAN-218 — Data export (D-A-31, FR-A-44). The manager's at the API (`data_export`).
        { label: t('shell.nav.dataExport'), href: '/administration/export', icon: FileArchive, status: 'active' },
        // KAN-222 — Integrations (FR-A-19…23, A-RULE-0). Manager-only at the API
        // (`integration_connections`); platform staff are sent on to Anbieter.
        { label: t('shell.nav.integrations'), href: '/administration/integrations', icon: Plug, status: 'active' },
      ],
    })
  }

  if (audience.isStaff) {
    groups.push({
      // KAN-910 — Nexotec's own screens, platform staff's only. PR-1 keeps the nine
      // entries as they were; PR-4 folds them into menus. The label is the product's
      // name, the same in every language.
      collapsible: true,
      id: NEXOTEC_GROUP,
      label: t('shell.productName'),
      icon: ServerCog,
      open: state.isOpen(NEXOTEC_GROUP),
      onOpenChange: (open) => state.setOpen(NEXOTEC_GROUP, open),
      items: [
        // KAN-202 — account recovery (FR-AU-25…27). Staff-only at the API.
        { label: t('shell.nav.accountRecovery'), href: '/administration/account-recovery', icon: LifeBuoy, status: 'active' },
        // Reference data: platform staff write; a dealer user still reads it at its address (KAN-471).
        { label: t('shell.nav.referenceData'), href: '/settings/reference', icon: Languages, status: 'active' },
        // KAN-209 — Translations (D-A-23). Platform staff write at the API; anyone reads.
        { label: t('shell.nav.translations'), href: '/platform/translations', icon: Globe, status: 'active' },
        // KAN-210 — Onboarding. Staff-only at the API.
        { label: t('shell.nav.onboarding'), href: '/platform/onboarding', icon: Building2, status: 'active' },
        // KAN-221 PR-6 — Platform users: Nexotec staff, their second factor and support
        // sessions, grant and revoke (ADR-188). Staff-only at the API.
        { label: t('shell.nav.platformUsers'), href: '/platform/users', icon: ShieldUser, status: 'active' },
        // KAN-218 — Offboarding (FR-A-45). Staff-only at the API.
        { label: t('shell.nav.offboarding'), href: '/platform/offboarding', icon: Archive, status: 'active' },
        // KAN-222 — Providers: every Betrieb's connections. Staff-only at the API.
        { label: t('shell.nav.providers'), href: '/platform/providers', icon: Cable, status: 'active' },
        // KAN-214 — Legal documents (FR-A-39): the ToS and DPA versions. Staff-only at the API.
        { label: t('shell.nav.legalDocuments'), href: '/platform/legal-documents', icon: Scale, status: 'active' },
        // KAN-223 — Nexotec status (D-A-38): the incidents every Betrieb's status page shows. Staff-only at the API.
        { label: t('shell.nav.platformStatus'), href: '/platform/status', icon: Siren, status: 'active' },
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
    // For every kind but contacts and vehicles: a role whose matrix row
    // refuses the list (403, e.g. the technician — KAN-869) or a module the
    // Betrieb is not licensed for (404, D-A-04) simply has no group:
    // presentation only, the API stays the boundary. Anything else is a
    // failed search.
    if (err instanceof ApiError && (err.status === 403 || err.status === 404)) return null
    throw err
  }
}

/**
 * § FR-UI-08 — cross-entity search (KAN-922, ADR-255: «it should cover
 * all», Anto). Each kind is read from its own context's list endpoint, in
 * parallel: one hop each, no endpoint that joins contexts, so rule 11 holds
 * and every source applies its own tenant scope and matrix row. Contacts and
 * vehicles always; stock cars, offers and contracts, and valuations when the
 * Betrieb is licensed for `sales`, workshop orders and articles when it is for
 * `aftersales` (navEntitlements' rule). Stock's search finds a car by its
 * Stammnummer and Kontrollschild too (Vehicle names the car,
 * `vehicle.public.search_targets`).
 *
 * KAN-1332 (ADR-NEW-1332): `draftByNumber` lets a draft offer be found by its
 * whole number, though the Sales list never shows one. An article's number is
 * free text, so many articles can hold what was typed: the one whose number it
 * is comes from a read of its own and stands first.
 */
function buildGlobalSearch(
  t: (key: string) => string,
  navigate: (path: string) => void,
  entitlements: readonly string[],
  dealershipId: string | undefined,
): GlobalSearchProps {
  const withSales = entitlements.includes('sales')
  const withAftersales = entitlements.includes('aftersales')
  return {
    placeholder: t('shell.globalSearch.placeholder'),
    recentsLabel: t('shell.globalSearch.recents'),
    noResultsLabel: t('shell.globalSearch.noResults'),
    errorLabel: t('shell.globalSearch.error'),
    onSearch: async (typed) => {
      // A number pasted with a space around it is still that number.
      const query = typed.trim()
      if (query === '') return []
      const q = encodeURIComponent(query)
      const limit = GLOBAL_SEARCH_LIMIT_PER_ENTITY
      const articles =
        withAftersales && dealershipId && asksForAnArticle(query)
          ? `/dealerships/${dealershipId}/parts/articles`
          : null
      const [contacts, vehicles, stock, deals, valuations, orders, articleOfThatNumber, articlesFound] = await Promise.all([
        // Contacts and vehicles are every role's and every Betrieb's: any refusal there is a failed search.
        api.get<ContactPage>(`/contacts?q=${q}&limit=${limit}`),
        api.get<VehicleSearchResult>(`/vehicle-mdm/search?q=${q}`),
        withSales ? readable(() => api.get<StockItemPage>(`/inventory/stock-items?q=${q}&limit=${limit}`)) : null,
        withSales ? readable(() => api.get<SalesDealPage>(`/sales/deals?q=${q}&draftByNumber=true&limit=${limit}`)) : null,
        withSales ? readable(() => api.get<ValuationPage>(`/valuations?q=${q}&limit=${limit}`)) : null,
        withAftersales ? readable(() => api.get<ServiceOrderPage>(`/service-orders?q=${q}&limit=${limit}`)) : null,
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
        groups.push({
          key: 'deals',
          label: t('shell.nav.sales'),
          items: deals.items.map((d) => ({
            id: d.id,
            identifier: d.number,
            label: d.contactLabel ?? d.vehicleLabel ?? d.number,
            // The shell reaches no module (module-boundaries.test.ts): the entity type's label by its key.
            sublabel: [
              t(`salesEnums.entityType.${d.entityType}`),
              // Why a contract answers an offer's number: it was made from that offer.
              d.entityType === 'contract' && d.offerNumber?.toLowerCase().includes(query.toLowerCase())
                ? `${t('salesEnums.entityType.offer')} ${d.offerNumber}`
                : null,
              d.status === 'draft' ? t('salesEnums.dealStatus.draft') : null,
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
      return groups.filter((group) => group.items.length > 0)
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
  // KAN-946 — «Alle Grid-Layouts zurücksetzen» asks first (UI/UX Specification, «Global reset»).
  const [resetGridsOpen, setResetGridsOpen] = useState(false)

  // KAN-223 (Q2 A): the status indicator is the active Betrieb's managers'
  // only — a salesperson cannot fix a bank account or a domain.
  const statusIndicator = useStatusIndicator(
    activeDealership?.id ?? '',
    isActiveDealershipManager && !mfaEnrolmentRequired,
    t
  )
  const audience = { mayAdminister: useMayAdministerBetrieb(), isStaff: isPlatformStaff(user) }

  // The sidebar matches `item.href` exactly. Most nav routes are a single
  // segment (`/contacts`, `/stock`), but a couple are two
  // (`/settings/reference`) — take the longest nav href that prefixes the
  // current path so those still light up.
  const closedState: NavGroupState = { isOpen: () => false, setOpen: () => {} }
  const visibleGroups = filterNavGroupsByEntitlements(buildNavGroups(t, audience, closedState), entitlements)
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
  const navGroups = filterNavGroupsByEntitlements(buildNavGroups(t, audience, groupState), entitlements)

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
          setSwitchError(null)
          // KAN-237 — a refused switch is said, in the UI language, and
          // the active dealership stays as it was. A 401 has already ended
          // the session (AuthProvider) and routes to the login screen, so
          // it gets no message here.
          switchDealership(dealershipId).catch((err: unknown) => {
            if (err instanceof ApiError && err.status === 401) return
            setSwitchError(
              err instanceof ApiError && err.status === 403
                ? t('shell.switchDealershipError.notAMember')
                : t('shell.switchDealershipError.failed')
            )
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
        search: buildGlobalSearch(t, navigate, entitlements, activeDealership?.id),
        // KAN-1259 (ADR-380 (1)): «+ Neu», grouped choices from any screen.
        actions: <NewMenu entitlements={entitlements} />,
        breadcrumbRoot: { label: t('shell.nav.dashboard'), href: '/', icon: <LayoutDashboard size={14} /> },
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
        {children}
        <ResetGridLayoutsDialog opened={resetGridsOpen} onClose={() => setResetGridsOpen(false)} />
      </OverlayProvider>
    </AppShell>
  )
}
