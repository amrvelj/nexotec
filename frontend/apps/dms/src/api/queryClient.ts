import { QueryClient } from '@tanstack/react-query'
import { onApiWrite } from './client'

/**
 * KAN-993 (ADR in the Target Architecture): how long an answer counts as fresh.
 *
 * TanStack Query's own default is 0: every screen asked the server again each
 * time it mounted and each time the browser tab regained focus, so moving
 * between two screens and back repeated requests whose answers the browser
 * already held. Thirty seconds covers that back-and-forth while a change
 * another user makes underneath still reaches a screen within half a minute
 * of the next mount or focus. Four things keep the shorter window safe:
 *
 * - a mutation invalidates what it changes, and an invalidated query that is
 *   on screen refetches at once whatever its age (`invalidateQueries`);
 * - every write the server accepts marks the whole cache stale without
 *   refetching (`staleOnWrite`): a list a detail page's save never named is
 *   asked again on its next mount, as it was before — only navigation
 *   without a write is answered from the cache;
 * - every write of a versioned record carries `If-Match`, so an edit made on
 *   a 30-second-old copy is refused with 409 and the screen reloads it, as it
 *   always did;
 * - the screens that must follow other people's work as it happens opt out
 *   with `LIVE_QUERY` (`architecture/live-queries.test.ts` names them).
 *
 * Polling (`refetchInterval`) is untouched: an interval refetches whatever the
 * freshness says.
 */
export const DEFAULT_STALE_TIME_MS = 30_000

/** For a query that must show other people's changes the moment the screen
 * mounts or regains focus: the planner day, the notifications, the status
 * indicator, the support session, a car's publishing status and the
 * technician's day. Spread it into the query's options. */
export const LIVE_QUERY = { staleTime: 0 } as const

/** Marks every cached answer of `client` stale whenever the server accepts a
 * write (api/client.ts `onApiWrite`). Nothing refetches now — what is on
 * screen keeps its own invalidations — but the next mount or focus asks
 * again. Returns the unsubscribe. */
export function staleOnWrite(client: QueryClient): () => void {
  return onApiWrite(() => {
    void client.invalidateQueries({ refetchType: 'none' })
  })
}

/** The app's one QueryClient (main.tsx). It lives as long as the page, so its
 * write subscription is never ended. */
export function createQueryClient(): QueryClient {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: DEFAULT_STALE_TIME_MS } } })
  staleOnWrite(client)
  return client
}
