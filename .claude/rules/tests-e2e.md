---
paths:
  - "frontend/apps/dms/e2e-layout/**"
  - "frontend/apps/dms/playwright.layout.config.ts"
  - "frontend/apps/dms/e2e-drives/**"
  - "frontend/apps/dms/playwright.drives.config.ts"
  - ".github/workflows/drives.yml"
---
<!-- Maintainer note. KAN-986 (layout lane), KAN-1010 and KAN-1171 (drives); ADR-367, ADR-376. The layout lane moved
out of tests-frontend.md by KAN-1164/KAN-1275 (2026-12-21), so a render test does not load the browser lanes.
Last verified against main@e3ef324 (2026-12-21). -->

# Browser lanes: layout tests and recorded drives

- **Layout lane (KAN-986):** behaviour that depends on real layout (sticky sidebar headings,
  scrolling into view, a button moving under its press) is tested in Chromium, not jsdom: `frontend/apps/dms/e2e-layout/*.layout.ts`
  (Playwright against the Vite dev server, `/v1/*` answered in the page by `e2e-layout/fixtures.ts`;
  a layout test takes `test` from there, whose `page` fails the test on a page error, KAN-1218),
  run by `npm run test:layout --prefix frontend/apps/dms`; `scripts/dev/check` runs it when
  `ui-kit/src/shell/`, `src/layout/` or the lane changes (KAN-986). A new layout test is proved red
  by breaking the layout it guards.
- **Recorded test drives** (KAN-1010, ADR-367): `e2e-drives/drives/*.drive.ts`, Playwright through the real
  login on staging in the test Betrieb, German screen text checked, every step recorded; `npm run drives`,
  type-checked by `tsc -b` (`tsconfig.drives.json`). After each push to main `drives.yml` waits for staging to
  name the merged commit and runs them (KAN-1171, ADR-376; a red run opens a `drives-red` issue). Not a merge
  gate; the nightly staging test (`/staging-nightly`) reads them. The acceptance index names per check the
  drives that show it (`tests/aftersales/test_slice1_acceptance_checks.py::test_every_named_drive_exists`).
  README in `e2e-drives/`.
