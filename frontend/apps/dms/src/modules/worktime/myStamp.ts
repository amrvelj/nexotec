import { useCallback, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { LIVE_QUERY } from '../../api/queryClient'
import type { WorktimeStamped, WorktimeStampState, WorktimeStampWrite } from '../../api/types'
import { isPlatformStaff } from '../../auth/administrationAccess'
import { useAuth } from '../../auth/AuthContext'
import { useCanWrite } from '../../auth/useCanWrite'
import { useCommissioning } from '../../shared/commissioning/useCommissioning'
import { BACKGROUND_REQUEST_HEADERS } from '../../shared/useNotifications'
import { isTouchDevice } from '../../shared/PhoneStart'
import { useRefusal } from '../../shared/useRefusal'
import { wallClock, zurichToday } from '../../shared/zurichTime'
import { worktimeKey, worktimePath } from './absenceQueries'

const MY_STAMP = 'my-stamp'
const myStampKey = (dealershipId: string) => [...worktimeKey(dealershipId), MY_STAMP]

export type StampOffer = { direction: 'come' } | { direction: 'go'; presenceId: string; since: string }

export type AfterStamp = Pick<WorktimeStampState, 'noticeDue' | 'missing'>

export const stampTime = (instant: string) => wallClock(instant).time

/** What there is to stamp now. An open presence of an earlier day is «Gehen fehlt», which no tap ends:
 * a tab left open overnight must not offer yesterday's «Gehen». */
export function offerOf(state: WorktimeStampState | undefined, now: Date): StampOffer | null {
  if (!state) return null
  if (state.open && wallClock(state.open.startedAt).date === zurichToday(now)) {
    return { direction: 'go', presenceId: state.open.id, since: stampTime(state.open.startedAt) }
  }
  return state.stamps ? { direction: 'come' } : null
}

export interface MyStamp {
  dealershipId: string
  userId: string
  offer: StampOffer | null
  state: WorktimeStampState | undefined
  refetch: () => void
}

/**
 * Whether the person signed in stamps, and which way (KAN-1876). Asked when a screen of the shell opens,
 * when the window is looked at again and after a stamp; no timer. As a background request: a button
 * nobody pressed must not keep an idle session alive. Not asked for who has nothing to stamp here: Nexotec's
 * staff, a role that writes no time of its own, a session that owes its second factor, a Betrieb being set up.
 */
export function useMyStamp(): MyStamp {
  const { user, activeDealership, mfaEnrolmentRequired } = useAuth()
  const writes = useCanWrite('own_time')
  const commissioning = useCommissioning().chosen !== null
  const dealershipId = activeDealership?.id ?? ''
  const { data, refetch } = useQuery({
    queryKey: myStampKey(dealershipId),
    queryFn: () => api.get<WorktimeStampState>(`${worktimePath(dealershipId)}/my-stamp`, BACKGROUND_REQUEST_HEADERS),
    enabled:
      !!user &&
      dealershipId !== '' &&
      activeDealership?.status !== 'pending_onboarding' &&
      writes &&
      !isPlatformStaff(user) &&
      !commissioning &&
      !mfaEnrolmentRequired,
    ...LIVE_QUERY,
  })
  return { dealershipId, userId: user?.id ?? '', offer: offerOf(data, new Date()), state: data, refetch: () => void refetch() }
}

/** Sends one stamp. The server's answer is the button's next state; a refusal, or no answer, reads it again. */
export function useStamping({ dealershipId, refetch }: MyStamp) {
  const queryClient = useQueryClient()
  const { refusal, refuse, clear } = useRefusal('shell.stamp.failed')
  const [sending, setSending] = useState(false)
  const [done, setDone] = useState<WorktimeStamped['presence'] | null>(null)
  // What a «Kommen» leaves to say and to ask, once it is written: the notice, and each «Gehen» that is missing.
  const [after, setAfter] = useState<AfterStamp | null>(null)

  const stamp = useCallback(
    async (offer: StampOffer) => {
      const key = myStampKey(dealershipId)
      setSending(true)
      clear()
      try {
        // No Idempotency-Key: a second «Kommen» finds the first, a «Gehen» names its presence, and a key
        // kept after a lost answer would play back a state that is hours old.
        const answer = await api.post<WorktimeStamped>(`${worktimePath(dealershipId)}/my-stamp`, {
          direction: offer.direction,
          // The device, not the screen: a phone may have the desktop's bar open, a PC the phone's page.
          source: isTouchDevice() ? 'phone' : 'desktop',
          presenceId: offer.direction === 'go' ? offer.presenceId : null,
        } satisfies WorktimeStampWrite)
        // A read that set out before the stamp must not write over its answer.
        await queryClient.cancelQueries({ queryKey: key })
        queryClient.setQueryData(key, answer.state)
        setDone(answer.presence)
        const { noticeDue, missing } = answer.state
        if (offer.direction === 'come' && (noticeDue || missing.length > 0)) setAfter({ noticeDue, missing })
        void queryClient.invalidateQueries({
          queryKey: worktimeKey(dealershipId),
          predicate: ({ queryKey }) => !queryKey.includes(MY_STAMP),
        })
      } catch (err) {
        refuse(err)
        refetch()
      } finally {
        setSending(false)
      }
    },
    [clear, dealershipId, queryClient, refetch, refuse],
  )
  return { stamp, sending, done, refusal, clear, after, setAfter }
}
