// KAN-1010: what every test drive shares - the target it may reach, the sign-in through the login
// screen as a person does it, and the named step that leaves a screenshot in the record.
//
// A drive checks what the screen shows, in German. It never calls the API to check a result
// (the ticket's prompt): the only requests a drive causes are the page's own.

import { expect, test as base, type BrowserContext, type Page, type TestInfo } from '@playwright/test'
import { mayNavigate, resolveTarget, shown, type Target } from './target'
import { passwordOf, USERS, type DriveUser } from './users'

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

/** The drives' `test`: its `page` is guarded before the drive gets it, so no navigation of a drive
 * can come before the guard (review of PR-1, finding D). */
export const test = base.extend({
  page: async ({ page }, provide) => {
    await guardContext(page)
    await provide(page)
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

/** A named step of the day: its title is the record's sentence, and it ends with a screenshot
 * attached under that title (criterion 3, the record a person can read). */
export async function step(page: Page, testInfo: TestInfo, title: string, body: () => Promise<void>): Promise<void> {
  await test.step(title, async () => {
    await guardContext(page)
    await body()
    expectNoStrays(page)
    await testInfo.attach(title, { body: await page.screenshot({ fullPage: false }), contentType: 'image/png' })
  })
}

/** Signs in through the login screen as one of the test Betrieb's users, as the person would, and
 * waits for the start page. */
export async function signIn(page: Page, user: DriveUser): Promise<void> {
  const password = passwordOf(user, process.env)
  if (password instanceof Error) throw password
  await signInWith(page, USERS[user].email, password)
}

/** The sign-in itself, for any address and password (the harness test uses a fake pair).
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
export async function signInWith(page: Page, email: string, password: string): Promise<void> {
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
      await page.getByRole('navigation').getByText('Aufträge').waitFor({ state: 'visible', timeout: SIGN_IN_WAIT_MS })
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
