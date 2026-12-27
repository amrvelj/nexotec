import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api, ApiError } from '../../../../api/client'
import type {
  SalesContractRegistrationPointRead,
  SalesContractRegistrationPointUpdate,
  SalesContractRegistrationRead,
  SalesContractRegistrationUpdate,
} from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'

type Code = SalesContractRegistrationPointRead['code']

/** Sends one change and puts the registration it answers with on the page. */
type Send = () => Promise<void>

/**
 * KAN-1378 (HO-04): a signed contract's registration («Einlösung») and its two writes, each under
 * the `If-Match` of what it changes: the registration's own version, or the one point's. Saves
 * leave one after the other, so an answer never puts back a point ticked meanwhile. Mounted per
 * contract (`key`): what is remembered here is this contract's.
 */
export function useContractRegistration(contractId: string) {
  const queryClient = useQueryClient()
  const queryKey = ['sales-contract-registration', contractId]
  const path = `/sales/contracts/${contractId}/registration`
  const query = useQuery({ queryKey, queryFn: () => api.get<SalesContractRegistrationRead>(path) })
  const last = useRef<Promise<unknown>>(Promise.resolve())
  // Which version our own save made of which, of the registration and of each point: a control pressed
  // while a save was on its way still names the one before it. Our own answers only, never the cache,
  // which a refusal refills: a save by somebody else is refused as ever.
  const savedAs = useRef(new Map<string, number>())

  const send = (request: () => Promise<SalesContractRegistrationRead>): Promise<void> => {
    const sent = last.current.then(request).then(
      (updated) => {
        queryClient.setQueryData(queryKey, updated)
      },
      (err: unknown) => {
        // Changed or moved off the list by somebody else: the page shows what stands now.
        if (err instanceof ApiError && err.status === 409) void queryClient.invalidateQueries({ queryKey })
        throw err
      },
    )
    last.current = sent.catch(() => undefined)
    return sent
  }

  const sendUnder = (
    what: 'registration' | Code,
    version: number,
    request: (ifMatch: Record<string, string>) => Promise<SalesContractRegistrationRead>,
    versionIn: (updated: SalesContractRegistrationRead) => number | undefined,
  ) =>
    send(async () => {
      let current = version
      while (savedAs.current.has(`${what} ${current}`)) current = savedAs.current.get(`${what} ${current}`)!
      const updated = await request({ 'If-Match': String(current) })
      const now = versionIn(updated) ?? 0
      if (now > current) savedAs.current.set(`${what} ${current}`, now)
      return updated
    })

  return {
    query,
    edit: (version: number, change: SalesContractRegistrationUpdate) =>
      sendUnder('registration', version, (ifMatch) => api.patch(path, change, ifMatch), (updated) => updated.version),
    savePoint: (code: Code, version: number, body: SalesContractRegistrationPointUpdate) =>
      sendUnder(
        code,
        version,
        (ifMatch) => api.put(`${path}/points/${code}`, body, ifMatch),
        (updated) => updated.points.find((point) => point.code === code)?.version,
      ),
  }
}

/**
 * One control's save: whether it is under way, and why it was refused. A tick and a choice are never
 * disabled for it: `chosen`, handed to `run`, is what they show until the save is answered, so a
 * second press is about what the seller sees and goes after the first. The last press decides.
 */
export function useRegistrationSave<Chosen = undefined>() {
  const { t } = useTranslation()
  const [underWay, setUnderWay] = useState<{ chosen?: Chosen } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const presses = useRef(0)
  const pressed = useRef<Element | null>(null)
  const saving = underWay !== null
  // A button at work is disabled, and the browser drops the focus to the page with it: it goes back
  // once the save is answered, unless the seller has gone on.
  useEffect(() => {
    if (saving) return
    if (document.activeElement === document.body && pressed.current instanceof HTMLElement) pressed.current.focus()
    pressed.current = null
  }, [saving])
  const run = async (send: Send, chosen?: Chosen): Promise<boolean> => {
    const press = ++presses.current
    pressed.current = document.activeElement
    setUnderWay({ chosen })
    setError(null)
    try {
      await send()
      return true
    } catch (err) {
      if (press === presses.current) setError(apiRefusalText(t, err, 'contractDetail.registration.saveFailed'))
      return false
    } finally {
      if (press === presses.current) setUnderWay(null)
    }
  }
  return { saving, chosen: underWay?.chosen, error, run, dismiss: () => setError(null) }
}
