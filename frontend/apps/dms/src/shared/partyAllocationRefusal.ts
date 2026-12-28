import type { TFunction } from 'i18next'
import { ApiError } from '../api/client'
import { apiRefusalText, noAnswerText } from './apiRefusal'

/**
 * KAN-369, KAN-389 — a refused vehicle-party allocation, said in the user's
 * language. The contact's Link vehicle dialog and the vehicle's Identity tab
 * send the same allocation and get the same refusals, so both map them here:
 * by the 409's `details.reason`, or by the status where the API gives none.
 * The API's English message is never shown; anything unknown is the
 * surface's own translated `fallbackKey`.
 */
export function vehiclePartyRefusalMessage(t: TFunction, err: unknown, fallbackKey: string): string {
  const noAnswer = noAnswerText(t, err)
  if (noAnswer) return noAnswer
  if (!(err instanceof ApiError)) return t(fallbackKey)
  if (err.code === 'unknown_error') return t('common.requestFailed')
  if (err.status === 404) return t('contactDetail.linkVehicleRefused.notFound')
  switch (err.details?.reason) {
    case 'contact_merged':
      return t('apiRefusal.reasons.contact_merged')
    case 'vehicle_party_exists':
      return t('apiRefusal.reasons.vehicle_party_exists')
    case 'vehicle_party_future_holder':
      // KAN-583: names the future holder and its start (apiRefusal's params).
      return apiRefusalText(t, err, fallbackKey)
    case 'vehicle_merge_in_progress':
      // KAN-673: the car is being merged right now; the same request works a moment later.
      return apiRefusalText(t, err, fallbackKey)
    default:
      return t(fallbackKey)
  }
}
