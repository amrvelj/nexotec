import type { TFunction } from 'i18next'
import { ApiError } from '../../../../api/client'
import { apiRefusalText, noAnswerText } from '../../../../shared/apiRefusal'

/** Thrown by a host's `onCommitted` when its own step after the save fails
 * (attaching to the offer, creating the pipeline item). The configuration
 * is saved; the overlay stays open and shows this message so the advisor
 * can retry without losing anything. */
export class HostCommitError extends Error {}

/** What the overlay says when its own save failed: a refusal with a reason in the user's language
 * (KAN-398; a stock car's emptied model, KAN-955), anything else that it could not be saved. */
export function saveRefusalText(t: TFunction, err: unknown): string {
  const hasReason = err instanceof ApiError && typeof err.details?.reason === 'string'
  return hasReason ? apiRefusalText(t, err, 'configurator.saveError') : (noAnswerText(t, err) ?? t('configurator.saveError'))
}
