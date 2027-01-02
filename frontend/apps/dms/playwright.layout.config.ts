import { fileURLToPath } from 'node:url'
import { defineConfig } from '@playwright/test'

// KAN-986 (ADR in the Target Architecture): the layout lane — shell behaviour
// that depends on where the browser really puts things (sticky headings,
// scrolling into view), which jsdom cannot lay out. Chromium against the Vite
// dev server; the API is answered by fixtures in the page (`e2e-layout/
// fixtures.ts`), so no backend or database is needed. The jsdom render tests
// stay the unit lane; `npm run test:layout` runs this one.
// scripts/dev/check passes a free port (LAYOUT_PORT), so two checkouts checking at once never
// share one; by hand the lane takes 5179.
const PORT = Number(process.env.LAYOUT_PORT ?? 5179)

// KAN-1833: the same fonts on every Linux machine, without «Inter», which the app names and does not
// ship (`e2e-layout/fonts.conf`): a session's run measures what the nightly run on GitHub measures.
// LAYOUT_FONTS=installed runs it with whatever the machine has.
const BROWSER_ENV = Object.fromEntries(
  Object.entries({
    ...process.env,
    ...(process.env.LAYOUT_FONTS === 'installed'
      ? {}
      : { FONTCONFIG_FILE: fileURLToPath(new URL('./e2e-layout/fonts.conf', import.meta.url)) }),
  }).filter((entry): entry is [string, string] => entry[1] !== undefined),
)

export default defineConfig({
  testDir: './e2e-layout',
  testMatch: '*.layout.ts',
  outputDir: './e2e-layout/results',
  fullyParallel: true,
  forbidOnly: true,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    browserName: 'chromium',
    viewport: { width: 1440, height: 768 },
    trace: 'off',
    launchOptions: { env: BROWSER_ENV },
  },
  webServer: {
    command: `npx vite --host 127.0.0.1 --port ${PORT} --strictPort`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 60_000,
    // Same origin as the page: the fixtures answer `/v1/*` with no CORS.
    env: { VITE_API_BASE_URL: '/v1' },
  },
})
