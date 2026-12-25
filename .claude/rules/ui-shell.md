---
paths:
  - "frontend/packages/ui-kit/src/shell/**"
  - "frontend/apps/dms/src/App.tsx"
  - "frontend/apps/dms/src/main.tsx"
  - "frontend/apps/dms/src/layout/**"
  - "frontend/apps/dms/src/pages/workshop/**"
  - "frontend/apps/dms/src/pages/administration/**"
  - "frontend/apps/dms/src/shared/administrationMenus*"
  - "frontend/apps/dms/src/shared/useAdministeredDealership*"
  - "frontend/apps/dms/src/shared/PhoneStart*"
  - "frontend/apps/dms/src/shared/documentTitle*"
  - "frontend/apps/dms/src/config/**"
  - "frontend/apps/dms/src/pages/Dashboard*"
  - "frontend/apps/dms/src/pages/Legal*"
  - "frontend/apps/dms/src/pages/legal/**"
  - "frontend/apps/dms/src/pages/DetailBreadcrumb*"
  - "frontend/apps/dms/src/architecture/lazy-routes*"
  - "frontend/apps/dms/src/architecture/chunk-groups*"
  - "frontend/apps/dms/chunkGroups.ts"
  - "frontend/apps/dms/vite.config.ts"
  - "frontend/apps/dms/src/shared/sessionDuties*"
  - "frontend/apps/dms/src/modules/aftersales/pages/Workshop*"
  - "frontend/apps/dms/src/modules/aftersales/phone/**"
  - "frontend/packages/ui-kit/src/components/PrimaryActionButton*"
  - "frontend/apps/dms/src/architecture/admin-list-primary-answers-n*"
  - "frontend/apps/dms/src/architecture/edit-shortcut-marks*"
  - "frontend/apps/dms/src/shared/createRequest*"
---
<!-- Maintainer note. UI/UX Specification (Application Shell), FR-UI-07, ADR-084, ADR-108, ADR-245, ADR-280, ADR-299. Split out
of ui.md by KAN-615 (2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# The application shell

- **The dashboard is the landing page and the breadcrumb's root** (FR-UI-07): the shell passes
  `topbar.breadcrumbRoot` (`shell.nav.dashboard`, `/`) and its router `Link`; the kit's `Topbar`
  puts it first on every screen as a link — drawn as the dashboard icon alone, the label its
  accessible name and tooltip — and names the dashboard once on the dashboard itself. A page's own
  segments: `ui-detail.md`. Account chrome lives only in the sidebar footer; the top bar carries
  the breadcrumb, search and, at its right end, the kit's `actions` slot — the DMS puts «+ Neu» there
  and nothing else (ADR-380 (1), ADR-393, KAN-1259).
- **«+ Neu»** (`layout/NewMenu.tsx`, KAN-1259): Mantine's menu with three groups — Verkauf (Offerte,
  Eintausch bewerten), Fahrzeuge und Kontakte (Lagerfahrzeug, Kontakt; «Kunden» is «Kontakte», ADR-210),
  Arbeit (Werkstattauftrag; «Aufgabe» joins when a task module exists). A choice is left out without its
  write row (`useCanWrite`) or its module, a group without a choice too, the button when none is left.
  Each opens its list's own flow: a create route, or the list with `CREATE_REQUEST_STATE`, which the list's
  button answers once (`shared/createRequest.ts::useOpenOnCreateRequest`; on Stock the header's only).
  «N» stays the screen's own primary action (KAN-946).
- **Collapsible sidebar groups** (KAN-910 PR-1, ADR-265; D-A-42 … D-A-46): only «Verwaltung» and
  «Nexotec» collapse (`NavGroupConfig` with `collapsible: true`, `id`, `icon`, `open`, `onOpenChange`; the
  word `collapsed` stays the narrow sidebar's). The app owns the state (`layout/useNavGroupsOpen.ts`):
  closed at mount, open on arrival inside, closed on leaving, closable by hand while inside — in memory,
  never stored. Wide, the heading is a `<button aria-expanded aria-controls>` sticking to the foot of the
  navigation area and to its top once scrolled past (the scroll area's ends are spacer blocks, never padding);
  opening a group, or arriving inside it, scrolls as far as the `aria-current` entry; closed entries are `hidden`. Narrow, a group is one icon opening a flyout of links.
  «Verwaltung» is the active Betrieb's Betriebs-Admin's and staff's, «Nexotec» staff's (who sees which:
  `platform-admin-access.md`); hiding a menu is presentation, never a permission.
- **The account menu takes the app's entries** (`SidebarProps.accountEntries`, a link `href` or an
  action `onSelect`, ADR-383): «Mein Konto», then «Status» (`/status`, every user's), then «Alle Grid-Layouts
  zurücksetzen» (KAN-946; spec «Global reset»): a confirmation, then `DELETE /v1/me/grid-layouts` (every
  `grid:*` scope; saved views stay) and `hooks/usePersistedPreference.resetPersistedScopes` puts each open
  grid back to its default without a reload. **Its state marker sits on the account card**
  (`accountIndicator`: tone, count, label; KAN-223, moved by KAN-910): the status page's dot and count
  at the right of the user card, a dot on the avatar when collapsed, the label the account button's
  description and a polite live region (`aria-live`, not a second `role="status"`) — the Betriebs-Admin's only — because the top bar stays breadcrumb, search and «+ Neu».
- **Global shortcuts** (KAN-946; UI/UX Spec § Keyboard): the kit's `shell/shortcuts.ts` answers `[` (sidebar), `/` (the
  screen's search), `N` (the screen's «Neu …»), `E` (the focused row's row-menu action marked `shortcut: "edit"`, else
  the record header's overflow's) and `?` (`ShortcutSheet`, texts `shell.shortcuts.*`); none while typing or with a
  modifier held, and only `[` while a dialog or menu is open. Targets carry `data-shortcut`: the ActionBar's search, and
  `PrimaryActionButton` on a list page's New button only (Anto 2026-12-15, option 1;
  `architecture/admin-list-primary-answers-n.test.ts`; `edit-shortcut-marks.test.ts`) — a detail header's filled
  action is not marked: a single key never fires a business step. `⌘K` is the global search's.
- A module's sidebar entry follows the entitlement and the session's `readableModules`; a closed screen says so
  (KAN-872, `platform-read-access.md`).
- **Global search (⌘K) covers every kind** (KAN-922, ADR-255): `layout/DmsShell.tsx::buildGlobalSearch` asks
  each context's own list read in parallel — contacts, `/vehicle-mdm/search`, and, where the session reads the module,
  `/inventory/stock-items`, `/sales/deals`, `/valuations` — one group per kind, each item opening its record. For
  those three a 403 or 404 (closed since) drops the group; any other failure, and any
  failure of contacts or vehicles, fails the search. No search endpoint or
  projection joins contexts; a new kind is one more branch there. Stock's search, own and group view (KAN-941: a sister's car
  by its vehicle record; a sister's pipeline car stays private), finds a whole VIN (KAN-1263), a Stammnummer (as `683.535.588` too) and a
  Kontrollschild through `vehicle.public.search_targets` (ids only); naming a plate's car
  is a plain read in the caller's group (ADR-361).
  A valuation is found by its car's make or model too.
- **ADR-084 — one environment-notice slot.** `AppShell`'s optional `notice` strip (ui-kit
  `shell/EnvironmentNotice.tsx`, between the top bar and the content, `role="status"`, no dismiss)
  is the only place for a persistent deployment-level notice — D-A-05's support-access banner
  (`shared/supportSession/`, KAN-221) uses it with its one `action`, stacked above the deployment
  notice, never a second banner. A build-time setting switches it on
  (`VITE_OUTBOX_WORKER_ABSENT=true` in `render.yaml`, `src/config/deployment.ts`), never the
  environment's name; its text is an i18n key in all four bundles.
- **Every screen but the sign-in loads on demand:** a new route's page goes into `App.tsx` through
  `lazyPage(() => import('./pages/X'), 'X')` — a module's page `import('./modules/<module>/pages/X')`
  (ADR-161) — never a static import. `LoginPage`, `ProtectedRoute`,
  `RequireEntitlement`, `RequireModuleRead`, `RequireBetriebsAdmin`, `MovedAddress`, `AuthProvider`, `DmsShell`, `PhoneLayout`, `PhoneStart` and `RouteSuspense` stay eager, and
  `src/architecture/lazy-routes.test.ts` checks that none of them but the two phone ones (not yet in its
  `EAGER_MODULES`), nor `App.tsx` beyond
  `LoginPage`, imports a page statically. `RouteSuspense` shows the loading state on a hard load
  and a translated reload screen when a chunk cannot be fetched (a tab older than the deploy). On
  in-app navigation the previous screen stays up until the next chunk arrives — never blank, no
  loader (React Router 7's `startTransition`; no render test pins it).
- **The production build groups the start-up code by kind** (KAN-991, ADR-280): `react`, `icons`, `vendor`,
  `shared`, no language (KAN-992) (`chunkGroups.ts`, pinned by `src/architecture/chunk-groups.test.ts`); `experimental.chunkImportMap`
  stays off — an edited start-up file renames the files importing it (`vite.config.ts`, KAN-1020, ADR-299).
- **The technician's phone is the one exception to the 1280 × 720 minimum** (Anto, 2026-11-30; KAN-814 part 4b):
  `/workshop…` renders under the kit's `PhoneShell` (ADR-245; header with back and menu, one column ≤ 560 px, neutral —
  purple stays for actions; the same notice slot), signed in like every screen, without the sidebar
  (`layout/PhoneLayout.tsx`). Every shell does the session's duties of `shared/sessionDuties.tsx` (the UI language,
  push bound to the session, the notice slot: support banner and deployment notice). On a
  phone-width screen (`shared/PhoneStart.tsx`, `(max-width: 767px)`) the start page opens `/workshop` for a session
  that may write `workshop_clock` in a Betrieb with Aftersales — by capability and width, never a role table; nothing
  else redirects, and no menu entry leads there.
- **A Verwaltung menu is one layout route with link tabs** (ADR-266; Dealer Administration, revision 1.3;
  KAN-963, KAN-910 PR-2): `shared/administrationMenus.ts` names the menus (five at most, FR-A-60), their
  tabs and a tab's module, for the sidebar, its entitlement filter and the page.
  `pages/administration/AdministrationMenuLayout.tsx` owns the one title, the subtitle and the breadcrumb
  group › menu › tab; each tab is a page with its own address, shown through the kit's `LinkTabs` — a
  `<nav>` of links, the open one `aria-current="page"`, never `role="tab"` (`DetailTabs` stays the bar
  that switches a panel; one look, `detail/tabStyles`); one tab alone is a section heading, no bar.
  A tab's page carries no page title and no `useSetBreadcrumb` (a page beneath a tab sets its own); every
  Verwaltung screen reads the Betrieb from `shared/useAdministeredDealership`. One sidebar entry per menu,
  no sub-entries, the group in its `accessibleName`; an address a screen had before redirects for good
  (`MovedAddress`). `architecture/administration-menu-routes.test.ts` reads `App.tsx` for all of it.
- **A module area with several screens** (KAN-963, «Teile», decision 185) is a layout route too
  (`modules/parts/pages/PartsLayout.tsx`): the tab bar first, each tab's page carrying its own title
  (as T2 draws it), a tab appearing when its screen ships; an entity page (T3) sits outside the layout.
- **Public legal pages** (ADR-108): `/legal/terms` and `/legal/privacy` are, with the sign-in
  screens and a contact's secure document link (`/d`, KAN-217, `platform-documents.md`), the only
  routes reachable without a session — lazy routes outside the signed-in layout, text
  from `legal.*` in all four bundles, `?lang=` picks the language. The sign-in screens link them
  below the card; signed in, they sit at the foot of the sidebar's account menu
  (`Sidebar.footerLinks`, labels from the app, new tab). Every section is a marked draft until
  counsel reviews it (A-5) — **never remove the draft banner by hand**.
- **The browser tab names the screen and «Nexotec»** (KAN-924): `shared/documentTitle.ts`
  (`shell.documentTitle`, «Lagerbestand · Nexotec») is the one formatter. `AppShell` and `PhoneShell`
  take it as `documentTitle` (the kit ships no string) and title the tab with the breadcrumb's last
  segment — so a page's breadcrumb names it as its heading does; the sign-in screens (`AuthScreen`)
  and the legal pages call `useDocumentTitle`. `index.html` says «Nexotec» until the app paints.
