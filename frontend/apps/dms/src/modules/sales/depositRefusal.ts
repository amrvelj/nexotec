import type { TFunction } from 'i18next'
import { ApiError } from '../../api/client'
import { apiRefusalText } from '../../shared/apiRefusal'

/** KAN-1376: the agreed deposit limits every edit of a pending contract — a lower price, a dearer
 * trade-in or another car is refused over it (422 `deposit_*`), and so is the confirmation. Such a
 * refusal names the deposit; null for any other failure, which keeps the caller's own sentence. */
export function depositRefusalText(t: TFunction, err: unknown): string | null {
  const reason = err instanceof ApiError ? err.details?.reason : null
  return typeof reason === 'string' && reason.startsWith('deposit_')
    ? apiRefusalText(t, err, 'contractDetail.errors.editRefused.generic')
    : null
}

/** Whether a due day was refused only because no amount is saved yet: it waits for one. */
export function isDayWithoutAmount(err: unknown): boolean {
  return err instanceof ApiError && err.details?.reason === 'deposit_due_date_without_amount'
}

/** Whether a deposit is refused over its amount; any other `deposit_*` reason is over its due day. */
export function isOverDepositAmount(err: unknown): boolean {
  return err instanceof ApiError && err.details?.reason === 'deposit_above_payable'
}
