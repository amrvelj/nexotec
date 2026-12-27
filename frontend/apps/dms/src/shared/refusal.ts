import { ApiError, NoAnswerError } from '../api/client'
import { TooManyPagesError } from '../api/fetchEveryPage'

/**
 * KAN-1084 (ADR-334): one rule for «a refusal is final», where three modules kept their own copy
 * (contact detail, stock detail, the Parts lists; KAN-1078).
 *
 * A read refused by the rights (403) is said as the app's refusal (`apiRefusalText`), never as a
 * failed load, and it is not tried again: the same request is refused the same way.
 */
export const isRefused = (error: unknown): boolean => error instanceof ApiError && error.status === 403

/**
 * A query's `retry`, and the app QueryClient's default for every query (api/queryClient.ts): a
 * refusal is final, and so is a list past `fetchEveryPage`'s page limit (KAN-953), so each is said
 * at once instead of after three tries with back-off (about seven seconds of loading rows). A read
 * nobody answered has waited its whole limit already, so it is asked once more, not three times
 * (KAN-1719); anything else is tried three times, as TanStack Query's own default does.
 */
export const retryUnlessRefused = (failureCount: number, error: unknown): boolean =>
  !isRefused(error) && !(error instanceof TooManyPagesError) && failureCount < (error instanceof NoAnswerError ? 1 : 3)
