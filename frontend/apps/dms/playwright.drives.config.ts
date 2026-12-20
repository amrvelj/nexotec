import { defineConfig } from '@playwright/test'
import { resolveTarget } from './e2e-drives/support/target'

// KAN-1010 (AS2-13; ADR-367): the recorded test drives. A drive is a working
// day of a garage, or one piece of it such as a sale (KAN-1172), clicked through like a person in
// a real browser, signed in as one of the test
// Betrieb's users (KAN-962), checking the German text on the screen. `npm run drives` runs every
// drive against the local dev server (`npm run dev` and `scripts/dev/run-api`, after
// `scripts/seed_test_betrieb.py`); `DRIVE_BASE_URL=https://dms-staging-tb9w.onrender.com npm run
// drives` runs them against staging. Any other address is refused here, before a browser starts.
//
// Not a merge gate (Route B: scripts/dev/check is), and not a lane of the check: a drive needs a
// seeded Betrieb and its passwords. They run after every deploy of main to staging
// (.github/workflows/drives.yml, KAN-1171, support/robot.ts) and every night on staging, after the
// unattended run, in a scheduled session that looks at each step's screenshot and files what it
// finds (KAN-1177, .claude/skills/staging-nightly).
const target = resolveTarget(process.env.DRIVE_BASE_URL)
if (target instanceof Error) throw target

export default defineConfig({
  // The working days, and apart from them the harness's own tests in the browser it guards.
  projects: [
    { name: 'drives', testDir: './e2e-drives/drives', testMatch: '*.drive.ts' },
    { name: 'harness', testDir: './e2e-drives/harness', testMatch: '*.harness.ts' },
  ],
  outputDir: './e2e-drives/results',
  // A working day runs in order; two drives at once would share the Betrieb's records.
  fullyParallel: false,
  workers: 1,
  forbidOnly: true,
  retries: 0,
  // A step that waits for the screen waits as long as a person would; staging's free instance may
  // first wake up.
  timeout: 180_000,
  expect: { timeout: 15_000 },
  reporter: [
    ['list'],
    ['html', { outputFolder: './e2e-drives/record', open: 'never' }],
    // Which drive turned red at which named step, for the robot's issue (KAN-1171): in the results
    // folder, before the secret scan, which reads it with the rest of the record.
    ['./e2e-drives/support/outcome.ts', { file: './e2e-drives/results/outcome.json' }],
    // Each named step's screenshot as a file, beside steps.json: what the nightly run looks at
    // (KAN-1177, support/stepShots.ts).
    ['./e2e-drives/support/stepShots.ts', { folder: './e2e-drives/steps' }],
    // Last: fails the run when its record holds a password (support/secretScan.ts).
    // KAN-1171: and writes its verdict, clean or not, for the robot, which reads it after the exit code.
    [
      './e2e-drives/support/secretScan.ts',
      { folders: ['./e2e-drives/record', './e2e-drives/results', './e2e-drives/steps'], verdictFile: './e2e-drives/secret-scan.json' },
    ],
  ],
  use: {
    baseURL: target.origin,
    browserName: 'chromium',
    viewport: { width: 1440, height: 900 },
    locale: 'de-CH',
    timezoneId: 'Europe/Zurich',
    // KAN-1255: `locale` sets the page's language and Intl, but headless Chromium draws its native
    // date and time fields (`<input type="date">`, `type="time"`) in the language of its process,
    // read from `LANG`. A container without one drew «12/20/2026» and «01:50 AM» on German screens,
    // and `--lang` alone does not change that (tried). So the browser process gets a Swiss German
    // `LANG` (and `--lang` for its own texts); every window of a drive - page, phone, colleague -
    // is a context of this one browser. Proven by harness/nativeFields.harness.ts.
    launchOptions: {
      args: ['--lang=de-CH'],
      env: { ...process.env, LANG: 'de_CH.UTF-8', LANGUAGE: 'de_CH:de' },
    },
    // A trace keeps every typed value: it stays off (support/secretScan.ts would fail the run).
    trace: 'off',
    // A service worker fetches around the context's route (support/drive.ts, guardContext).
    serviceWorkers: 'block',
    screenshot: 'only-on-failure',
  },
})
