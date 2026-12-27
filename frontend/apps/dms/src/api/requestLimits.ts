import type { paths } from './schema'

/**
 * KAN-1719 (ADR-NEW-1719) — how long the app waits for the server, the one place it is said.
 *
 * A limit is how long the server may stay silent: it runs from the request, starts again when the
 * answer begins, and in a download with every part that arrives. Past it the request ends as
 * `NoAnswerError` (`client.ts`).
 *
 * The ordinary one is the time a dialog holds while it sends (the kit's `NO_ANSWER_AFTER_MS`,
 * ADR-466): once a dialog can be given up, no answer to it is on its way any more.
 */
export const REQUEST_LIMIT_MS = 30_000

/**
 * The server itself waits for another server, or draws a PDF. Its own limits: ten seconds for each
 * wait at auto-i-dat, with one retry and a token before it; thirty for a mail, a message or Google;
 * sixty for an AI text; ten for each step of the platform's own mail.
 */
export const PROVIDER_LIMIT_MS = 120_000

/** Many such calls in a row, or a file on its way up: ten megabytes at half a megabit a second take
 * under three minutes. */
export const LONG_LIMIT_MS = 300_000

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
type Slow = readonly [method: Method, path: keyof paths, limitMs: number]

/**
 * Every route that needs more than the ordinary limit. An upload has `LONG_LIMIT_MS` whatever its
 * route (`client.ts`). `tests/architecture/test_slow_routes_have_a_request_limit.py` reads this list:
 * a route of the API that waits for somebody else's server and is missing here fails there.
 */
export const SLOW_ROUTES: readonly Slow[] = [
  // The vehicle data of auto-i-dat: the catalogue, a car identified, its details, a valuation.
  ['GET', '/v1/catalogue/brands', PROVIDER_LIMIT_MS],
  ['GET', '/v1/catalogue/model-groups', PROVIDER_LIMIT_MS],
  ['GET', '/v1/catalogue/variants', PROVIDER_LIMIT_MS],
  ['GET', '/v1/catalogue/facets', PROVIDER_LIMIT_MS],
  ['GET', '/v1/catalogue/variants/{model_variant_id}/specification', PROVIDER_LIMIT_MS],
  ['POST', '/v1/catalogue/variants/{model_variant_id}/details/reload', PROVIDER_LIMIT_MS],
  ['POST', '/v1/catalogue/variants/{model_variant_id}/details/energy-label/reload', PROVIDER_LIMIT_MS],
  ['GET', '/v1/vehicle-identification', PROVIDER_LIMIT_MS],
  ['GET', '/v1/vehicle-identification/best-match', PROVIDER_LIMIT_MS],
  ['GET', '/v1/vehicle-mdm/{vehicle_id}/catalogue-specification', PROVIDER_LIMIT_MS],
  ['POST', '/v1/valuations/provider-quotes', PROVIDER_LIMIT_MS],
  // An AI text.
  ['POST', '/v1/inventory/stock-items/{stock_item_id}/listing-text-suggestions', PROVIDER_LIMIT_MS],
  // A PDF drawn while the browser waits; the send draws it and hands it to the mail or message provider.
  ['GET', '/v1/sales/documents/{document_id}/pdf', PROVIDER_LIMIT_MS],
  ['POST', '/v1/sales/documents/{document_id}/send', PROVIDER_LIMIT_MS],
  ['GET', '/v1/document-links/current', PROVIDER_LIMIT_MS],
  ['GET', '/v1/dealerships/{dealership_id}/branding/preview', PROVIDER_LIMIT_MS],
  ['GET', '/v1/dealerships/{dealership_id}/document-template/preview', PROVIDER_LIMIT_MS],
  // The platform's own mail (an invitation, a new password, an account restored).
  ['POST', '/v1/auth/password-reset/request', PROVIDER_LIMIT_MS],
  ['POST', '/v1/dealerships/{dealership_id}/users', PROVIDER_LIMIT_MS],
  ['PATCH', '/v1/dealerships/{dealership_id}/users/{user_id}', PROVIDER_LIMIT_MS],
  ['POST', '/v1/dealerships/{dealership_id}/users/{user_id}/invitations', PROVIDER_LIMIT_MS],
  ['POST', '/v1/platform/onboarding', PROVIDER_LIMIT_MS],
  ['POST', '/v1/platform/staff', PROVIDER_LIMIT_MS],
  ['POST', '/v1/platform/users/{user_id}/recovery/change-email', PROVIDER_LIMIT_MS],
  ['POST', '/v1/platform/users/{user_id}/recovery/{action}', PROVIDER_LIMIT_MS],
  // Microsoft's and Google's sign-in, Google's locations.
  ['POST', '/v1/integrations/mail/link-callback', PROVIDER_LIMIT_MS],
  ['POST', '/v1/integrations/business-profile/link-callback', PROVIDER_LIMIT_MS],
  ['POST', '/v1/integrations/business-profile/client-status/check', PROVIDER_LIMIT_MS],
  ['GET', '/v1/dealerships/{dealership_id}/business-profile/bindings/{binding_id}/google-locations', PROVIDER_LIMIT_MS],
  ['PUT', '/v1/dealerships/{dealership_id}/business-profile/bindings/{binding_id}/google-location', PROVIDER_LIMIT_MS],
  // The secrets manager, whose own client tries four times.
  ['DELETE', '/v1/dealerships/{dealership_id}/business-profile/bindings/{binding_id}', PROVIDER_LIMIT_MS],
  ['DELETE', '/v1/integrations/connections/{connection_id}', PROVIDER_LIMIT_MS],
  ['PUT', '/v1/integrations/connections/{connection_id}/secrets/{slot}', PROVIDER_LIMIT_MS],
  ['DELETE', '/v1/integrations/connections/{connection_id}/secrets/{slot}', PROVIDER_LIMIT_MS],
  // Many calls in a row: the sign-in, the captions in four languages and every licence option; the
  // captions alone; every event that waits (staging, which runs no worker).
  ['POST', '/v1/integrations/connections/{connection_id}/test', LONG_LIMIT_MS],
  ['POST', '/v1/integrations/captions/refresh', LONG_LIMIT_MS],
  ['POST', '/v1/platform/outbox/drain', LONG_LIMIT_MS],
]

const asPattern = (path: string) =>
  new RegExp(`^${path.replace(/^\/v1/, '').replace(/\{\w+\}/g, '[^/]+')}$`)

const SLOW = SLOW_ROUTES.map(([method, path, limitMs]) => ({ method, limitMs, pattern: asPattern(path) }))

/** The limit of a request, by its method and its path under `/v1` (a query string is not looked at). */
export function limitOf(method: string, path: string): number {
  const route = path.split('?')[0]
  return SLOW.find((slow) => slow.method === method && slow.pattern.test(route))?.limitMs ?? REQUEST_LIMIT_MS
}
