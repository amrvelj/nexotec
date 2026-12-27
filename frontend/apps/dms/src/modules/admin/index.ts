// The administration module's one door (ADR-161, KAN-636): Dealer Administration
// («Verwaltung»), its users, the integrations and Nexotec's own screens
// («Nexotec»). No other module uses anything of it today, so the door exports
// nothing: the router (App.tsx) lazy-loads the pages by path so each stays its
// own chunk, and tests may reach in to render what they test. What another
// module comes to need is exported here, never imported from a file inside.
// The menu table, the administered Betrieb's hook and the route guard, which
// the shell reads too, are in src/shared/. A door never names a page and holds
// re-exports only. architecture/module-boundaries.test.ts enforces it.
