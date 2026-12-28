import { useEffect } from 'react'
import type { GlobalSearchResultItem } from '@nexotec/ui-kit'
import { api, ApiError } from '../api/client'
import type {
  ContactRead,
  PartsArticleRead,
  ReadableModule,
  SalesContractRead,
  SalesOfferRead,
  ServiceOrderRead,
  StockItemRead,
  ValuationRead,
  VehicleMdmDetailRead,
} from '../api/types'
import { readsScreen, type ModuleScreen } from '../auth/moduleScreens'
import { signedInUserId } from '../auth/signedInUser'
import { contactName } from '../shared/displayNames'

/**
 * KAN-946 (FR-UI-08, «Recents»; ADR-479): the records the user opened last, shown by the global search
 * while nothing is typed. Stored per user in the preference model's `recent:<entity>` scopes, ten per kind:
 * the record's id, the Betrieb it was opened in and when — never a name, a plate or a number, so no personal
 * data is copied into a preference and nothing there has to follow a correction, a merge or an erasure. What
 * a row says is read from the record itself when the search opens, under its own tenant scope and matrix row:
 * a record that is gone, closed to the role or another Betrieb's has no row.
 */

/** What the specification caps a kind at, and what the search shows of all kinds together. */
export const RECENTS_CAP = 10

const SCOPE_PREFIX = 'recent:'

interface RecentEntry {
  id: string
  dealershipId: string
  openedAt: string
}

interface RecentPayload {
  schemaVersion: 1
  items: RecentEntry[]
}

export interface RecentSession {
  dealershipId: string
  readableModules: readonly ReadableModule[]
  t: (key: string) => string
}

interface RecentKind {
  entity: string
  /** The address of its detail screen, up to the id. */
  path: string
  /** The screen the role must read; contacts and vehicles are every role's. */
  screen?: ModuleScreen
  /** null: the record is no longer one of its own (merged into another), or not in a list yet (a draft offer). */
  read: (id: string, session: RecentSession) => Promise<Omit<GlobalSearchResultItem, 'id' | 'href'> | null>
}

const line = (...parts: (string | null | undefined)[]) => parts.filter(Boolean).join(' · ')

const KINDS: RecentKind[] = [
  {
    entity: 'contact',
    path: '/contacts/',
    read: async (id, { t }) => {
      const c = await api.get<ContactRead>(`/contacts/${id}`)
      if (c.lifecycleStatus === 'merged') return null
      return {
        identifier: c.contactNumber,
        label: contactName(c),
        sublabel: line(t('shell.nav.contacts'), c.address && `${c.address.addressPostalCode} ${c.address.addressLocality}`),
      }
    },
  },
  {
    entity: 'vehicle',
    path: '/vehicles/',
    read: async (id, { t }) => {
      const v = await api.get<VehicleMdmDetailRead>(`/vehicle-mdm/${id}`)
      if (v.mergedIntoVehicleId) return null
      return { identifier: v.vin, label: line(v.make, v.model) || v.vehicleNumber, sublabel: line(t('shell.nav.vehicles'), v.currentPlate) }
    },
  },
  {
    entity: 'stockItem',
    path: '/stock/',
    screen: '/stock',
    read: async (id, { t }) => {
      const s = await api.get<StockItemRead>(`/inventory/stock-items/${id}`)
      return { identifier: s.stockNumber, label: s.vehicleLabel, sublabel: line(t('shell.nav.inventory'), s.plate, s.vin) }
    },
  },
  {
    entity: 'offer',
    path: '/sales/offers/',
    screen: '/sales',
    read: async (id, { t }) => {
      const o = await api.get<SalesOfferRead>(`/sales/offers/${id}`)
      // A draft stands in no list (KAN-1695); once generated it is the same record at the same address.
      if (o.status === 'draft') return null
      return {
        identifier: o.offerNumber ?? t('salesEnums.withoutNumber'),
        label: o.contactLabel ?? o.vehicleLabel ?? t('salesEnums.entityType.offer'),
        sublabel: line(t('salesEnums.entityType.offer'), o.contactLabel && o.vehicleLabel),
      }
    },
  },
  {
    entity: 'contract',
    path: '/sales/contracts/',
    screen: '/sales',
    read: async (id, { t }) => {
      const c = await api.get<SalesContractRead>(`/sales/contracts/${id}`)
      return {
        identifier: c.contractNumber,
        label: c.contactLabel ?? c.vehicleLabel ?? c.contractNumber,
        sublabel: line(t('salesEnums.entityType.contract'), c.contactLabel && c.vehicleLabel),
      }
    },
  },
  {
    entity: 'valuation',
    path: '/valuations/',
    screen: '/valuations',
    read: async (id, { t }) => {
      const v = await api.get<ValuationRead>(`/valuations/${id}`)
      return {
        identifier: v.valuationNumber,
        label: [v.vehicleMake, v.vehicleModel].filter(Boolean).join(' ') || v.vehicleVin || v.valuationNumber,
        sublabel: line(t('shell.nav.valuations'), v.contactLabel),
      }
    },
  },
  {
    entity: 'serviceOrder',
    path: '/aftersales/orders/',
    screen: '/aftersales',
    read: async (id, { t }) => {
      const o = await api.get<ServiceOrderRead>(`/service-orders/${id}`)
      return { identifier: o.orderNumber, label: o.contact.label, sublabel: line(t('shell.nav.orders'), o.vehicleLabel) }
    },
  },
  {
    entity: 'article',
    path: '/parts/articles/',
    screen: '/parts',
    read: async (id, { t, dealershipId }) => {
      const a = await api.get<PartsArticleRead>(`/dealerships/${dealershipId}/parts/articles/${id}`)
      return { identifier: a.number, label: a.name, sublabel: line(t('shell.nav.parts'), a.manufacturer, a.manufacturerNumber) }
    },
  },
]

const RECORD_ID = /^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:\/|$)/i

/** The record a detail screen's address names, or null for any other screen. */
export function recordAt(pathname: string): { entity: string; id: string } | null {
  for (const { entity, path } of KINDS) {
    const id = pathname.startsWith(path) ? RECORD_ID.exec(pathname.slice(path.length))?.[1] : undefined
    if (id) return { entity, id }
  }
  return null
}

const entriesOf = (payload: Partial<RecentPayload>): RecentEntry[] => (Array.isArray(payload.items) ? payload.items : [])

// One after the other: two records opened in quick succession would else both read the list without the other.
let writing: Promise<void> = Promise.resolve()
const OUTLIVES_SESSION = { outlivesSession: true }

/** Puts a record first in its kind's list. Read before it is written, so another tab's or device's entries
 * stay. Never blocks and never says anything: a list of shortcuts is no reason for an error. */
export function rememberOpened(record: { entity: string; id: string }, dealershipId: string): Promise<void> {
  const openedAt = new Date().toISOString()
  // The user's own list, whichever Betrieb is on by then, and never another user's (KAN-1645): the next record
  // waits for this one, so its answer has to arrive.
  const userId = signedInUserId()
  const isGone = () => signedInUserId() !== userId
  writing = writing.then(async () => {
    const scope = `${SCOPE_PREFIX}${record.entity}`
    try {
      if (isGone()) return
      const { payload } = await api.get<{ payload: Partial<RecentPayload> }>(`/me/preferences/${scope}`, undefined, OUTLIVES_SESSION)
      if (isGone()) return
      const items = [{ id: record.id, dealershipId, openedAt }, ...entriesOf(payload).filter(({ id }) => id !== record.id)]
      await api.put(`/me/preferences/${scope}`, { schemaVersion: 1, items: items.slice(0, RECENTS_CAP) } satisfies RecentPayload, undefined, OUTLIVES_SESSION)
    } catch (err) {
      console.error(`Failed to persist "${scope}" preferences:`, err instanceof ApiError ? err.message : err)
    }
  })
  return writing
}

/** Remembers the record whose detail screen the address names, once per arrival: its tabs and the screens
 * beneath it are the same record. */
export function useRememberOpened(pathname: string, dealershipId: string | undefined): void {
  const record = recordAt(pathname)
  const key = record && `${record.entity}/${record.id}`
  useEffect(() => {
    if (!key || !dealershipId) return
    const [entity, id] = key.split('/')
    void rememberOpened({ entity, id }, dealershipId)
  }, [key, dealershipId])
}

/** The newest records of every kind the session reads in this Betrieb, as the search shows them. */
export async function readRecents(session: RecentSession): Promise<GlobalSearchResultItem[]> {
  const { items: scopes } = await api.get<{ items: { scope: string; payload: Partial<RecentPayload> }[] }>('/me/preferences')
  const newest = KINDS.filter(({ screen }) => !screen || readsScreen(session.readableModules, screen))
    .flatMap((kind) => {
      const stored = scopes.find(({ scope }) => scope === `${SCOPE_PREFIX}${kind.entity}`)
      return entriesOf(stored?.payload ?? {}).map((entry) => ({ kind, entry }))
    })
    .filter(({ entry }) => entry.dealershipId === session.dealershipId)
    .sort((a, b) => b.entry.openedAt.localeCompare(a.entry.openedAt))
  const read = async ({ kind, entry }: (typeof newest)[number]): Promise<GlobalSearchResultItem | null> => {
    try {
      const row = await kind.read(entry.id, session)
      return row && { id: entry.id, href: `${kind.path}${entry.id}`, ...row }
    } catch {
      // Gone or closed since it was opened: no row.
      return null
    }
  }
  // A record without a row takes no place: the next older one is read for it (KAN-1695, every new offer
  // is noted as a draft first).
  const rows: GlobalSearchResultItem[] = []
  for (let next = 0; next < newest.length && rows.length < RECENTS_CAP; ) {
    const batch = newest.slice(next, next + RECENTS_CAP - rows.length)
    next += batch.length
    rows.push(...(await Promise.all(batch.map(read))).filter((row) => row !== null))
  }
  return rows
}
