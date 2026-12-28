---
paths:
  - "frontend/apps/dms/src/shared/routes/RequireBetriebsAdmin*"
  - "frontend/apps/dms/src/auth/administrationAccess.ts"
  - "frontend/apps/dms/src/modules/admin/pages/administration/**"
  - "frontend/apps/dms/src/modules/admin/components/administration/**"
  - "frontend/apps/dms/src/shared/administrationMenus*"
  - "frontend/apps/dms/src/shared/settingScreens*"
  - "frontend/apps/dms/src/shared/routes/MovedAddress*"
  - "frontend/apps/dms/src/architecture/administration-menu-routes*"
  - "frontend/apps/dms/src/architecture/work-screens-read-no-administration-endpoint*"
  - "tests/cross_context/test_kan914_*.py"
---
<!-- Maintainer note. D-A-42 … D-A-58 (Dealer Administration PRD Revision 1.3), FR-A-56 … FR-A-60, A-RULE-7;
ADR-266. Split out of platform-admin.md by KAN-910 PR-1 (2026-12-05) to keep it within its budget; the menus' layout
came from ui-shell.md with KAN-910 part 3. Last verified against main@5e87174b (2026-12-26). -->

# Verwaltung: who sees it, and how its screens are built

## Who sees it

- **Built (KAN-910 PR-1).** The sidebar's
  «Verwaltung» group is shown only to the session holding the **active** Betrieb's Betriebs-Admin flag
  (`isActiveDealershipManager`, never `user.isDealerManager`) or to platform staff
  (`auth/administrationAccess.ts::useMayAdministerBetrieb`); «Nexotec», Nexotec's own screens, only to
  staff. «Never role-hidden» is retired for the navigation: hiding a menu is presentation, the endpoint
  stays the boundary (FR-A-59, A-RULE-7) — a Verwaltung address opened without the flag renders
  `shared/routes/RequireBetriebsAdmin.tsx`'s refusal page, never the screen; it names the Betrieb's Betriebs-Admins
  (`GET …/betriebs-admins`, any role, names only, matrix row `betriebs_admin_names`, KAN-914). The status page left
  Verwaltung: `/status`, the account menu's second entry, every user's (`/administration/status`
  redirects).
- **The flag `is_dealer_manager` is called «Betriebs-Admin» in DE, FR, IT and EN** (D-A-50, KAN-914): never «Manager»,
  «Geschäftsführung», «direction» or «gerente» (`i18n/theFlagIsBetriebsAdmin.test.ts`). The job title «Geschäftsführer»
  (`userRole.gm`) is another thing. Column, claim and code keep their name.
- **The API follows (KAN-914 part 1; D-A-49, D-A-51, D-A-56; ADR-470).** What only a Verwaltung
  screen shows is read and written by the Betriebs-Admin and staff, by no role: finance and the auditor
  included (the auditor keeps the audit log). A read a work screen makes stays on that work's row or on one
  every role reads (`locations`, `planner_resources`, `parts_master_data`; `contact_entry_settings`: the
  contact groups in use and the address search). A work screen that needs one value of a closed row gets a read
  of its own on its module's row (`…/parts/price-entry`), never the row opened again. Pinned by
  `tests/cross_context/test_kan914_verwaltung_is_the_flags.py` and the SPA's
  `architecture/work-screens-read-no-administration-endpoint.test.ts`.
- **A link into Verwaltung from a screen outside it is rendered only for `useMayAdministerBetrieb`** (KAN-987;
  Anto, 2026-12-15, option B: hide it). The text around it stays. Places: the status page's item buttons
  (a link under `/administration`), the planner (two), the stock item's website card and listing-text suggestion,
  the own mailbox and the mail-link callback, the workshop order's position dialog (two), the configurator's
  notice (KAN-1030) and the «no channel connected» text of Sales' send dialog (two,
  KAN-1331). A new such link follows the same rule, with a render test for each kind of user
  (`BETRIEBS_ADMIN_SESSION` in `test/fakeBackend.ts` is the admin's session; the default session holds no flag).

## Its menus and addresses (KAN-910, FR-A-56 … FR-A-60)

- **One table, `shared/administrationMenus.ts`, names every menu, tab and section** — for the sidebar, its entitlement
  filter, the pages and their tests: Betrieb · Verkauf · Werkstatt · Erweitert. Five menus at most; a sixth is a
  change of the specification first. A new setting's screen is a tab or a section of «Erweitert», never an entry.
- **A page whose module the active Betrieb does not have goes to the dashboard**, as the module's own pages do (KAN-1655;
  `shared/useWayOutWithoutModule.ts`): after a switch, from a bookmark, each tab and section that names a module; with a
  customer's Betrieb open, to that Betrieb's first page. Nothing is decided while the session, or its modules, are read.
- **A menu with tabs is one layout route** (`modules/admin/pages/administration/AdministrationMenuLayout.tsx`, ADR-266): it owns the
  one title, the subtitle and the breadcrumb group › menu › tab; each tab is a page with its own address, shown through
  the kit's `LinkTabs` — a `<nav>` of links, the open one `aria-current="page"`, never `role="tab"` (`DetailTabs` stays
  the bar that switches a panel; one look, `detail/tabStyles`); one tab alone is a section heading, no bar.
- **«Erweitert»** (D-A-43) is an overview of cards under four headings (`AdvancedPage.tsx`, drawn by the kit's
  `SectionCards`; `PageAnchors`, `HintLine` and `BackLink` beside it: ADR-486), what is set up once; a
  section is a page of its own under `AdvancedSectionLayout.tsx` («← Erweitert», title, subtitle, breadcrumb). A card's
  «Offen» is derived (`useAdvancedOverview.ts`): the setup checklist's and the status page's items whose link leads to
  that section — nothing is set by hand, and a section neither source knows never says it. Until activation
  «Einrichtung» is the wide first card with its progress and the button.
- **A screen inside a menu carries no page title and no `useSetBreadcrumb`** (a page beneath a tab sets its own) and
  reads the Betrieb from `shared/useAdministeredDealership`.
- **«Nexotec» is built the same way** (`NEXOTEC_MENUS`, `NEXOTEC_ENTRIES`): Betriebe · Plattform-Benutzer · Anbieter ·
  Inhalte · Nexotec-Status; the first and the fourth hold tabs under the same layout, the others are one page with its
  own title and the breadcrumb «Nexotec» › menu. Its routes stand outside the guard. A tab with `staffOnly` is in no one
  else's tab bar: every user reads Referenzdaten (KAN-471), a dealer user sees that tab alone.
- One sidebar entry per menu, no sub-entries; in Verwaltung the group is in its `accessibleName`.
- ⌘K finds these screens by name from the same table (`ui-shell-search.md`).
- **An address is a contract.** One a screen had before redirects for good, with query and anchor (`MovedAddress`);
  notifications, checklist and status links name the new one: `tests/test_backend_links_open_a_screen.py` fails on a
  backend's `/administration/…` string that no route serves or that only redirects, `architecture/administration-menu-routes.test.ts` on an old
  address in the SPA.
