// KAN-1213: a step's screenshot waits for the screen to settle (support/drive.ts, `settle`), proven in
// the browser it guards. The pages are answered inside the browser on the target's own origin, as in
// guard.harness.ts: nothing reaches staging, no sign-in.

import { expect, settle, test } from '../support/drive'

test('Ein Schritt wartet, bis die Skelettzeilen des Rasters der Liste gewichen sind', async ({ page }) => {
  // The kit's data grid while its first page loads: a rowgroup marked busy holding plain divs (not a
  // Mantine skeleton), replaced by the rows 800 ms later.
  await page.route('**/__drive-settle/**', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<div role="table"><div role="rowgroup" aria-busy="true" style="height:40px">
          <div data-testid="datagrid-skeleton-row" style="height:40px;background:silver"></div></div></div>
        <script>setTimeout(() => {
          const group = document.querySelector('[role=rowgroup]')
          group.removeAttribute('aria-busy')
          group.innerHTML = '<div role="row">SA-2026-00001</div>'
        }, 800)</script>`,
    }),
  )
  await page.goto('/__drive-settle/grid')
  await expect(page.getByTestId('datagrid-skeleton-row')).toBeVisible()
  await settle(page)
  // Read at once, not retried: what the screenshot taken now would show.
  expect(await page.getByTestId('datagrid-skeleton-row').count()).toBe(0)
  expect(await page.getByRole('row').textContent()).toBe('SA-2026-00001')
})

test('Ein Schritt wartet, bis ein eben erschienener Tooltip zu sehen ist', async ({ page }) => {
  // Mantine's Transition as a tooltip opens: first an inline opacity 0 beside the transition, a
  // moment later the opacity it fades to (here after 300 ms, longer than a frame, so the wait shows).
  await page.route('**/__drive-settle/**', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: `<div role="tooltip" style="transition-property: opacity; transition-duration: 100ms; opacity: 0">Die Rechnung wurde bereits angefordert.</div>
        <script>setTimeout(() => { document.querySelector('[role=tooltip]').style.opacity = '1' }, 300)</script>`,
    }),
  )
  await page.goto('/__drive-settle/tooltip')
  // In the page, with its text, as the drive's assertion sees it - and not yet seen.
  await expect(page.getByRole('tooltip')).toHaveText('Die Rechnung wurde bereits angefordert.')
  expect(await page.getByRole('tooltip').evaluate((element) => (element as HTMLElement).style.opacity)).toBe('0')
  await settle(page)
  expect(await page.getByRole('tooltip').evaluate((element) => (element as HTMLElement).style.opacity)).toBe('1')
})

test('Ein Bildschirm, der sich nicht beruhigt, wird nach der Frist so aufgenommen, wie er steht', async ({ page }) => {
  await page.route('**/__drive-settle/**', (route) =>
    route.fulfill({ contentType: 'text/html', body: '<div role="rowgroup" aria-busy="true" style="height:40px">…</div>' }),
  )
  await page.goto('/__drive-settle/forever')
  const started = Date.now()
  await settle(page, 500)
  expect(Date.now() - started).toBeLessThan(5_000)
  await expect(page.locator('[aria-busy="true"]')).toBeVisible()
})
