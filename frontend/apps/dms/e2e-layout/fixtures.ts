import { readFileSync } from 'node:fs'

import { test as base, type Page } from '@playwright/test'

import type {
  ContactOrderCounts,
  DealershipMembershipSummary,
  LoginResponse,
  ReferenceValueBatch,
  ServicePackageList,
  UserRead,
  WorktimeStampState,
} from '../src/api/types'

// KAN-986: the API as a staff session sees it, answered in the page — the
// layout lane needs the shell, not the data. A staff user (`platform_admin`)
// sees both collapsible groups, «Verwaltung» and «Nexotec» (KAN-910).
const DEALERSHIP: DealershipMembershipSummary = { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' }

// KAN-1102: typed as the API's `UserRead`, so `role` must be a UserRole code
// (a job title). `platform_admin` is an access role: as `role` it left the
// sidebar's card reading «MISSING I18N KEY: userRole.platform_admin».
const STAFF_USER: UserRead = {
  id: 'user-1',
  dealershipId: DEALERSHIP.id,
  firstName: 'Nora',
  lastName: 'Staff',
  email: 'staff@example.ch',
  phone: null,
  role: 'admin',
  accessRoles: ['platform_admin'],
  isDealerManager: false,
  employmentStatus: 'active',
  authIdentityId: 'auth-1',
  hasPhoto: false,
  createdBy: null,
  updatedBy: null,
  status: 'active',
  version: 1,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}

// The whole session: `Required`, because the API types some session fields as optional and the app reads a missing one
// as «nothing» — without `readableModules` every module screen of this lane says «Kein Zugriff» (KAN-872). The next
// new session field fails `tsc -b` here instead.
const STAFF_SESSION: Required<LoginResponse> = {
  user: STAFF_USER,
  activeDealership: DEALERSHIP,
  memberships: [DEALERSHIP],
  entitlements: ['sales', 'aftersales', 'parts', 'finance', 'reporting'],
  writableCapabilities: [],
  // What the server gives platform staff: every module, with prices.
  readableModules: (['stock', 'sales', 'valuations', 'workshop', 'contacts', 'vehicles'] as const).map((module) => ({
    module,
    withPrices: true,
  })),
  isActiveDealershipManager: false,
  mayDeliverEventsOnDemand: false,
  mfaEnrolmentRequired: false,
  legalAcceptanceDue: null,
}

// The served list-query schemas (`…/grid-schema`), as generated from the backend: a grid on
// the list-query layer builds its filters from one, and an empty list in its place crashed the
// Users screen these tests open, sidebar and all (KAN-461 PR-4b moved Users onto it).
const GRID_SCHEMAS = JSON.parse(readFileSync(new URL('../src/api/gridSchemas.json', import.meta.url), 'utf8')) as Record<
  string,
  unknown
>

function gridSchema(path: string): unknown {
  const listPath = `/v1${path.replace(/\/grid-schema$/, '')}`
  // The vehicle register's list is `…/search` beside its `…/grid-schema` (KAN-1181: without this
  // the Vehicles screen crashed in the lane).
  const key = Object.keys(GRID_SCHEMAS).find((pattern) => {
    const listed = new RegExp(`^${pattern.replace(/\{[^}]+\}/g, '[^/]+')}$`)
    return listed.test(listPath) || listed.test(`${listPath}/search`)
  })
  return key ? GRID_SCHEMAS[key] : undefined
}

// KAN-1216: the reference-values batch (`GET /reference-data?listCodes=…`, KAN-940) in its own
// shape — each list asked for, with no values. The generic list answer below carries no `lists`,
// and the batch's reader threw on it («Cannot read properties of undefined (reading 'map')»,
// an unhandled rejection on every layout run).
function referenceValueBatch(search: URLSearchParams): ReferenceValueBatch {
  const codes = (search.get('listCodes') ?? '').split(',').filter(Boolean)
  return { lists: codes.map((listCode) => ({ listCode, items: [] })), unknownListCodes: [] }
}

// KAN-1731: how many workshop orders a contact has (KAN-1668) comes as a list, one entry for each
// contact asked: none. The generic list answer below is no list, and every page naming a contact crashed.
function contactOrderCounts(search: URLSearchParams): ContactOrderCounts[] {
  return search.getAll('contactId').map((contactId) => ({ contactId, open: 0, done: 0 }))
}

// The Betrieb's packages carry the «Schnellwahl» beside the list (KAN-1667): no package, none chosen.
const NO_PACKAGES: ServicePackageList = { items: [], quickChoice: { packageIds: [], version: 1, maximum: 12 } }

// KAN-1876: the shell asks whether the person stamps. Nobody does by default: no button in the top bar.
const NOBODY_STAMPS: WorktimeStampState = { stamps: false, open: null, missing: [], noticeDue: false, hoursToday: [] }

/** What a test may set on the session: what the signed-in user may write (none by default), so a screen shows its
 * write controls as a manager sees them; the Betriebe he belongs to beside the active one; and what `my-stamp` answers. A
 * Nexotec account never stamps, so with a `stamp` the user is one of the Betrieb's own people instead. */
export interface SessionOptions {
  writableCapabilities?: readonly string[]
  furtherMemberships?: readonly DealershipMembershipSummary[]
  stamp?: Partial<WorktimeStampState>
}

function answer(method: string, path: string, search: URLSearchParams, session: SessionOptions): unknown {
  if (method !== 'GET') return { ok: true }
  if (path === '/reference-data') return referenceValueBatch(search)
  if (path.endsWith('/grid-schema')) {
    const schema = gridSchema(path)
    if (schema) return schema
  }
  if (path === '/auth/me') {
    const { writableCapabilities = [], furtherMemberships = [], stamp } = session
    const own = stamp && { user: { ...STAFF_USER, accessRoles: ['service_advisor'] } }
    return { ...STAFF_SESSION, ...own, writableCapabilities, memberships: [DEALERSHIP, ...furtherMemberships] }
  }
  if (path.startsWith('/me/preferences/')) return { payload: {} }
  if (path === '/me/notifications/unread-count') return { count: 0 }
  if (/^\/dealerships\/[^/]+\/worktime\/my-stamp$/.test(path)) return { ...NOBODY_STAMPS, ...session.stamp }
  if (path === '/me/support-session') return { session: null }
  if (path === '/service-orders/contact-counts') return contactOrderCounts(search)
  if (/^\/dealerships\/[^/]+\/aftersales\/service-packages$/.test(path)) return NO_PACKAGES
  // KAN-1784: «Mein Tag» of the workshop (`MyDayRead`, whose `jobs` the server always sends) and its search.
  if (path === '/technician/today') return { jobs: [], runningClock: null }
  if (path === '/technician/jobs') return []
  // Every list the screen behind the sidebar reads: empty.
  const empty = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  // The vehicle register's one search box answers in its own shape (`VehicleSearchResult`).
  if (path === '/vehicle-mdm/search') return { filtered: empty, pickerCandidates: [], resolved: null }
  return empty
}

// KAN-1218: a layout run fails on a page error — an uncaught exception or an unhandled rejection
// in the app. Before, one showed only in Vite's forwarded console, and Vite forwards it only when
// it detects an agent: run by hand or on CI it was silent (KAN-1216's reference-values crash).
// Every layout test takes `test` from here; its `page` collects the page's errors while the test
// runs and fails the test after it with each one named. The test's own assertions are untouched.
const WATCHED = new WeakSet<Page>()

function described(error: Error): string {
  return error.stack ?? `${error.name}: ${error.message}`
}

export const test = base.extend({
  page: async ({ page }, provide) => {
    const errors: Error[] = []
    page.on('pageerror', (error) => errors.push(error))
    WATCHED.add(page)
    await provide(page)
    if (errors.length > 0) {
      throw new Error(
        `the page threw ${errors.length} uncaught error(s) during the test (KAN-1218):\n\n` +
          errors.map(described).join('\n\n'),
      )
    }
  },
})

/** Answers every `/v1/*` request of the page from the fixtures above. */
export async function serveStaffSession(page: Page, session: SessionOptions = {}): Promise<void> {
  // A page from `@playwright/test`'s own `test` collects no page errors: refused, not silent.
  if (!WATCHED.has(page)) {
    throw new Error("a layout test takes `test` from './fixtures', whose page fails the test on a page error (KAN-1218)")
  }
  await page.route('**/v1/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^\/v1/, '')
    await route.fulfill({ json: answer(request.method(), path, url.searchParams, session) })
  })
}
