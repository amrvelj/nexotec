// KAN-1010: what every test drive shares - the target it may reach, the sign-in through the login
// screen as a person does it, and the named step that leaves a screenshot in the record.
//
// A drive checks what the screen shows, in German. It never calls the API to check a result
// (the ticket's prompt): the only request a drive makes is the page's own.

import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { mayNavigate, resolveTarget, type Target } from './target'
import { passwordOf, USERS, type DriveUser } from './users'

/** The target of this run, resolved once; playwright.drives.config.ts refuses to start without it. */
export function driveTarget(): Target {
  const target = resolveTarget(process.env.DRIVE_BASE_URL)
  if (target instanceof Error) throw target
  return target
}

/** Every page of a drive refuses a request to another origin before it leaves the browser, so a link
 * or a redirect cannot carry a drive - and the password it types - anywhere else. signIn sets it
 * up first; a drive that opens a second page calls it for that page too. */
export async function guardPage(page: Page): Promise<void> {
  const target = driveTarget()
  await page.route('**/*', async (route) => {
    if (mayNavigate(target, route.request().url())) await route.continue()
    else await route.abort('blockedbyclient')
  })
}

export { expect, test }

/** A named step of the day: its title is the record's sentence, and it ends with a screenshot
 * attached under that title (criterion 3, the record a person can read). */
export async function step(page: Page, testInfo: TestInfo, title: string, body: () => Promise<void>): Promise<void> {
  await test.step(title, async () => {
    await body()
    await testInfo.attach(title, { body: await page.screenshot({ fullPage: false }), contentType: 'image/png' })
  })
}

/** Signs in through the login screen, as the person would, and waits for the start page. */
export async function signIn(page: Page, user: DriveUser): Promise<void> {
  const password = passwordOf(user, process.env)
  if (password instanceof Error) throw password
  await guardPage(page)
  await page.goto('/login')
  await expect(page.getByRole('heading', { name: 'Anmelden' })).toBeVisible()
  await page.getByLabel('E-Mail-Adresse').fill(USERS[user].email)
  await page.getByLabel('Passwort').fill(password)
  await page.getByRole('button', { name: 'Anmelden' }).click()
  await expect(page.getByRole('navigation').getByText('Aufträge')).toBeVisible()
}
