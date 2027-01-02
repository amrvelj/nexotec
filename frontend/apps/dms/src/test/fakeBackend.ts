import { vi } from 'vitest'
import { GATED_CAPABILITIES } from '../auth/gatedCapabilities'
import { MODULE_SCREENS } from '../auth/moduleScreens'
import gridSchemas from '../api/gridSchemas.json'
import type { WorktimeStampState } from '../api/types'

// A fetch-level fake of the DMS API. Render tests stub `global.fetch` with
// this rather than mocking `api/client.ts` or any hook, so the real
// request path — `api.get`/`api.put`, the `/v1` base URL, the error
// taxonomy, the debounced preference PUT in `usePersistedPreference` — all
// execute exactly as in the browser. Matching is on pathname; the first
// route whose method and pattern match wins, so a test can shadow a
// default by declaring its own route first.

export interface FakeRequest {
  url: URL
  /** `url.pathname` with the client's `/v1` base prefix stripped — the
   * same string route patterns are tested against. */
  pathname: string
  method: string
  params: URLSearchParams
  body: unknown
  /** The real request headers (`Idempotency-Key`, `If-Match`, …) — a test
   * asserting optimistic-concurrency behaviour reads this rather than
   * re-deriving version state from response bodies alone. */
  headers: Headers
}

export type FakeHandler = (req: FakeRequest) => unknown

export interface FakeRoute {
  method?: string
  /** Tested against `url.pathname` (no query string, no `/v1` prefix — the
   * client's base URL already carries that, e.g. `/contacts`). */
  match: RegExp
  handler: FakeHandler
}

export interface RecordedCall {
  method: string
  path: string
  pathname: string
  params: URLSearchParams
  body: unknown
  headers: Headers
  /** KAN-532 — whether the request asked to outlive the page (`fetch`'s `keepalive`). */
  keepalive: boolean
}

export interface FakeBackend {
  calls: RecordedCall[]
  /** Calls matching a pathname pattern, newest last. */
  callsTo: (pattern: RegExp, method?: string) => RecordedCall[]
}

// KAN-506 — requests a fake backend has received and not answered yet
// (a handler still holding one), across every backend installed in this
// file. A request answered after the test ended settles its screen's state
// updates whenever it lands — after the file's jsdom has been torn down, if
// the test was the file's last: React's update then reads `window` and the
// run exits 1 with every test green. A file whose tests leave saves in
// flight waits for this to empty before the test ends.
const unanswered = new Set<RecordedCall>()

/** `METHOD /path` of every request no handler has answered yet. */
export function unansweredFakeRequests(): string[] {
  return [...unanswered].map((call) => `${call.method} ${call.path}`)
}

const DEFAULT_USER = {
  id: 'user-1',
  dealershipId: 'dealership-1',
  firstName: 'Test',
  lastName: 'Advisor',
  email: 'advisor@example.ch',
  phone: null,
  role: 'service_advisor',
  accessRoles: ['sales'],
  isDealerManager: false,
  employmentStatus: 'active',
  authIdentityId: 'auth-1',
  status: 'active',
  version: 1,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
}

const DEFAULT_DEALERSHIP = { id: 'dealership-1', legalName: 'Test Motors AG', status: 'active' }

// KAN-198: the default session is licensed for every module, so existing
// screen tests see every nav entry; a test about a workshop shadows /auth/me.
export const ALL_ENTITLEMENTS = ['sales', 'aftersales', 'parts', 'finance', 'reporting']
// KAN-430: likewise, the default session may write every row a screen asks
// about, so existing screen tests see every action; a test about a role
// that may not shadows /auth/me.
export const ALL_GATED_CAPABILITIES: string[] = [...GATED_CAPABILITIES]
// KAN-872: likewise, the default session reads every module with prices, as the manager does; a
// test about a reader «ohne Preise» shadows /auth/me.
export const ALL_READABLE_MODULES = (['stock', 'sales', 'valuations', 'workshop', 'contacts', 'vehicles'] as const).map(
  (module) => ({ module, withPrices: true }),
)

/** The `readableModules` the server sends that reader in a Betrieb with these entitlements: a module
 * the Betrieb does not hold is left out (KAN-872 PR-4). For a session written with its own list. */
export function readableModulesOf(entitlements: readonly string[]): typeof ALL_READABLE_MODULES {
  const licences = new Map<string, string>(Object.values(MODULE_SCREENS).map(({ module, licence }) => [module, licence]))
  return ALL_READABLE_MODULES.filter(({ module }) => {
    const licence = licences.get(module)
    return licence === undefined || entitlements.includes(licence)
  })
}

/** KAN-987: the default session, holding the active Betrieb's Betriebs-Admin flag — the session for
 * whom Verwaltung and every link into it are shown. A test passes it among its own routes, which
 * shadow the default `/auth/me`. */
export const BETRIEBS_ADMIN_SESSION: FakeRoute = {
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: DEFAULT_USER,
    activeDealership: DEFAULT_DEALERSHIP,
    memberships: [DEFAULT_DEALERSHIP],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: ALL_GATED_CAPABILITIES,
    readableModules: ALL_READABLE_MODULES,
    isActiveDealershipManager: true,
  }),
}

/** KAN-872: the default session with what its roles read in the Betrieb changed: a module mapped to
 * `null` is closed, one mapped to `false` is read «ohne Preise»; every other one with prices. */
export function readerSession(
  changed: Partial<Record<(typeof ALL_READABLE_MODULES)[number]['module'], false | null>>,
  over: { writableCapabilities?: string[]; entitlements?: string[] } = {},
): FakeRoute {
  const entitlements = over.entitlements ?? ALL_ENTITLEMENTS
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: DEFAULT_USER,
      activeDealership: DEFAULT_DEALERSHIP,
      memberships: [DEFAULT_DEALERSHIP],
      entitlements,
      writableCapabilities: over.writableCapabilities ?? ALL_GATED_CAPABILITIES,
      readableModules: readableModulesOf(entitlements)
        .filter(({ module }) => changed[module] !== null)
        .map((read) => ({ ...read, withPrices: changed[read.module] !== false })),
    }),
  }
}

/** The served schema of a list with these fields withheld from the reader, as `app/core/list_query.py`
 * serves it: named, neither sorting nor filtering. */
export function withheldSchemaRoute(listPath: keyof typeof gridSchemas, fields: readonly string[]): FakeRoute {
  const schema = gridSchemas[listPath] as { fields: { field: string }[] }
  return {
    method: 'GET',
    match: new RegExp(`^${gridSchemaPathOf(listPath).replace(/^\/v1/, '')}$`),
    handler: () => ({
      ...schema,
      fields: schema.fields.map((f) => (fields.includes(f.field) ? { ...f, withheld: true, sortable: false, operators: [] } : f)),
    }),
  }
}

// `gridSchemas.json` is keyed by the list endpoint a schema describes; its
// `…/grid-schema` sits beside a list that is not a collection — the Vehicles
// grid lists `/v1/vehicle-mdm/search`'s rows and serves its schema at
// `/v1/vehicle-mdm/grid-schema` (KAN-461 PR-3).
const GRID_SCHEMA_PATHS: Record<string, string> = {
  '/v1/vehicle-mdm/search': '/v1/vehicle-mdm/grid-schema',
}

function gridSchemaPathOf(listPath: string): string {
  return GRID_SCHEMA_PATHS[listPath] ?? `${listPath}/grid-schema`
}

// The `country` reference list (KAN-32) — a small stand-in for the ~250-row
// seed. Backs `useCountryOptions`, which every contact screen now hits.
// A test that cares about a specific country can shadow this route.
const DEFAULT_COUNTRY_VALUES = [
  ['CH', 'Schweiz', 'Suisse', 'Svizzera', 'Switzerland'],
  ['DE', 'Deutschland', 'Allemagne', 'Germania', 'Germany'],
  ['FR', 'Frankreich', 'France', 'Francia', 'France'],
  ['IT', 'Italien', 'Italie', 'Italia', 'Italy'],
  ['HR', 'Kroatien', 'Croatie', 'Croazia', 'Croatia'],
].map(([valueCode, labelDe, labelFr, labelIt, labelEn], i) => ({
  id: `country-${valueCode}`,
  listCode: 'country',
  valueCode,
  labelDe,
  labelFr,
  labelIt,
  labelEn,
  sortOrder: i,
  active: true,
  version: 1,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
  createdBy: null,
  updatedBy: null,
}))

/** `my-stamp` of somebody who does not stamp: no button in the top bar. */
const NOBODY_STAMPS: WorktimeStampState = { stamps: false, open: null, missing: [], noticeDue: false, hoursToday: [] }

// Infra endpoints every screen hits through its providers (AuthProvider,
// UiPreferencesProvider). Appended after the test's own routes so a test
// can still override any of them.
const INFRA_ROUTES: FakeRoute[] = [
  // KAN-461: a grid on the list-query layer reads its served schema first —
  // the backend's own, from the file `make generate-frontend-types` writes
  // (tests/test_kan461_grid_schemas_file.py keeps it current).
  ...Object.entries(gridSchemas).map(
    ([path, schema]): FakeRoute => ({
      method: 'GET',
      // A path parameter (`{dealership_id}`) matches any one segment (KAN-461 PR-4b).
      match: new RegExp(`^${gridSchemaPathOf(path).replace(/^\/v1/, '').replace(/\{[^}]+\}/g, '[^/]+')}$`),
      handler: () => schema,
    }),
  ),
  {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: DEFAULT_USER,
      activeDealership: DEFAULT_DEALERSHIP,
      memberships: [DEFAULT_DEALERSHIP],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities: ALL_GATED_CAPABILITIES,
      readableModules: ALL_READABLE_MODULES,
    }),
  },
  { method: 'GET', match: /\/me\/preferences\//, handler: () => ({ payload: {} }) },
  // KAN-946 — the global search reads the recently opened records out of it; none by default.
  { method: 'GET', match: /\/me\/preferences$/, handler: () => ({ items: [] }) },
  // KAN-37 — every address form asks whether Google Places Autocomplete is
  // on for the Betrieb. Off here, so existing screen tests see the plain
  // address fields; a test about the search field shadows this route and
  // adds the two Google routes (`/places:autocomplete`, `/places/{id}` —
  // matched on pathname like every other route, the host is in `req.url`).
  { method: 'GET', match: /\/dealerships\/[^/]+\/address-autocomplete$/, handler: () => ({ enabled: false, browserKey: null }) },
  { method: 'PUT', match: /\/me\/preferences\//, handler: () => ({ ok: true }) },
  // KAN-466 — the contact screens name contact groups through the Betrieb's
  // list; none by default. A test about them shadows this route.
  { method: 'GET', match: /\/dealerships\/[^/]+\/contact-groups$/, handler: () => ({ items: [] }) },
  // KAN-216 — the shell's bell asks for the unread count; none by default.
  { method: 'GET', match: /\/me\/notifications\/unread-count$/, handler: () => ({ count: 0 }) },
  // KAN-1876 — the shell asks whether the person stamps; nobody does by default.
  { method: 'GET', match: /\/dealerships\/[^/]+\/worktime\/my-stamp$/, handler: () => NOBODY_STAMPS },
  // KAN-221 PR-6 — the shell asks whether a support session runs on the
  // person; none by default. A test about the banner shadows this route.
  { method: 'GET', match: /\/me\/support-session$/, handler: () => ({ session: null }) },
  {
    method: 'GET',
    match: /\/reference-data\/country$/,
    handler: (req) => {
      const activeOnly = req.params.get('active') === 'true'
      return {
        items: DEFAULT_COUNTRY_VALUES.filter((v) => !activeOnly || v.active),
        nextCursor: null,
      }
    },
  },
  // KAN-1667 — the workshop order's «Schnellwahl» reads the Betrieb's active packages; none by
  // default. A test about them shadows this route.
  {
    method: 'GET',
    match: /\/dealerships\/[^/]+\/aftersales\/service-packages$/,
    handler: () => ({ items: [], quickChoice: { packageIds: [], version: 1, maximum: 12 } }),
  },
  // KAN-1668 — how many workshop orders a contact has: none by default, for each contact asked.
  {
    method: 'GET',
    match: /^\/service-orders\/contact-counts$/,
    handler: (req) => req.params.getAll('contactId').map((contactId) => ({ contactId, open: 0, done: 0 })),
  },
  // KAN-45 — the Contact 360's "Offers & contracts" tab fetches both,
  // filtered by contactId. A test that cares shadows these with its own.
  {
    method: 'GET',
    match: /\/sales\/offers$/,
    handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }),
  },
  {
    method: 'GET',
    match: /\/sales\/contracts$/,
    handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }),
  },
]

const JSON_HEADERS = { 'content-type': 'application/json' }

function toResponse(value: unknown): Response {
  if (value instanceof Response) return value
  if (value && typeof value === 'object' && '__status' in value) {
    const v = value as { __status: number; body?: unknown }
    if (v.__status === 204) return new Response(null, { status: 204 })
    return new Response(JSON.stringify(v.body ?? null), { status: v.__status, headers: JSON_HEADERS })
  }
  return new Response(JSON.stringify(value ?? null), { status: 200, headers: JSON_HEADERS })
}

/** Return this from a handler to send a non-200 (e.g. `status(409, body)`). */
export function status(code: number, body?: unknown) {
  return { __status: code, body }
}

// KAN-940 — the SPA reads reference lists batched (`GET /reference-data?
// listCodes=a,b`); tests declare them per list (`/reference-data/<list>`), the
// shape the server's per-list read has. A batch no route of its own answers is
// answered here the way the server does: each list's per-list route asked for
// every value (its cursor walked), a list whose route is missing or answers
// 404 named in `unknownListCodes`, and any other failure failing the whole
// request. Only the batched request is recorded — it is the one the browser
// sends; `referenceDataReads` finds the ones that carried a list.
async function answerReferenceBatch(routes: FakeRoute[], url: URL, headers: Headers): Promise<Response> {
  const codes = [...new Set((url.searchParams.get('listCodes') ?? '').split(',').filter(Boolean))]
  const answers = await Promise.all(
    codes.map(async (code) => {
      const listPath = `/reference-data/${code}`
      const route = routes.find((r) => (r.method ?? 'GET').toUpperCase() === 'GET' && r.match.test(listPath))
      if (!route) return { code, status: 404 }
      const items: unknown[] = []
      let cursor: string | null = null
      do {
        const listUrl = new URL(`${url.origin}/v1${listPath}`)
        listUrl.searchParams.set('limit', '100')
        if (cursor) listUrl.searchParams.set('cursor', cursor)
        const response = toResponse(
          await route.handler({ url: listUrl, pathname: listPath, method: 'GET', params: listUrl.searchParams, body: undefined, headers }),
        )
        if (!response.ok) return { code, status: response.status, response }
        const page = (await response.json()) as { items: unknown[]; nextCursor: string | null }
        items.push(...page.items)
        cursor = page.nextCursor
      } while (cursor)
      return { code, status: 200, items }
    }),
  )
  const failed = answers.find((a) => a.status !== 200 && a.status !== 404)
  if (failed?.response) return failed.response
  return toResponse({
    lists: answers.filter((a) => a.status === 200).map((a) => ({ listCode: a.code, items: a.items })),
    unknownListCodes: answers.filter((a) => a.status === 404).map((a) => a.code),
  })
}

/** The batched reference-data reads (KAN-940) that carried `listCode`. */
export function referenceDataReads(backend: FakeBackend, listCode: string): RecordedCall[] {
  return backend
    .callsTo(/^\/reference-data$/, 'GET')
    .filter((call) => (call.params.get('listCodes') ?? '').split(',').includes(listCode))
}

export function installFakeBackend(routes: FakeRoute[]): FakeBackend {
  const all = [...routes, ...INFRA_ROUTES]
  const calls: RecordedCall[] = []

  const fetchImpl = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const rawUrl = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const url = new URL(rawUrl, 'http://localhost:8000')
    const method = (init?.method ?? 'GET').toUpperCase()
    let body: unknown
    if (typeof init?.body === 'string') {
      try {
        body = JSON.parse(init.body)
      } catch {
        body = init.body
      }
    } else if (init?.body !== undefined && init.body !== null) {
      body = init.body // a binary upload (a Blob or File), recorded as sent
    }
    // The client's base URL carries the `/v1` prefix; routes are written
    // against the bare resource path (`/contacts`, `/me/preferences/ui`).
    const pathname = url.pathname.replace(/^\/v1(?=\/|$)/, '')
    const headers = new Headers(init?.headers)
    const call: RecordedCall = {
      method,
      path: pathname + url.search,
      pathname,
      params: url.searchParams,
      body,
      headers,
      keepalive: init?.keepalive === true,
    }
    calls.push(call)

    const route = all.find((r) => (r.method ?? 'GET').toUpperCase() === method && r.match.test(pathname))
    if (!route && method === 'GET' && pathname === '/reference-data' && url.searchParams.has('listCodes')) {
      unanswered.add(call)
      try {
        return await answerReferenceBatch(all, url, headers)
      } finally {
        unanswered.delete(call)
      }
    }
    if (!route) {
      return new Response(
        JSON.stringify({ error: { code: 'not_found', message: `fakeBackend: no route for ${method} ${pathname}` } }),
        { status: 404, headers: JSON_HEADERS },
      )
    }
    // A handler may return a promise — a test holds a request "in flight"
    // until it resolves it (KAN-288).
    unanswered.add(call)
    try {
      return toResponse(await route.handler({ url, pathname, method, params: url.searchParams, body, headers }))
    } finally {
      unanswered.delete(call)
    }
  }

  vi.stubGlobal('fetch', vi.fn(fetchImpl))

  return {
    calls,
    callsTo: (pattern, method) => calls.filter((c) => pattern.test(c.pathname) && (!method || c.method === method.toUpperCase())),
  }
}
