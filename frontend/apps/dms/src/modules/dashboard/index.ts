// The dashboard module's one door (ADR-161, KAN-636): the landing page. No other
// module uses anything of it, so the door exports nothing; the router (App.tsx)
// lazy-loads the page by path so it stays its own chunk. A door never names a
// page and holds re-exports only. architecture/module-boundaries.test.ts
// enforces it.
