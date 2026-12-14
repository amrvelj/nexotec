// KAN-1010 (reviews of PR-1): the harness of support/drive.ts proven in the browser it guards. These
// are not working days: they run as the project «harness» (`npm run drives` runs both projects; the
// robot's record may run `--project drives` alone). No real sign-in and no real password: every page
// below is answered inside the browser on the target's own origin (`page.route` wins over the
// context's route), so nothing reaches staging or a foreign host - `.invalid` resolves nowhere.

import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { expect, signInWith, step, straysOf, test } from '../support/drive'

const FOREIGN = 'https://drive-guard.invalid'

test('Der Schutz: was eine andere Adresse sucht, wird angehalten oder bemerkt', async ({ page }) => {
  const blocked: string[] = []
  page.context().on('requestfailed', (request) => {
    if (request.failure()?.errorText === 'net::ERR_BLOCKED_BY_CLIENT') blocked.push(new URL(request.url()).origin)
  })
  await page.route('**/__drive-guard/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/redirect')) {
      await route.fulfill({ status: 302, headers: { location: `${FOREIGN}/after-redirect?token=x` } })
    } else {
      await route.fulfill({
        contentType: 'text/html',
        body: `<a href="${FOREIGN}/popup" target="_blank">Weg</a>
          <script>try { new WebSocket('wss://drive-guard.invalid/socket') } catch (e) {}</script>`,
      })
    }
  })

  // A page of the target's own origin, its WebSocket to another one, and a popup to another one.
  await page.goto('/__drive-guard/page')
  const popup = page.waitForEvent('popup')
  await page.getByText('Weg').click()
  await (await popup).waitForLoadState().catch(() => undefined)
  // A redirect from the target's origin to another one.
  await page.goto('/__drive-guard/redirect').catch(() => undefined)

  await expect
    .poll(() => [...straysOf(page)].sort())
    .toEqual([`${FOREIGN}/after-redirect`, `${FOREIGN}/popup`, 'wss://drive-guard.invalid/socket'].sort())
  // The popup's request was stopped by the guard itself, not by a name that resolves nowhere.
  expect(blocked).toContain(FOREIGN)
})

test('Der Schutz: ein Schritt, der eine andere Adresse sucht, schlägt fehl', async ({ page }, testInfo) => {
  await page.route('**/__drive-guard/**', (route) =>
    route.fulfill({ contentType: 'text/html', body: `<img src="${FOREIGN}/pixel.png">` }),
  )
  const failing = step(page, testInfo, 'Ein Schritt mit fremder Adresse', async () => {
    await page.goto('/__drive-guard/page')
    await expect.poll(() => straysOf(page).length).toBeGreaterThan(0)
  })
  await expect(failing).rejects.toThrow(/an origin other than the drive's target/)
})

// A sign-in that fails, left to fail its test as a red drive would - so Playwright writes the red
// test's page snapshot (`error-context.md`) - and then a second test reads what the first one wrote.
// Serial, in one worker: the second needs the first's output folder.
const NEVER_SIGNS_IN = `<main><h1>Anmelden</h1>
  <label>E-Mail-Adresse <input type="email"></label>
  <label>Passwort <input type="password"></label>
  <button type="button">Anmelden</button></main>`

test.describe.serial('Die Anmeldung scheitert', () => {
  const password = 'Harness-Pw-7319!'
  let failedOutput = ''

  test('eine Anmeldung, die nicht durchkommt (rot erwartet)', async ({ page }, testInfo) => {
    test.fail()
    failedOutput = testInfo.outputDir
    // A login screen that never signs anybody in.
    await page.route('**/login', (route) => route.fulfill({ contentType: 'text/html', body: NEVER_SIGNS_IN }))
    await signInWith(page, 'harness@drive-guard.invalid', password)
  })

  test('steht das Passwort nirgends, auch nicht im Bild der roten Seite', async () => {
    expectNoPasswordIn(failedOutput)
  })

  // The same, when the test's own timeout is nearly spent as the sign-in begins: the timeout may
  // not fire while the password is in the field (third review of PR-1).
  test('eine Anmeldung kurz vor dem Ende der Testzeit (rot erwartet)', async ({ page }, testInfo) => {
    test.fail()
    test.setTimeout(8_000)
    failedOutput = testInfo.outputDir
    await page.route('**/login', (route) => route.fulfill({ contentType: 'text/html', body: NEVER_SIGNS_IN }))
    await page.waitForTimeout(5_000) // the steps of the day before it
    await signInWith(page, 'harness@drive-guard.invalid', password)
  })

  test('steht das Passwort auch dann nirgends', async () => {
    expectNoPasswordIn(failedOutput)
  })

  function expectNoPasswordIn(folder: string): void {
    const written = filesUnder(folder)
    // The red test left its page snapshot: the check below reads a file that exists.
    expect(written.some((file) => file.endsWith('error-context.md'))).toBe(true)
    expect(written.filter((file) => readFileSync(file).includes(password))).toEqual([])
  }
})

function filesUnder(folder: string): string[] {
  try {
    return readdirSync(folder).flatMap((name) => {
      const path = join(folder, name)
      return statSync(path).isDirectory() ? filesUnder(path) : [path]
    })
  } catch {
    return []
  }
}
