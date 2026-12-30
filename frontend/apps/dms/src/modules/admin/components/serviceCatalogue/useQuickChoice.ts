import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { QuickChoiceRead, QuickChoiceWrite, ServicePackageList } from '../../../../api/types'
import { isStaleVersion } from '../../../../shared/apiRefusal'
import { useRefusal, type Refusal } from '../../../../shared/useRefusal'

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

function newer(read: QuickChoiceRead | undefined, saved: QuickChoiceRead | null): QuickChoiceRead | undefined {
  return saved && (!read || saved.version > read.version) ? saved : read
}

/**
 * The «Schnellwahl» of the Servicekatalog as its screen changes it (KAN-1667, criterion 5): every click is
 * a write of the whole list under the list's own version. The screen shows it at once; a click made while
 * the one before is being saved goes out right after it, under the version that one left, so nobody's own
 * next click comes back as somebody else's change. A refusal puts back what the server last answered,
 * drops what was built on it and reads the catalogue again; one changed by somebody else meanwhile says so.
 *
 * The list on screen and the version sent always belong together. A reading of the catalogue that left
 * before a save and lands after it brings the list as it was: the newer of the two, by their versions, is
 * the list. One that brings somebody else's newer list while a save is on its way does not lend its version
 * to what was clicked before it: that save is refused, and the user sees the list as it is now.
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
  // What the last save answered: for the screen, and at once for a click before the screen is drawn again.
  const [answered, setAnswered] = useState<QuickChoiceRead | null>(null)
  const lastAnswer = useRef<QuickChoiceRead | null>(null)
  const [held, setHeld] = useState(false)

  const remember = (saved: QuickChoiceRead | null) => {
    lastAnswer.current = saved
    setAnswered(saved)
  }

  const save = async (packageIds: readonly string[], version: number) => {
    const body: QuickChoiceWrite = { packageIds: [...packageIds] }
    const saved = await api.put<QuickChoiceRead>(`/dealerships/${dealershipId}/aftersales/service-packages/quick-choice`, body, {
      'If-Match': String(version),
    })
    remember(saved)
    queryClient.setQueryData<ServicePackageList>(queryKey, (before) => before && { ...before, quickChoice: saved })
    return saved.version
  }

  const change = async (packageIds: readonly string[]) => {
    clear()
    setChangedMeanwhile(false)
    setWanted(packageIds)
    next.current = packageIds
    if (sending.current) return
    sending.current = true
    try {
      let version = newer(list?.quickChoice, lastAnswer.current)?.version ?? 1
      while (next.current) {
        const ids: readonly string[] = next.current
        next.current = null
        version = await save(ids, version)
      }
      setWanted(null)
      sending.current = false
      // The workshop order's buttons are a read of their own.
      void queryClient.invalidateQueries({ queryKey: [...queryKey, 'active'] })
    } catch (err) {
      next.current = null
      remember(null)
      setWanted(null)
      if (isStaleVersion(err)) setChangedMeanwhile(true)
      else refuse(err)
      setHeld(true)
      await queryClient.invalidateQueries({ queryKey })
      sending.current = false
      setHeld(false)
    }
  }

  const current = newer(list?.quickChoice, answered)
  return {
    packageIds: wanted ?? current?.packageIds ?? [],
    maximum: current?.maximum ?? 0,
    change: (packageIds) => void change(packageIds),
    held,
    refusal: changedMeanwhile ? { text: t('serviceCatalogue.quickChoice.changedMeanwhile'), stale: false } : refusal,
    clearRefusal: () => {
      clear()
      setChangedMeanwhile(false)
    },
  }
}
