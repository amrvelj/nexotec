// KAN-1010 (review of PR-1, finding 2): the guard of support/drive.ts, proven in the browser it
// guards. No sign-in and no password: the pages below are answered inside the browser on the
// target's own origin (`page.route` wins over the context's route), and the foreign origin is
// never reached - a request to it is aborted, a WebSocket to it closed, and a redirect hop to it,
// which no route can stop, is caught and would fail a drive.

import { expect, guardContext, straysOf, test } from '../support/drive'

const FOREIGN = 'https://drive-guard.invalid'

test('Der Schutz: ein Drive erreicht keine andere Adresse', async ({ page }) => {
  await guardContext(page)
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
})
