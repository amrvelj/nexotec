import i18n from '../i18n'
import { limitOf, LONG_LIMIT_MS } from './requestLimits'
import type { ApiErrorBody } from './types'

// Session auth is an httpOnly cookie (issue #8) — this app never reads or
// stores the JWT itself, so there's nothing here but `credentials: 'include'`
// on every request. The login itself is an ordinary POST through this client
// (KAN-196, `/auth/login`): the cookie comes back on the response.
export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000/v1'

export class ApiError extends Error {
  code: string
  status: number
  details: Record<string, unknown> | null

  constructor(status: number, code: string, message: string, details: Record<string, unknown> | null) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

/**
 * KAN-1719 (ADR-499) — nobody knows what became of the request: the server stayed silent past the
 * request's limit (`requestLimits.ts`), or the connection broke after a change was sent.
 *
 * A change may have been written (`mayHaveWritten`), so it is never said to have failed. The caller
 * keeps its Idempotency-Key (`useIdempotencyKey` renews it only after a success): sent again under it,
 * the server answers what it did the first time. An `ApiError` with status 0, so that every screen that
 * says a refusal says this too (`apiRefusalText`).
 */
export class NoAnswerError extends ApiError {
  readonly mayHaveWritten: boolean

  constructor(mayHaveWritten: boolean) {
    // For the log, as every `ApiError`'s message: a screen says it through `apiRefusalText`.
    super(0, 'no_answer', mayHaveWritten ? 'No answer; the change may have been written' : 'No answer', null)
    this.mayHaveWritten = mayHaveWritten
  }
}

// KAN-271: a response without the API's error body (a gateway's HTML 502/
// 503/504, an empty or non-JSON body) still reaches the screen as an
// `ApiError`, and most screens show `err.message` as it is — so the fallback
// is a translated message in the active UI language, never a literal.
function toApiError(status: number, errorBody: ApiErrorBody | null): ApiError {
  return new ApiError(
    status,
    errorBody?.error?.code ?? 'unknown_error',
    errorBody?.error?.message ?? i18n.t('common.requestFailed'),
    errorBody?.error?.details ?? null,
  )
}

// KAN-237 — a 401 from any call means the server no longer accepts this
// browser's session (cookie expired, user deactivated, …). The client
// session ends with it: AuthProvider subscribes here and clears its user,
// and ProtectedRoute then routes to the login screen. Clearing a session
// that is already gone changes nothing, so the 401 that `/auth/me` answers
// a signed-out visitor (on /login or a reset/invitation screen) routes nowhere and
// cannot loop; once they have signed in, an answer that late is not heard
// (KAN-1844, `endTheSessionOfRequests`). There is no token-refresh call to exempt: the session is one
// httpOnly cookie, renewed only by signing in again.
type UnauthorizedListener = () => void
const unauthorizedListeners = new Set<UnauthorizedListener>()

/** Subscribes to "the server answered 401"; returns the unsubscribe. */
export function onUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener)
  return () => {
    unauthorizedListeners.delete(listener)
  }
}

function reportUnauthorized(status: number) {
  if (status !== 401) return
  for (const listener of [...unauthorizedListeners]) listener()
}

// KAN-993: "the server accepted a write". The app's QueryClient marks every
// cached answer stale on it (api/queryClient.ts), so a list another screen
// shows is asked again on its next mount — an edit made on a detail page is
// never answered from a cache that predates it, whichever keys the save
// itself invalidated. KAN-1719: so does a write nobody answered, which the
// server may have accepted.
type WriteListener = () => void
const writeListeners = new Set<WriteListener>()

/** Subscribes to "a write (any method but GET) succeeded, or may have"; returns the unsubscribe. */
export function onApiWrite(listener: WriteListener): () => void {
  writeListeners.add(listener)
  return () => {
    writeListeners.delete(listener)
  }
}

function reportWrite(method: string | undefined) {
  if (!method || method.toUpperCase() === 'GET') return
  for (const listener of [...writeListeners]) {
    // The server has committed the write: a listener's own failure must not
    // turn it into an error for the caller, nor keep the others from running.
    try {
      listener()
    } catch (err) {
      console.error(err)
    }
  }
}

// KAN-1645: an answer belongs to the session that asked for it. What a page does with one — a save
// writing the cache, a refused one putting back what was there, a second request with the first one's
// result — it does in whatever session is on when the answer arrives. So the answer to a request of a
// session that has ended reaches nobody: its promise stays open for good, neither kept nor refused, and
// is forgotten with the page that waited for it (which the shell takes down, `PerSession`; opening or
// ending a customer's Betrieb leaves the page). Nor does its 401 end the next session. The request itself is not taken back: what the server saved is saved.
let session = 0
const nobody = () => new Promise<never>(() => undefined)

/** Said by `auth/holderOfTheCache.ts` alone: the user or the Betrieb changes now, or somebody signs in. */
export function endTheSessionOfRequests(): void {
  session += 1
}

// KAN-1037: a few endpoints are reads the API takes as a POST because the
// question is a body (the standard-text preview). Such a call passes
// `{ readOnly: true }`: it is not announced as a write, so asking it does not
// mark the whole cache stale. Only for an endpoint whose server side writes
// nothing at all — a POST that stores a row, a call log line or a status is
// a write and keeps its announcement.
//
// KAN-1719: `{ mayRepeat: true }` — a request that saves nothing the user
// entered (a sign-in, a suggested text). Without an answer it is said to be
// tried again, not to be looked up first.
type RequestOptions = {
  readOnly?: boolean
  mayRepeat?: boolean
  /** KAN-1645: the caller has to hear the answer even when the session has changed meanwhile — the change of
   * session itself, or something kept for this browser or for all Betriebe. It writes nothing of a session. */
  outlivesSession?: boolean
}

/**
 * Every request of the app goes through here: it ends when `read` has its answer, or as a
 * `NoAnswerError` once the server has been silent for the request's limit. `heard` starts the limit
 * again. The request is given up then, so that a late answer changes nothing any more; the server
 * finishes what it began either way.
 */
async function exchange<T>(
  path: string,
  init: RequestInit,
  read: (response: Response, heard: () => void) => Promise<T>,
  { readOnly = false, mayRepeat = false, outlivesSession = false }: RequestOptions = {},
  limitMs?: number,
): Promise<T> {
  const method = (init.method ?? 'GET').toUpperCase()
  const limit = limitMs ?? limitOf(method, path)
  // KAN-1645: what goes without the cookie (a secure document link) is of no session.
  const ofASession = init.credentials !== 'omit'
  const asked = session
  const hasEnded = () => ofASession && asked !== session
  const mayHaveWritten = method !== 'GET' && !readOnly && !mayRepeat
  // Without a connection (the device says so) nothing leaves it; a keepalive body the browser finds
  // too large never does either (`put` below).
  const leaves = navigator.onLine !== false && !init.keepalive
  const request = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined
  let heard = () => {}
  const silence = new Promise<never>((_resolve, reject) => {
    heard = () => {
      clearTimeout(timer)
      if (request.signal.aborted) return
      timer = setTimeout(() => {
        reject(new NoAnswerError(mayHaveWritten))
        request.abort()
      }, limit)
    }
  })
  const answer = async () => {
    try {
      const response = await fetch(`${API_BASE_URL}${path}`, { ...init, signal: request.signal })
      heard()
      return await read(response, heard)
    } catch (cause) {
      // Not the API's refusal: the connection broke, before or after the change arrived.
      if (mayHaveWritten && leaves && !(cause instanceof ApiError)) throw new NoAnswerError(true)
      throw cause
    }
  }
  heard()
  try {
    const answered = await Promise.race([answer(), silence])
    if (!readOnly) reportWrite(method)
    return hasEnded() && !outlivesSession ? nobody() : answered
  } catch (cause) {
    if (cause instanceof NoAnswerError && !readOnly) reportWrite(method)
    if (hasEnded() && !outlivesSession) return nobody()
    if (ofASession && !hasEnded() && cause instanceof ApiError) reportUnauthorized(cause.status)
    throw cause
  } finally {
    clearTimeout(timer)
  }
}

/** The answer's JSON, or null where the body is none (an empty one, a gateway's HTML). A connection
 * that broke in the middle of it is no answer. */
async function jsonOf(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch (cause) {
    if (cause instanceof SyntaxError) return null
    throw cause
  }
}

/** The refusal of `response`, thrown; `exchange` says whether its 401 ends the session. */
async function refuse(response: Response): Promise<never> {
  throw toApiError(response.status, (await response.json().catch(() => null)) as ApiErrorBody | null)
}

async function request<T>(path: string, init: RequestInit = {}, options: RequestOptions = {}): Promise<T> {
  return exchange(
    path,
    {
      ...init,
      credentials: 'include',
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...init.headers,
      },
    },
    async (response) => {
      if (response.status === 204) return undefined as T
      if (!response.ok) return refuse(response)
      return (await jsonOf(response)) as T
    },
    options,
  )
}

/** A file as a `blob:` URL. Every part that arrives starts the limit again: a large archive on a slow
 * line takes as long as it takes, a line gone silent ends. */
async function blobUrl(response: Response, heard: () => void): Promise<string> {
  const arriving = response.body?.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(part, controller) {
        heard()
        controller.enqueue(part)
      },
    }),
  )
  const blob = await (arriving ? new Response(arriving, { headers: response.headers }) : response).blob()
  return URL.createObjectURL(blob)
}

/** WP-8 PR-7 — the one endpoint that answers with `application/pdf`
 * rather than JSON (`GET /sales/documents/{id}/pdf`); `request()` above
 * always calls `.json()`, so this is a small, separate path rather than a
 * branch inside it. Returns a `blob:` URL the caller must revoke with
 * `URL.revokeObjectURL` once done (`DocumentPreview`'s own `src` prop).
 */
async function getBlobUrl(path: string): Promise<string> {
  return exchange(path, { credentials: 'include' }, async (response, heard) => {
    if (!response.ok) return refuse(response)
    return blobUrl(response, heard)
  })
}

/** KAN-217 PR-4 (ADR-193) — a contact's secure document link. No session:
 * the token is the whole authority and travels in a header, never in a URL a
 * proxy or an access log keeps; no cookie is sent. Returns a `blob:` URL the
 * caller revokes, and the file name the server gave it; any refusal is the
 * server's uniform 404 as an `ApiError`. */
async function getDocumentLink(token: string): Promise<{ url: string; filename: string | null }> {
  return exchange('/document-links/current', asLinkHolder(token), async (response, heard) => {
    if (!response.ok) return refuse(response)
    const disposition = response.headers.get('content-disposition') ?? ''
    const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? null
    return { url: await blobUrl(response, heard), filename }
  })
}

const asLinkHolder = (token: string): RequestInit => ({ credentials: 'omit', headers: { 'X-Document-Link': token } })

/** KAN-217 PR-7 (ADR-208): the Betrieb that sent a secure link — read by
 * the link's token, in the same header, never in the URL. */
async function getDocumentLinkSender(token: string): Promise<{ name: string; hasLogo: boolean }> {
  return exchange('/document-links/current/sender', asLinkHolder(token), async (response) => {
    if (!response.ok) return refuse(response)
    return (await response.json()) as { name: string; hasLogo: boolean }
  })
}

/** KAN-217 PR-7: the sender's logo as an object URL; the caller revokes it. */
async function getDocumentLinkLogo(token: string): Promise<string> {
  return exchange('/document-links/current/logo', asLinkHolder(token), async (response, heard) => {
    if (!response.ok) return refuse(response)
    return blobUrl(response, heard)
  })
}

/** KAN-200 — the one upload today (a user's signature image): the body is
 * the file itself with its own Content-Type, never JSON, never base64. */
async function putBinary<T>(path: string, body: Blob, contentType: string, extraHeaders?: HeadersInit): Promise<T> {
  return sendBinary<T>('PUT', path, body, contentType, extraHeaders)
}

/** KAN-225 — the same, for an upload that adds a file to a list (a
 * publishing photo): POST, the file itself as the body. */
async function postBinary<T>(path: string, body: Blob, contentType: string, extraHeaders?: HeadersInit): Promise<T> {
  return sendBinary<T>('POST', path, body, contentType, extraHeaders)
}

async function sendBinary<T>(
  method: 'PUT' | 'POST',
  path: string,
  body: Blob,
  contentType: string,
  extraHeaders?: HeadersInit,
): Promise<T> {
  return exchange(
    path,
    { method, body, credentials: 'include', headers: { 'Content-Type': contentType, ...extraHeaders } },
    async (response) => {
      if (!response.ok) return refuse(response)
      return (await jsonOf(response)) as T
    },
    undefined,
    LONG_LIMIT_MS,
  )
}

export const api = {
  get: <T>(path: string, extraHeaders?: HeadersInit, options?: RequestOptions) =>
    request<T>(path, extraHeaders ? { headers: extraHeaders } : {}, options),
  getBlobUrl,
  getDocumentLink,
  getDocumentLinkSender,
  getDocumentLinkLogo,
  putBinary,
  postBinary,
  post: <T>(path: string, body?: unknown, extraHeaders?: HeadersInit, options?: RequestOptions) =>
    request<T>(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined, headers: extraHeaders }, options),
  patch: <T>(path: string, body: unknown, extraHeaders?: HeadersInit) =>
    request<T>(path, { method: 'PATCH', body: JSON.stringify(body), headers: extraHeaders }),
  put: <T>(path: string, body: unknown, extraHeaders?: HeadersInit, options?: RequestOptions & { keepalive?: boolean }) =>
    request<T>(path, {
      method: 'PUT',
      body: JSON.stringify(body),
      headers: extraHeaders,
      // KAN-532 — a write sent as the page is hidden asks the browser to let
      // it outlive the page (fetch's `keepalive`). The browser refuses a
      // keepalive body once its in-flight keepalive bytes would pass 64 KiB;
      // the caller decides what to do then (usePersistedPreference retries
      // without it).
      ...(options?.keepalive ? { keepalive: true } : {}),
    }, options),
  // KAN-603 — a DELETE may carry a body: the connection delete's `{ confirm: true }`.
  delete: <T>(path: string, extraHeaders?: HeadersInit, body?: unknown, options?: RequestOptions) =>
    request<T>(path, { method: 'DELETE', headers: extraHeaders, body: body ? JSON.stringify(body) : undefined }, options),
}
