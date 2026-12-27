import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { DealershipRead, EntitlementsRead } from '../../api/types'
import { isPlatformStaff } from '../../auth/administrationAccess'
import { useAuth } from '../../auth/AuthContext'
import { useHolderOfTheCache } from '../../auth/holderOfTheCache'
import { dealershipKey } from '../../components/business/queryKeys'
import { CommissioningContext, type ChosenBetrieb, type Commissioning } from './useCommissioning'

const STORAGE_KEY = 'nexotec.commissioning'
/** Nobody's Betrieb chosen: the answers loaded are the session's own. */
const OWN = 'own'

interface StoredChoice extends ChosenBetrieb {
  /** Who chose it: another user of this browser tab never inherits it. */
  userId: string
}

// A browser that refuses storage keeps the choice until the page is reloaded.
function readChoice(): StoredChoice | null {
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? 'null')
    if (typeof stored !== 'object' || stored === null) return null
    const { id, name, userId } = stored as Partial<StoredChoice>
    return typeof id === 'string' && typeof name === 'string' && typeof userId === 'string' ? { id, name, userId } : null
  } catch {
    return null
  }
}

function writeChoice(choice: StoredChoice | null) {
  try {
    if (choice) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(choice))
    else sessionStorage.removeItem(STORAGE_KEY)
  } catch {
    // Said above.
  }
}

/**
 * KAN-914 (D-A-47, D-A-52; ADR-NEW-914-d) — the Betrieb a Nexotec employee is setting up. It is the
 * screen's state and nothing more: no token is minted, the employee is not switched into the Betrieb and
 * no support session runs. Its Verwaltung is addressed by the Betrieb's id in the path, as the API already
 * lets staff do, and every write names the employee.
 *
 * `useAdministeredDealership` reads it; nothing else decides on it but the sidebar, the search and the
 * banner. It lasts for this browser tab and ends with «Beenden», the sign-out or another user.
 */
export function CommissioningProvider({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  const [choice, setChoice] = useState<StoredChoice | null>(readChoice)
  const holdCacheFor = useHolderOfTheCache(choice?.id ?? OWN)
  const userId = user?.id
  const mayChoose = isPlatformStaff(user)
  const held = choice !== null && mayChoose && choice.userId === userId ? choice : null

  const change = useCallback(
    (next: StoredChoice | null) => {
      // Before the next Betrieb is set: few query keys name theirs (`auth/holderOfTheCache.ts`).
      holdCacheFor(next?.id ?? OWN)
      writeChoice(next)
      setChoice(next)
    },
    [holdCacheFor],
  )
  // The session ended, or it is someone else's now.
  const stale = !loading && choice !== null && held === null
  useEffect(() => {
    if (stale) change(null)
  }, [stale, change])

  const id = held?.id ?? ''
  const record = useQuery({
    queryKey: dealershipKey(id),
    queryFn: () => api.get<DealershipRead>(`/dealerships/${id}`),
    enabled: id !== '',
  })
  const modules = useQuery({
    queryKey: ['dealership', id, 'entitlements'],
    queryFn: () => api.get<EntitlementsRead>(`/dealerships/${id}/entitlements`),
    enabled: id !== '',
  })

  const open = useCallback(
    (betrieb: ChosenBetrieb) => {
      if (mayChoose && userId) change({ id: betrieb.id, name: betrieb.name, userId })
    },
    [change, mayChoose, userId],
  )
  const end = useCallback(() => change(null), [change])
  const { refetch: readRecord } = record
  const { refetch: readModules } = modules
  const retry = useCallback(() => void Promise.all([readRecord(), readModules()]), [readRecord, readModules])

  const name = record.data ? record.data.tradeName || record.data.legalName : held?.name
  const value = useMemo<Commissioning>(
    () => ({
      chosen: id !== '' ? { id, name: name ?? '' } : null,
      entitlements: modules.data?.modules,
      status: record.data?.status,
      failed: record.isError || modules.isError,
      retry,
      open,
      end,
    }),
    [id, name, modules.data, modules.isError, record.data, record.isError, retry, open, end],
  )
  return <CommissioningContext.Provider value={value}>{children}</CommissioningContext.Provider>
}
