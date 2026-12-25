---
paths:
  - "frontend/apps/dms/src/**/RequireBetriebsAdmin*"
  - "frontend/apps/dms/src/auth/administrationAccess.ts"
---
<!-- Maintainer note. D-A-45, D-A-46 (Dealer Administration PRD Revision 1.3), FR-A-59, A-RULE-7.
Split out of platform-admin.md by KAN-910 PR-1 (2026-12-05) to keep it within its budget.
Last verified against main@e3ef324 (2026-12-21). -->

# Who sees Verwaltung

- **Built (KAN-910 PR-1).** The sidebar's
  «Verwaltung» group is shown only to the session holding the **active** Betrieb's Betriebs-Admin flag
  (`isActiveDealershipManager`, never `user.isDealerManager`) or to platform staff
  (`auth/administrationAccess.ts::useMayAdministerBetrieb`); «Nexotec», Nexotec's own screens, only to
  staff. «Never role-hidden» is retired for the navigation: hiding a menu is presentation, the endpoint
  stays the boundary (FR-A-59, A-RULE-7) — a Verwaltung address opened without the flag renders
  `components/RequireBetriebsAdmin.tsx`'s refusal page, never the screen. The status page left
  Verwaltung: `/status`, the account menu's second entry, every user's (`/administration/status`
  redirects). Until KAN-914 PR-1 an `inventory` user, a Standardtexte delegate and a `finance` user keep a
  right at the API with no menu to it — not released to dealers before then (KAN-910 criterion 41).
- **A link into Verwaltung from a screen outside it is rendered only for `useMayAdministerBetrieb`** (KAN-987;
  Anto, 2026-12-15, option B: hide it). The text around it stays. Places: the status page's item buttons
  (a link under `/administration`), the planner (two), the stock item's website card and listing-text suggestion,
  the own mailbox and the mail-link callback, the workshop order's position dialog (two), the configurator's
  notice (KAN-1030) and the «no channel connected» text of Sales' send dialog (two,
  KAN-1331). A new such link follows the same rule, with a render test for each kind of user
  (`BETRIEBS_ADMIN_SESSION` in `test/fakeBackend.ts` is the admin's session; the default session holds no flag).
