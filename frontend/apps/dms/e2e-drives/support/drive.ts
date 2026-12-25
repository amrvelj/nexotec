// KAN-1010: what every test drive shares - the target it may reach, the sign-in through the login
// screen as a person does it, and the named step that leaves a screenshot in the record.
//
// A drive checks what the screen shows, in German. It never calls the API to check a result
// (the ticket's prompt): the only requests a drive causes are the page's own.

import { expect, test as base, type Browser, type BrowserContext, type Locator, type Page, type TestInfo } from '@playwright/test'
import { mayNavigate, resolveTarget, shown, type Target } from './target'
import { passwordOf, USERS, type DriveUser, type StartPage } from './users'

/** The target of this run; playwright.drives.config.ts refuses to start without one. */
export function driveTarget(): Target {
  const target = resolveTarget(process.env.DRIVE_BASE_URL)
  if (target instanceof Error) throw target
  return target
}

const guarded = new WeakMap<BrowserContext, string[]>()

/** The drive's whole browser context - every page, popups included - may reach the target only:
 * - a request to another origin is aborted before it leaves (`context.route`);
 * - a WebSocket to another origin is closed before it connects (`context.routeWebSocket`);
 * - a redirect hop, which no route sees, is noted when the browser issues it, and the step fails;
 * - service workers are blocked in playwright.drives.config.ts, so none fetches around the route.
 * Every step calls it before its body, so nothing a drive does comes before the guard. */
export async function guardContext(page: Page): Promise<void> {
  const context = page.context()
  if (guarded.has(context)) return
  const strays: string[] = []
  guarded.set(context, strays)
  const target = driveTarget()
  await context.route('**/*', async (route) => {
    if (mayNavigate(target, route.request().url())) await route.continue()
    else {
      strays.push(shown(route.request().url()))
      await route.abort('blockedbyclient')
    }
  })
  await context.routeWebSocket(/.*/, (socket) => {
    if (mayNavigate(target, socket.url())) socket.connectToServer()
    else {
      strays.push(shown(socket.url()))
      void socket.close()
    }
  })
  context.on('request', (request) => {
    if (request.redirectedFrom() && !mayNavigate(target, request.url())) strays.push(shown(request.url()))
  })
}

/** The size of the technician's phone: a common phone's screen in CSS pixels, drawn at twice the
 * density so its screenshots read as sharply as the desk's (PR-3a). */
export const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }

type WindowOptions = { baseURL?: string; locale?: string; timezoneId?: string; serviceWorkers?: 'allow' | 'block' }

/** A second person's own window: a context of its own, so its sign-in is its own, with the test's
 * address, language, time zone and service-worker block, guarded before the drive gets it. After
 * the test it is checked for strays once more - a redirect hop is only noted, never stopped - and
 * closed whatever that check says (reviews of PR-3a, F5 and F7). */
async function ownWindow(
  browser: Browser,
  options: WindowOptions,
  size: { viewport: { width: number; height: number }; deviceScaleFactor?: number; isMobile?: boolean; hasTouch?: boolean } | undefined,
  provide: (page: Page) => Promise<void>,
  testInfo: TestInfo,
): Promise<void> {
  const context = await browser.newContext({ ...options, ...size })
  const own = await context.newPage()
  await guardContext(own)
  try {
    await provide(own)
    if (testInfo.status === testInfo.expectedStatus) expectNoStrays(own)
  } finally {
    await context.close()
  }
}

/** The drives' `test`:
 * - its `page` - the desk's window - is guarded before the drive gets it, so no navigation of a
 *   drive can come before the guard (review of PR-1, finding D);
 * - `phone` is a second person's window, phone-sized (the technician's phone, slice 1 section 4);
 * - `colleague` is a second person's window at a desk of their own, the size of `page`.
 * Only a drive that names one gets it. When a test fails, Playwright keeps one page snapshot
 * (`error-context.md`): for a failed `expect`, the window that `expect` looked at; for any other
 * failure one window only, which need not be the one that failed. The failure screenshots show
 * every window, and the error names the step and its locator (reviews of PR-3a, F4, and of
 * KAN-1172, F6). */
export const test = base.extend<{ phone: Page; colleague: Page }>({
  page: async ({ page }, provide) => {
    await guardContext(page)
    await provide(page)
  },
  phone: async ({ browser, baseURL, locale, timezoneId, serviceWorkers }, provide, testInfo) => {
    await ownWindow(browser, { baseURL, locale, timezoneId, serviceWorkers }, PHONE, provide, testInfo)
  },
  colleague: async ({ browser, baseURL, locale, timezoneId, serviceWorkers, viewport }, provide, testInfo) => {
    await ownWindow(browser, { baseURL, locale, timezoneId, serviceWorkers }, viewport ? { viewport } : undefined, provide, testInfo)
  },
})

export { expect }

/** What the drive's context reached for outside its target so far (shown, never with a query). */
export function straysOf(page: Page): readonly string[] {
  return guarded.get(page.context()) ?? []
}

/** Fails the drive when anything in its context reached for another origin. */
function expectNoStrays(page: Page): void {
  const strays = straysOf(page)
  expect(strays, 'requests to an origin other than the drive\'s target').toEqual([])
}

/** What shows that the screen is still waiting for an answer: a loader, a button that is busy
 * (Mantine marks it `data-loading`), a skeleton standing in for content (Mantine's), or a region
 * marked busy (`aria-busy`, the standard marker: the kit's data grid while its rows load and while it
 * fetches the next page, the global search while it asks; KAN-1213 - the grid's skeleton rows are
 * plain divs, which the first three never matched, so a list was photographed mid-load). */
export const BUSY = '.mantine-Loader-root, [data-loading], .mantine-Skeleton-root[data-visible], [aria-busy="true"]'

/** How long a step's screenshot waits for the screen to settle. A screen still busy after that is
 * photographed as it stands: a spinner that does not end is itself something to look at. */
const SETTLE_MS = 10_000

/** Waits, within SETTLE_MS, until the screen has settled: no element of BUSY is drawn, and no
 * element on screen is in the middle of a transition driven by script (KAN-1213). Mantine's
 * `Transition` (a tooltip, a menu, a dialog opening) first renders its element with an inline
 * `opacity: 0` beside an inline `transition-property`, and only a frame later sets the opacity it
 * transitions to: a tooltip a step has just asserted is in the page, but not yet seen, and the
 * screenshot's `animations: 'disabled'` finishes CSS transitions, not that first frame. A screen
 * that does not settle in time is photographed as it stands. */
export async function settle(page: Page, timeout = SETTLE_MS): Promise<void> {
  await page
    .waitForFunction(
      (selector) => {
        const drawn = (element: Element) => element.getClientRects().length > 0
        if ([...document.querySelectorAll(selector)].some(drawn)) return false
        const entering = [...document.querySelectorAll<HTMLElement>('[style*="transition"]')].some(
          (element) => element.style.transitionProperty !== '' && element.style.opacity !== '' && Number(element.style.opacity) < 1 && drawn(element),
        )
        return !entering
      },
      BUSY,
      { timeout },
    )
    .catch(() => undefined)
}

/** A named step of the day: its title is the record's sentence, and it ends with a screenshot
 * attached under that title (criterion 3, the record a person can read). The screenshot waits
 * until the screen has settled (`settle`: KAN-1177, the nightly run reads every screenshot, and one
 * taken while an answer was still on its way showed a spinner where the result belongs; KAN-1213,
 * the grid's skeleton rows and a tooltip still fading in), and it finishes the page's transitions,
 * so a button that has just changed shows its new label, not a frame of the change (PR-3a). */
export async function step(page: Page, testInfo: TestInfo, title: string, body: () => Promise<void>): Promise<void> {
  await test.step(title, async () => {
    await guardContext(page)
    await body()
    expectNoStrays(page)
    await settle(page)
    await testInfo.attach(title, { body: await page.screenshot({ fullPage: false, animations: 'disabled' }), contentType: 'image/png' })
  })
}

/** Signs in through the login screen as one of the test Betrieb's users, as the person would, and
 * waits for the user's start page. */
export async function signIn(page: Page, user: DriveUser): Promise<void> {
  const password = passwordOf(user, process.env)
  if (password instanceof Error) throw password
  await signInWith(page, USERS[user].email, password, USERS[user].startPage)
}

/** What the start page shows once the sign-in is through: the desk's sidebar, by an entry every desk
 * user has («Aufträge» and the other modules follow what the role may read, KAN-872), or the heading
 * of the technician's phone screens. */
function startPageOf(page: Page, startPage: StartPage): Locator {
  return startPage === 'phone'
    ? page.getByRole('heading', { name: 'Meine Arbeiten' })
    : page.getByRole('navigation', { name: 'Hauptnavigation' }).getByRole('link', { name: 'Kontakte', exact: true })
}

/** The sign-in itself, for any address and password (the harness test uses a fake pair), waiting for
 * the start page the user lands on (the desk's, unless said).
 *
 * The password is set into the field by a page script, never with `fill`/`type`/`press`: those
 * name the typed value in the step's title, which the HTML record keeps (review of PR-1). The
 * script sets the value as the browser's own setter does and announces it with `input`, which is
 * what React's controlled field listens to.
 *
 * While the password is in the field, nothing may fail the test: Playwright takes a red test's page
 * snapshot (`error-context.md`, copied into the record, every field's value in it) the moment an
 * `expect` fails, and at teardown for any other failure - the test timeout included (reviews of
 * PR-1). So, before the password is set, the test's timeout is extended by this sign-in's whole
 * budget, which it then cannot outrun; the click and the wait for the start page are bounded and
 * caught, never an `expect`; and only once the field is empty again does a plain error go on. If
 * the field cannot be emptied, the page is closed first: a closed page leaves no snapshot.
 * secretScan.ts fails a run whose record holds a password all the same. */
export async function signInWith(page: Page, email: string, password: string, startPage: StartPage = 'desk'): Promise<void> {
  await guardContext(page)
  await page.goto('/login')
  await expect(page.getByRole('heading', { name: 'Anmelden' })).toBeVisible()
  // The password goes only into the target's own login screen.
  expect(new URL(page.url()).origin).toBe(driveTarget().origin)
  await page.getByLabel('E-Mail-Adresse').fill(email)
  const field = page.getByLabel('Passwort')
  test.info().setTimeout(test.info().timeout + SIGN_IN_BUDGET_MS)
  const signedIn = await (async () => {
    try {
      await setValue(field, password, SIGN_IN_WAIT_MS)
      await page.getByRole('button', { name: 'Anmelden' }).click({ timeout: SIGN_IN_WAIT_MS })
      await startPageOf(page, startPage).waitFor({ state: 'visible', timeout: SIGN_IN_WAIT_MS })
      return true
    } catch {
      return false
    }
  })()
  if (!signedIn) {
    const emptied = await setValue(field, '', CLEAR_WAIT_MS).then(
      () => true,
      () => false,
    )
    if (!emptied) await page.close().catch(() => undefined)
    throw new Error('The sign-in did not reach the start page: the login screen is still showing, or it refused.')
  }
  expectNoStrays(page)
}

// Long enough for staging's free instance to wake. The budget is what the window with the password
// in the field may take at most - set, click, wait, empty - with a margin for the page's own work.
const SIGN_IN_WAIT_MS = 30_000
const CLEAR_WAIT_MS = 2_000
const SIGN_IN_BUDGET_MS = 3 * SIGN_IN_WAIT_MS + CLEAR_WAIT_MS + 10_000

async function setValue(field: ReturnType<Page['getByLabel']>, value: string, timeout?: number): Promise<void> {
  await field.evaluate(
    (element, next) => {
      const input = element as HTMLInputElement
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
      setter?.call(input, next)
      input.dispatchEvent(new Event('input', { bubbles: true }))
    },
    value,
    timeout === undefined ? undefined : { timeout },
  )
}

/** KAN-1255: the parts a native date or time field is drawn with, in the order the browser draws
 * them. A Swiss German field gives `[20, 12, 2026]` for 20.12.2026 and `[1, 50]` for 01:50; a US one
 * `[12, 20, 2026]` and `[1, 50, 'AM']`. A numeric part is a number, the AM/PM part its text.
 *
 * KAN-1298: the parts are read from the field's own drawing, the browser's user-agent shadow tree
 * (each part an element whose `pseudo` is `-webkit-datetime-edit-<part>-field`, holding the text
 * drawn), over the DevTools protocol's DOM domain with `pierce` - no page script reaches that tree.
 * Until KAN-1298 they were read from the accessibility tree (`Accessibility.getFullAXTree`, a
 * spin button per part). On drives.yml's runner (ubuntu-26.04, `npx playwright install chromium`)
 * that tree held no spin buttons under the field - «no native date or time field named «Datum
 * Beginn»» on every run since PR 619 - while the runner's own screenshot of the same page showed
 * «20.12.2026» and «01:50», and a cloud session's Chromium of the same build gave them. The
 * drawing is what a person sees, so it is what this proves. `label` is the field's accessible
 * name (exact). */
export async function nativeFieldParts(page: Page, label: string): Promise<(number | string)[]> {
  // By its accessible name, as Playwright's role query computes it (a required field's «*» is
  // aria-hidden and not part of it; the label's text is), and only a native date or time input.
  const field = page
    .getByRole('textbox', { name: label, exact: true })
    .and(page.locator('input[type="date"], input[type="time"]'))
  if ((await field.count()) === 0) throw new Error(`no native date or time field named «${label}» is on the page`)
  const marker = `native-field-${Date.now()}-${Math.random().toString(36).slice(2)}`
  await field.first().evaluate((element, mark) => element.setAttribute('data-native-field-parts', mark), marker)
  const cdp = await page.context().newCDPSession(page)
  try {
    const { root } = (await cdp.send('DOM.getDocument', { depth: 0 })) as { root: { nodeId: number } }
    const { nodeId } = (await cdp.send('DOM.querySelector', {
      nodeId: root.nodeId,
      selector: `[data-native-field-parts="${marker}"]`,
    })) as { nodeId: number }
    type DomNode = { nodeType: number; nodeValue?: string; attributes?: string[]; children?: DomNode[]; shadowRoots?: DomNode[] }
    const { node } = (await cdp.send('DOM.describeNode', { nodeId, depth: -1, pierce: true })) as { node: DomNode }
    const parts: (number | string)[] = []
    const text = (item: DomNode): string =>
      item.nodeType === 3 ? (item.nodeValue ?? '') : [...(item.shadowRoots ?? []), ...(item.children ?? [])].map(text).join('')
    const walk = (item: DomNode) => {
      const attributes = item.attributes ?? []
      const pseudo = attributes[attributes.indexOf('pseudo') + 1]
      if (attributes.includes('pseudo') && /^-webkit-datetime-edit-\w+-field$/.test(pseudo ?? '')) {
        const drawn = text(item).trim()
        parts.push(/^\d+$/.test(drawn) ? Number(drawn) : drawn)
        return
      }
      for (const child of [...(item.shadowRoots ?? []), ...(item.children ?? [])]) walk(child)
    }
    walk(node)
    if (parts.length === 0) throw new Error(`the field «${label}» draws no date or time parts`)
    return parts
  } finally {
    await cdp.detach()
    await field.first().evaluate((element) => element.removeAttribute('data-native-field-parts'))
  }
}
