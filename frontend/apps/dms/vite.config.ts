import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import { CHUNK_GROUPS } from './chunkGroups.ts'

// https://vite.dev/config/
//
// The default `environment` stays `node` — every pure-function test
// (format, valuationRowMenu, persistedPreferenceStorage, localeKeyParity,
// stockGroupColumns, the colour scan) keeps running with no DOM overhead.
// A render test opts into jsdom per file with a `// @vitest-environment
// jsdom` docblock; `setupFiles` then wires jest-dom's matchers and RTL
// auto-cleanup. So one `npx vitest run` is the whole suite — no new lane, no
// second runner; the nightly run deals the same suite out in shards (KAN-1661).
// A module's door (src/modules/<module>/index.ts, ADR-161) holds re-exports
// and nothing else, so it has no side effects of its own — which the bundler
// cannot prove, because the files it re-exports from are ordinary modules.
// Without this, importing one export from a door makes the door's chunk
// import every file the door names, and a screen that renders one of a
// module's components loads all of them (KAN-636 step 2b, measured: the
// valuation create dialog's load grew 15%). Every other module keeps the
// bundler's default; module-boundaries.test.ts holds a door to re-exports.
// The limit (KAN-636 review): a module a door re-exports whose exports go
// unused through the door is not evaluated in the build, while vitest and the
// dev server evaluate it — so a door-exported file must not depend on a
// side-effect import (a CSS file, a registration) of its own; none does today.
// The pattern names this app's own doors only, never a dependency's.
//
// The UI kit's index file (ui-kit/src/index.ts, re-exports only) could be
// marked the same way, and is left unmarked on purpose (KAN-994, ADR-311).
// Marked, it took the kit's data grid, components, detail layout, planner
// grid and wizard, with TanStack Table and Virtual, out of the start-up
// files: 876,674 to 717,295 bytes (gzip minus 16 %). The first list or
// detail screen of a visit then fetched them, in more and smaller files
// (contract detail as the first: 63 files to 95). Timed in Chromium
// (module loading only, emulated network, cold cache), sign-in, then five
// screens in a row: on 80 ms and 20 Mbit/s the sign-in screen came 22 ms
// sooner and the five screens 36 ms later, almost all of it the first
// (27 ms); on 150 ms, 5 Mbit/s and a CPU four times slower, 110 ms sooner
// and 142 ms later (the first: 103 ms). About even, slightly slower: no gain
// to ship.
// Fetching those files while the sign-in form waits was not measured.
const DOOR = /\/apps\/dms\/src\/modules\/[^/]+\/index\.ts$/

export default defineConfig({
  plugins: [react()],
  build: {
    rolldownOptions: {
      treeshake: { moduleSideEffects: (id) => (DOOR.test(id) ? false : undefined) },
      // KAN-991: the files every visit loads, grouped by kind (chunkGroups.ts).
      // KAN-1020 (ADR-299): `experimental.chunkImportMap` stays off. It would keep an edit to a
      // start-up file from renaming the files that import it (measured: 120 renamed to 1), but
      // Vite 8.2 then empties every lazy screen's preload list and does not inject the map.
      // KAN-1725 (ADR-488): from rolldown 1.2.5 this pass moves modules the entry has already
      // loaded out of `shared` and `icons` into the entry itself. Measured with 1.2.19: 105 files then
      // imported the entry, whose name changes with every screen (chunkGroups.ts). Off, none does, and
      // the files are the ones 1.2.3 made.
      experimental: { chunkOptimization: { avoidRedundantChunkLoads: false } },
      output: { codeSplitting: { groups: CHUNK_GROUPS } },
    },
  },
  test: {
    environment: 'node',
    setupFiles: ['./src/test/setup.ts'],
    // A concrete origin so `localStorage` works in jsdom (the default
    // `about:blank` is an opaque origin where storage throws) and the
    // MemoryRouter isn't the only thing standing between a test and a real
    // URL. Only affects files that opt into the jsdom environment.
    environmentOptions: { jsdom: { url: 'http://localhost/' } },
    // KAN-325 — one timeout for the whole project; no describe or test sets
    // its own. A render test mounts a whole Mantine page in React's
    // development build on jsdom, so its cost is CPU and scales with the
    // machine's load. Measured on the 4-core cloud machine, slowest test
    // (ConfiguratorOverlay.coded "offers all five"): 3.6 s alone, 7 s with
    // four workers on idle cores, 12 s with other builders' suites on the
    // same cores (load average 7–11). 30 s is two and a half times that
    // worst case: a test fails for being wrong, never for being queued. A
    // test that needs more is a test to profile, not a timeout to raise.
    testTimeout: 30_000,
  },
})
