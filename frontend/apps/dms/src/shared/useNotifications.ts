import { useQuery } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { api } from '../api/client'
import type { NotificationRead, UnreadCountRead } from '../api/types'
import i18n from '../i18n'
import { checklistItemTitle } from './checklistItem'
import { LIVE_QUERY } from '../api/queryClient'

/** Staff notifications (KAN-216; D-A-40, FR-A-47…50): query keys and the
 * one way an inbox entry becomes text in the UI language. */
export const NOTIFICATIONS_KEY = ['me', 'notifications'] as const
export const UNREAD_COUNT_KEY = ['me', 'notifications', 'unread-count'] as const
export const NOTIFICATION_PREFERENCES_KEY = ['me', 'notification-preferences'] as const
export const PUSH_CONFIG_KEY = ['me', 'push', 'config'] as const

/** The inbox is the record; the bell asks for its count once a minute. */
const UNREAD_POLL_MS = 60_000

/** A request the app makes on its own, not because the user did something:
 * the session guard checks it but does not count it as activity, so an
 * unattended tab still reaches its idle end (FR-AU-19; `session_guard.py`). */
export const BACKGROUND_REQUEST_HEADERS = { 'X-DMS-Background': 'poll' } as const

export function useUnreadNotificationCount(enabled: boolean) {
  return useQuery({
    queryKey: UNREAD_COUNT_KEY,
    queryFn: () => api.get<UnreadCountRead>('/me/notifications/unread-count', BACKGROUND_REQUEST_HEADERS),
    enabled,
    refetchInterval: enabled ? UNREAD_POLL_MS : false,
    ...LIVE_QUERY,
  })
}

/** The parameters a body interpolates are closed codes or numbers; a
 * recovery action is a code the bundle names (notifications.recoveryActions). */
function interpolation(t: TFunction, notification: NotificationRead): Record<string, string | number | boolean> {
  const params: Record<string, string | number | boolean> = { ...notification.params }
  if (typeof params.action === 'string') params.action = t(`notifications.recoveryActions.${params.action}`)
  // KAN-214: a regressed checklist item names the item by its checklist title.
  if (typeof params.item === 'string') params.item = checklistItemTitle(t, params.item)
  // KAN-805: a checklist item blocking an action says so (`body_blocked`);
  // one blocking nothing only tells (Anto, 2026-11-24). KAN-830: the body
  // names the action blocked (`blockedSentence.<code>`); a code this bundle
  // does not know yet says it in general words.
  if (typeof params.blocks === 'string') {
    params.context = 'blocked'
    const sentence = `notifications.events.checklistItemRegressed.blockedSentence.${params.blocks}`
    params.blocked = t(i18n.exists(sentence) ? sentence : 'notifications.events.checklistItemRegressed.blockedSentence.other')
  }
  // KAN-1121 (ADR-345): an addition job is named «Ergänzung n: <name>» in the reader's language, as on
  // the phone and the planner — from a key of the notifications' own, as this hook is start-up code,
  // which reads core texts only (KAN-992). A notification without the number (any other job, or one
  // stored before the key) names the plain job, as before.
  if (typeof params.jobName === 'string' && typeof params.jobAdditionNumber === 'number') {
    params.jobName = t('notifications.additionJob', { number: params.jobAdditionNumber, name: params.jobName })
  }
  // KAN-866: released planner bookings are worded per cause (`body_job_declined`, …) — this event only.
  if (notification.eventCode === 'assignment.workshop_bookings_released' && typeof params.cause === 'string') {
    params.context = params.cause
  }
  // KAN-1873: an absence is worded per occasion (`body_change_requested`, …), its days in the reader's
  // language. The parameters never name its category.
  if (notification.eventCode.startsWith('assignment.absence_')) {
    params.context = params.occasion
    const days = params.weekly ? 'weekly' : params.firstDay === params.lastDay ? 'day' : 'range'
    params.period = t(`notifications.absencePeriod.${days}`, { firstDay: params.firstDay, lastDay: params.lastDay })
  }
  // KAN-1876: working time somebody else added is worded apart (`body_added`), and so is a break
  // somebody else marked (`body_break`, KAN-1878); any other kind is a correction.
  if (notification.eventCode === 'assignment.worktime_corrected') params.context = params.kind
  return params
}

export function notificationTitle(t: TFunction, notification: NotificationRead): string {
  return t(notification.titleKey, interpolation(t, notification))
}

export function notificationBody(t: TFunction, notification: NotificationRead): string {
  return t(notification.bodyKey, interpolation(t, notification))
}
