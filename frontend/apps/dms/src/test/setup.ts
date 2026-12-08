// Shared vitest setup, loaded for EVERY test file (see vite.config.ts
// `setupFiles`). The default environment is `node`, so this file must stay
// harmless there: registering jest-dom's matchers is environment-free, and
// the RTL cleanup + DOM shims are only wired when a DOM actually exists (a
// render test that declared `// @vitest-environment jsdom`).
import { createRequire } from 'node:module'
import { afterEach, beforeEach, vi } from 'vitest'
import { configure } from '@testing-library/dom'
import '@testing-library/jest-dom/vitest'

// KAN-325 — `findBy*` and `waitFor` give up after 1 s by default. Under load
// a whole-page mount alone takes longer than that (the shell's first
// `findByRole` failed at 1 s with a load average of 11), and a debounced
// save is 1 s by design. A wait only lasts as long as the condition takes;
// this is the ceiling, well inside the project's test timeout.
configure({ asyncUtilTimeout: 10_000 })

if (typeof window !== 'undefined') {
  // Node 26 exposes its own `--localstorage-file`-gated `localStorage`
  // global, which shadows jsdom's `window.localStorage` and throws on use.
  // The app's `persistedPreferenceStorage` is written to survive that, but
  // the render tests assert on the mirror, so give them a working
  // in-memory Storage. Behaviour under test is unaffected either way.
  // The same for `sessionStorage` (KAN-217: the secure-link page keeps its
  // token for the tab there).
  for (const name of ['localStorage', 'sessionStorage'] as const) {
    const storageWorks = (() => {
      try {
        window[name].setItem('__probe__', '1')
        window[name].removeItem('__probe__')
        return true
      } catch {
        return false
      }
    })()
    if (!storageWorks) {
      const mem = new Map<string, string>()
      const storage: Storage = {
        get length() {
          return mem.size
        },
        clear: () => mem.clear(),
        getItem: (key) => (mem.has(key) ? mem.get(key)! : null),
        key: (index) => Array.from(mem.keys())[index] ?? null,
        removeItem: (key) => void mem.delete(key),
        setItem: (key, value) => void mem.set(String(key), String(value)),
      }
      Object.defineProperty(window, name, { value: storage, configurable: true })
      Object.defineProperty(globalThis, name, { value: storage, configurable: true })
    }
  }

  // jsdom ships neither of these, and Mantine's Popover/Select/ScrollArea
  // and TanStack Virtual reach for them on mount. No behaviour under test
  // depends on their real semantics — a windowed grid still renders its
  // header, a Select still opens — so inert stand-ins are enough.
  // KAN-526: the one query answered `true` is reduced motion, so Mantine runs
  // no transition timers in a render test (renderWithProviders respects it).
  if (!window.matchMedia) {
    window.matchMedia = (query: string) =>
      ({
        matches: query === '(prefers-reduced-motion: reduce)',
        media: query,
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      }) as MediaQueryList
  }
  if (!window.ResizeObserver) {
    window.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  }
  if (!Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => {}
  }

  // KAN-325 — jsdom resolves a `<label for>` by walking the whole tree from
  // the root for every label, although the document keeps an id index. Every
  // `*ByRole({ name })` and `*ByLabelText` query reads `input.labels`, which
  // jsdom recomputes after any DOM change by asking every label for its
  // control: on a form the size of the configurator (55 inputs, 45 labels)
  // that is ~0.5–0.7 s per query. Same answer (the first element with that
  // id in tree order, as the spec says), through the index. Only a label
  // in a detached subtree (no `getElementById` on its root) keeps the walk.
  // jsdom's own `labels`/`control` callers reach the impl class, so the
  // patch goes there, never on the window-facing prototype alone.
  try {
    const require = createRequire(import.meta.url)
    // Written against jsdom 30.0.1 (package.json allows ^30.0.1): a minor bump that
    // moves these private modules lands in the catch below, slower but never wrong.
    const labelImpl = require('jsdom/lib/jsdom/living/nodes/HTMLLabelElement-impl.js').implementation
    const { isLabelable } = require('jsdom/lib/jsdom/living/helpers/form-controls.js')
    const original = Object.getOwnPropertyDescriptor(labelImpl.prototype, 'control')
    if (original?.get && typeof isLabelable === 'function') {
      const walk = original.get
      Object.defineProperty(labelImpl.prototype, 'control', {
        configurable: true,
        get() {
          if (!this.hasAttributeNS(null, 'for')) return walk.call(this)
          const forValue = this.getAttributeNS(null, 'for')
          if (forValue === '') return null
          const root = this.getRootNode({})
          if (typeof root.getElementById !== 'function') return walk.call(this)
          const target = root.getElementById(forValue)
          return target && isLabelable(target) ? target : null
        },
      })
    }
  } catch {
    // jsdom's internals moved: the queries still work, only slower.
  }
}

// KAN-172 — a render test never reaches the network. Under
// renderWithProviders, AuthProvider sends GET /auth/me on mount; in a file
// that installed no fake backend that went to the real localhost:8000, and
// when it settled after vitest had torn jsdom down, React's state update
// threw "window is not defined" and failed the run — on whichever PR was
// unlucky. So a jsdom test's default `fetch` is this stand-in: it records
// the request and never settles (nothing lands after teardown), and the
// test fails below, naming it. `installFakeBackend` replaces it. It is the
// file's baseline `fetch`, not a per-test stub, so `vi.unstubAllGlobals()`
// restores the stand-in, never the real fetch: a request fired after a test
// (an unmount's debounced save, say) still never reaches the network.
let unstubbedRequests: string[] = []
if (typeof window !== 'undefined') {
  globalThis.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    unstubbedRequests.push(`${(init?.method ?? 'GET').toUpperCase()} ${url}`)
    return new Promise<Response>(() => {})
  }
  beforeEach(() => {
    unstubbedRequests = []
  })
}

// KAN-526 — a test that ends on a `findBy*`/`waitFor` ends on a commit React
// made outside `act` (testing-library lifts the act environment while it
// waits). React 19 runs that commit's passive effects, and any render they
// cause, as Scheduler tasks on `setImmediate`, and each such task begins by
// reading `window.event` (react-dom `performWorkOnRootViaSchedulerTask`, the
// passive-effects callback). `cleanup()` unmounts inside `act`, which flushes
// act's own queue but not a task already on the Scheduler's. If the test was
// its file's last, vitest could tear jsdom down before that immediate ran,
// and the task threw «window is not defined»: exit 1 with every test green,
// only under load (OfferGenerateReviewModal's confirm tests, then any file).
// So every jsdom test lets the queued tasks run while `window` still exists:
// each round yields one macrotask turn, so every immediate queued before it
// runs (all of them now find an unmounted root); a task that queues another
// is picked up by the next round. The scheduler package exposes no queue to
// wait on (0.27 has no `unstable_getFirstCallbackNode`), hence the rounds.
// The drain keeps its own reference to the real `setImmediate`, taken when
// this file loads, as React's Scheduler does: a test that leaves fake timers on
// past its own `afterEach` (`vi.useFakeTimers()` fakes `setImmediate` too)
// would otherwise hang the shared teardown.
// KAN-1060: the reference-data batch (KAN-940, hooks/referenceValuesBatch.ts)
// sends its request from a setTimeout(0), not an immediate, and its queue is
// module state shared by a file's tests. Probed on ContractDetailPage's edit
// tests: after a test's last assertion, while its page is still mounted, a
// component starts a reference-label query (useReferenceLabelLookup →
// loadReferenceList, queued with the test already passed and before cleanup);
// under load that batch's timer fired only in the NEXT test, before it had
// installed its fake backend (the «in Italian» test awaits changeLanguage('it')
// first) — «called fetch without a fake backend», charged to the wrong test.
// So the drain also waits real zero-delay timers (taken at load, as above), each
// followed by immediate rounds for the request's own follow-up. KAN-1059: that
// still raced — under load the batch's timer did not always fire within the
// rounds (KAN-1059, KAN-1071: one run in two to three). So after the drain the
// harness sends whatever the batch still holds itself (`sendQueuedReferenceBatch`,
// synchronous), before the test's fake backend is uninstalled: a reference read
// queued during a test is sent to, and answered by, that test's backend
// (KAN-172) whatever the load. Another component's timer with a delay, or a
// chain deeper than the rounds, can still leak.
const SCHEDULER_DRAIN_ROUNDS = 5
const TIMER_DRAIN_ROUNDS = 2
const realSetImmediate = globalThis.setImmediate
const realSetTimeout = globalThis.setTimeout

async function drainImmediates(): Promise<void> {
  for (let round = 0; round < SCHEDULER_DRAIN_ROUNDS; round++) {
    await new Promise<void>((resolve) => realSetImmediate(resolve))
  }
}

async function drainReactScheduler(): Promise<void> {
  await drainImmediates()
  for (let round = 0; round < TIMER_DRAIN_ROUNDS; round++) {
    await new Promise<void>((resolve) => realSetTimeout(resolve, 0))
    await drainImmediates()
  }
}

afterEach(async () => {
  // Unmount first, while the test's own fetch (its fake backend) is still
  // installed: a request sent during unmount belongs to that test (KAN-172).
  if (typeof document !== 'undefined') {
    const { cleanup } = await import('@testing-library/react')
    cleanup()
    await drainReactScheduler()
    const { sendQueuedReferenceBatch } = await import('../hooks/referenceValuesBatch')
    sendQueuedReferenceBatch()
  }
  vi.unstubAllGlobals()
  if (typeof document !== 'undefined') {
    try {
      window.localStorage.clear()
    } catch {
      // no-op — some environments deny storage access
    }
  }
  if (unstubbedRequests.length > 0) {
    const requests = unstubbedRequests
    unstubbedRequests = []
    throw new Error(
      `This render test called fetch without a fake backend: ${requests.join(', ')}. ` +
        'Call installFakeBackend (src/test/fakeBackend.ts) in the test or its beforeEach.',
    )
  }
})

// KAN-438 — the app paints only once its start language's bundle is in
// (main.tsx waits for `i18nReady`; German is fetched on demand like French and
// Italian). Every test starts from that same point: German loaded, every part of it
// (`needTexts()` with no list asks for all, so a test may render a screen
// without its `lazyPage`), English as the fallback. The app fetches English only when it is needed (KAN-992); the
// tests read English texts directly (`getFixedT('en')`) and expect a missing
// key to be known as missing at once, so here it is fetched up front.
// onDemandBundles.fallback.render.test.tsx starts i18n afresh without it.
const { fetchTextsWith, loadFallbackTexts, needTexts } = await import('../i18n')
const { onDemandTexts } = await import('../i18n/bundleLoaders')
await fetchTextsWith(onDemandTexts)
await needTexts()
await loadFallbackTexts()
