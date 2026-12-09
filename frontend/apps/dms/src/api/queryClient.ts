import { QueryClient, type Query } from '@tanstack/react-query'
import { onApiWrite } from './client'
import { retryUnlessRefused } from '../shared/refusal'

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
 * - every write the server accepts marks every answer on the default
 *   freshness stale without refetching (`staleOnWrite`): a list a detail
 *   page's save never named is asked again on its next mount, as it was
 *   before — only navigation without a write is answered from the cache. A
 *   query that chose a longer freshness keeps it;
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

/** Whether a query runs on the default freshness (or a shorter one) — the
 * ones a write marks stale. A query that chose a longer one (reference data,
 * a grid schema, an image fetched once as a `blob:` URL: 60 s, 5 min,
 * `Infinity`) chose it knowing what it reads, and is left alone: invalidating
 * it would refetch it on the next focus, which main never did. */
export function followsTheDefaultFreshness(query: Query): boolean {
  // The observer's options (staleTime included) are set on the query when it
  // fetches; QueryOptions' type does not name the field.
  const staleTime = (query.options as { staleTime?: unknown }).staleTime
  if (staleTime === undefined || typeof staleTime === 'function') return true
  return typeof staleTime === 'number' && staleTime <= DEFAULT_STALE_TIME_MS
}

/** Marks the cached answers of `client` that follow the default freshness
 * stale whenever the server accepts a write (api/client.ts `onApiWrite`).
 * Nothing refetches now — what is on screen keeps its own invalidations — but
 * the next mount or focus asks again, as it did before KAN-993. Returns the
 * unsubscribe. */
export function staleOnWrite(client: QueryClient): () => void {
  return onApiWrite(() => {
    void client.invalidateQueries({ refetchType: 'none', predicate: followsTheDefaultFreshness })
  })
}

/** The app's one QueryClient (main.tsx). It lives as long as the page, so its
 * write subscription is never ended.
 *
 * KAN-1084 (ADR-334): no query retries a refusal (403) or a list past
 * `fetchEveryPage`'s page limit — each is final and said at once; anything
 * else is tried three times, as TanStack Query's own default. A query that
 * names its own `retry` (a 404 that means «none», a plate-read limit) keeps it. */
export function createQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: DEFAULT_STALE_TIME_MS, retry: retryUnlessRefused } },
  })
  staleOnWrite(client)
  return client
}
