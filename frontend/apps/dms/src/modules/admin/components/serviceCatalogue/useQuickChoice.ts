import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { QuickChoiceRead, QuickChoiceWrite, ServicePackageList } from '../../../../api/types'
import { isStaleVersion } from '../../../../shared/apiRefusal'
import { useRefusal, type Refusal } from '../plannerResources/refusal'

export interface QuickChoice {
  /** The packages in the list's order, as the user last set them. */
  packageIds: readonly string[]
  maximum: number
  /** Sets the whole list: on screen at once, saved at once. */
  change: (packageIds: readonly string[]) => void
  /** After a refusal, until the catalogue is read again: a change now would be built on the list before. */
  held: boolean
  refusal: Refusal | null
  clearRefusal: () => void
}

/**
 * The «Schnellwahl» of the Servicekatalog as its screen changes it (KAN-1667, criterion 5): every click is
 * a write of the whole list under the list's own version. The screen shows it at once; a click made while
 * the one before is being saved goes out right after it, under the version that one left, so nobody's own
 * next click comes back as somebody else's change. A refusal puts back what the server last answered,
 * drops what was built on it and reads the catalogue again; one changed by somebody else meanwhile says so.
 */
export function useQuickChoice(dealershipId: string, queryKey: readonly unknown[], list: ServicePackageList | undefined): QuickChoice {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { refusal, refuse, clear } = useRefusal('serviceCatalogue.quickChoice.saveError')
  const [changedMeanwhile, setChangedMeanwhile] = useState(false)
  // What the user set and the server has not answered yet.
  const [wanted, setWanted] = useState<readonly string[] | null>(null)
  const next = useRef<readonly string[] | null>(null)
  const sending = useRef(false)
  const answered = useRef<{ dealershipId: string; version: number } | null>(null)
  const [held, setHeld] = useState(false)

  const save = async (packageIds: readonly string[]) => {
    const read = queryClient.getQueryData<ServicePackageList>(queryKey)?.quickChoice
    // A reading that left before the last save landed may put an older version back.
    const last = answered.current?.dealershipId === dealershipId ? answered.current.version : 1
    const version = Math.max(read?.version ?? 1, last)
    const body: QuickChoiceWrite = { packageIds: [...packageIds] }
    const saved = await api.put<QuickChoiceRead>(`/dealerships/${dealershipId}/aftersales/service-packages/quick-choice`, body, {
      'If-Match': String(version),
    })
    answered.current = { dealershipId, version: saved.version }
    queryClient.setQueryData<ServicePackageList>(queryKey, (before) => before && { ...before, quickChoice: saved })
  }

  const change = async (packageIds: readonly string[]) => {
    clear()
    setChangedMeanwhile(false)
    setWanted(packageIds)
    next.current = packageIds
    if (sending.current) return
    sending.current = true
    try {
      while (next.current) {
        const ids: readonly string[] = next.current
        next.current = null
        await save(ids)
      }
      setWanted(null)
      sending.current = false
      // The workshop order's buttons are a read of their own.
      void queryClient.invalidateQueries({ queryKey: [...queryKey, 'active'] })
    } catch (err) {
      next.current = null
      answered.current = null
      setWanted(null)
      if (isStaleVersion(err)) setChangedMeanwhile(true)
      else refuse(err)
      setHeld(true)
      await queryClient.invalidateQueries({ queryKey })
      sending.current = false
      setHeld(false)
    }
  }

  return {
    packageIds: wanted ?? list?.quickChoice.packageIds ?? [],
    maximum: list?.quickChoice.maximum ?? 0,
    change: (packageIds) => void change(packageIds),
    held,
    refusal: changedMeanwhile ? { text: t('serviceCatalogue.quickChoice.changedMeanwhile'), stale: false } : refusal,
    clearRefusal: () => {
      clear()
      setChangedMeanwhile(false)
    },
  }
}
