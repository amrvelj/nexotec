---
paths:
  - "frontend/apps/dms/src/**/RequireBetriebsAdmin*"
  - "frontend/apps/dms/src/auth/administrationAccess.ts"
---
<!-- Maintainer note. D-A-45, D-A-46 (Dealer Administration PRD Revision 1.3), FR-A-59, A-RULE-7.
Split out of platform-admin.md by KAN-910 PR-1 (2026-12-05) to keep it within its budget.
Last verified against main@ddd3bda (2026-12-07). -->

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
- **Links into Verwaltung from screens every user reaches** (the status page, the planner, a stock item, the own
  mailbox) lead a user without the flag to that refusal page: what they should see instead is open with Anto
  (KAN-987) — never decide it in code.
