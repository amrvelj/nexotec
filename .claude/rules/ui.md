---
paths:
  - "frontend/apps/dms/src/App.tsx"
  - "frontend/apps/dms/src/test/screens/**"
  - "frontend/apps/dms/src/modules/**"
  - "frontend/apps/dms/src/shared/*"
  - "frontend/apps/dms/src/architecture/module-boundaries*"
  - "frontend/apps/dms/src/layout/**"
  - "frontend/apps/dms/src/api/**"
  - "frontend/packages/ui-kit/src/**"
  - "frontend/*"
  - "frontend/apps/dms/*"
  - "frontend/packages/ui-kit/*"
  - "frontend/apps/dms/public/favicon.svg"
  - "frontend/apps/dms/src/*.css"
  - "frontend/apps/dms/src/*.d.ts"
  - "frontend/apps/dms/src/assets/**"
  - "frontend/apps/dms/src/shared/address/**"
  - "frontend/apps/dms/src/shared/commissioning/**"
  - "frontend/apps/dms/src/shared/grid/filtersParam*"
  - "frontend/apps/dms/src/shared/grid/grid*"
  - "frontend/apps/dms/src/shared/routes/**"
  - "frontend/apps/dms/src/shared/supportSession/**"
---
<!-- Maintainer note. UI/UX Specification (the one UI page), UI/UX Core Principles, ADR-076, ADR-161,
ADR-177, KAN-35. Split by KAN-615 (2026-11-13) into this file (what binds every screen) and the ui-* files. Last verified against main@e3ef324 (2026-12-21). -->

# Anything a user can see

The failure these rules prevent is silent: a screen that works, passes review, and looks like it
came from a different product. The concern files: `ui-grid.md` (filters: `ui-grid-filters.md`; toolbar line: `ui-grid-toolbar.md`; keys and row links: `ui-grid-keys.md`) · `ui-forms.md` (number fields: `ui-number-fields.md`) ·
`ui-detail.md` · `ui-i18n.md` (refusals: `ui-i18n-refusals.md`) · `ui-formats.md` · `ui-shell.md` (global search: `ui-shell-search.md`).

## Two binding references, in this order

1. **UI/UX Specification — the one UI page** (Notion, linked in CLAUDE.md): tokens, shell, action
   bar, data grid, detail screens, forms, component contracts, screen inventory. It **wins over a
   module PRD on presentation** — a PRD says *what* a screen does, the spec says *how*.
2. **The interactive prototype** — the reference implementation, normative for presentation.
   Drive folder (path in CLAUDE.md) → `dms-platform/ui-prototype/nexotec-prototype.html`.

Where the spec page and the prototype disagree, one of them has a defect: **stop and ask**, never
pick whichever is closer to hand. Where the prototype and a PRD disagree on a *rule* (not on
presentation), that is a conflict to surface, not a preference to pick.

- Open the prototype in the desktop preview (`.claude/launch.json` → `nexotec-prototype`) and click
  through the screens you are about to build. **Never read the built HTML** (~860 KB): grep `src/`
  beside it — a route (`#/valuations`), a component (`NX.rowGroup`), an i18n key. `HOW-TO-USE.md`
  in that folder is the short version.
- **A build session does not change the prototype.** It is maintained from the spec side; if it
  looks wrong, that is a spec question for Anto. Only when Anto asks: edit `src/` and run
  `python3 build.py` there — never the built file (a hook blocks it).

## Components come from the UI kit

Grids, filter controls, detail headers, pickers, form dialogs and document renderers come from
`frontend/packages/ui-kit` (`datagrid/`, `detail/`, `shell/`, `wizard/`, `components/`, `format/`, `planner/`;
tokens in `tokens.css`/`tokens.ts`). Writing one inside a module package means you are in the wrong
package; a need the kit cannot meet is a ui-kit change plus an ADR — never a local component. No
colour outside the tokens. A kit component ships no user-visible string of its own (`ui-i18n-kit.md`).
Money is `CHF 12'500.00` through the kit's `ChfInput`, a date-only value renders through
`formatDateOnly` (`ui-formats.md`; architecture tests enforce both). A document body written as
markdown renders through the kit's `DocumentText` (ADR-177): a subset, as React text, never HTML;
links only https, http, mailto.
**A screen's title is the kit's `PageTitle`**, its one `h1` (`page-title.test.ts`).
**A process's actions sit in the kit's process bar** (ADR-378, ADR-398; `StickyActionFooter`): left `exitAction` (required),
`backAction` («Zurück», subtle), `nextAction` (outline: «Weiter», or a host's way on), right `mainAction`, pale while `notReady` holds its
words (grey; `pressedWords` red after an early press; `readyWords` grey once ready, KAN-1263), never disabled; an early press calls `onNotReady` (`loading`: held only while a change is being saved or the page is read again, KAN-1686). Sticky:
a process page is a column filling the window; a guide of steps is the kit `Wizard` with `process`.
`process-pages-use-the-process-bar.test.ts` lists the process pages (no filled button of their own, no hand-made sticky); a list or record page keeps its main action top right (ADR-061), a dialog its own footer.
A process's way out (`exitAction`, an overlay's ✕ and Escape) that would throw typed entries away asks first (ADR-401, KAN-1286): `shared/useDiscardQuestion(dirty, closeOverlay?, form?)` — the kit's
`DiscardQuestion`, «Eingaben verwerfen?»; in an overlay it guards the close button and Escape too (`useOverlayCloseGuard`). The configurator's «Zurück zur Auswahl» asks it too (KAN-1296). Nothing typed → no question.

## Where the code lives (ADR-161)

A module, `src/modules/<module>/`, keeps every screen, component, hook and helper of its own there
(Verwaltung and Nexotec's screens: `admin`); there is no `src/pages/`, `components/`, `hooks/` or `utils/`.
A test of several modules' screens is in `src/test/screens/`. Other code reaches a module only through its `index.ts` (the router's lazy pages and tests excepted; `architecture/module-boundaries.test.ts`),
which never names one of its own `pages/` and holds re-exports only (the build treats a door as free of side effects); what the shell or several modules use is in `src/shared/`.

## Evidence and API types

- Every visible change ends with a screenshot of the changed screen, taken after the last code
  change; the hand-over gate checks for one of this exact tree (how: `/ticket`, step 5). Render
  tests: `tests-frontend.md`.
- `src/api/schema.d.ts` is generated from `app.openapi()` and diffed in CI; editing it is blocked.
  `src/api/types.ts` derives every type from it, except the FRONTEND-ONLY `ApiErrorBody`. A shape
  the backend under-types is a commented `NARROWED` override in `types.ts`, never a hand-written
  interface. After a backend schema change: `make generate-frontend-types`, then commit the result.
- Loaded data is fresh for 30 s (`api/queryClient.ts`); a refusal is final, so no query retries a 403 or a
  `TooManyPagesError` (the default retry, `shared/refusal.ts::retryUnlessRefused`; ADR-334); a screen following others' work live spreads `LIVE_QUERY`;
  a read sent as POST passes `{ readOnly: true }` (ADR-295, ADR-300).
- **Every request of `api/client.ts` has a limit** (KAN-1719, ADR-NEW-1719): 30 s without a word from the server, longer only for the routes in
  `api/requestLimits.ts` (they wait for a provider, a PDF, the secrets manager, a mail; `test_slow_routes_have_a_request_limit.py`)
  and uploads. Past it `NoAnswerError`: a change may be saved all the same, so it is never called failed (`ui-i18n-refusals.md`).
