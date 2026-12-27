---
paths:
  - "app/platform/administration/**"
  - "app/platform/daily_jobs.py"
  - "app/platform/organisation/services/group_read_dealerships.py"
  - "app/platform/identity/*/onboarding.py"
  - "app/platform/identity/*/legal*.py"
  - "app/core/setup_checklist.py"
  - "app/core/status.py"
  - "app/status_registry.py"
  - "tests/platform/test_kan214_*.py"
  - "tests/platform/test_kan223_status_page.py"
  - "tests/platform/test_kan225_publishing_profile.py"
  - "tests/platform/test_kan716_*.py"
  - "tests/platform/test_data_export.py"
  - "tests/platform/test_offboarding.py"
  - "tests/platform/test_platform_onboarding.py"
  - "tests/cross_context/test_kan218_*.py"
  - "tests/cross_context/test_data_export_completeness.py"
  - "tests/platform/test_configuration_copy.py"
  - "tests/setup_checklist_support.py"
  - "tests/data_export_support.py"
  - "frontend/apps/dms/src/modules/admin/pages/OnboardingPage*"
  - "frontend/apps/dms/src/modules/admin/pages/Setup*"
  - "frontend/apps/dms/src/modules/admin/pages/PublishingPage*"
  - "frontend/apps/dms/src/modules/admin/pages/DataExportPage*"
  - "frontend/apps/dms/src/modules/admin/pages/PlatformOffboardingPage*"
  - "frontend/apps/dms/src/modules/admin/pages/LegalAcceptancePage.tsx"
  - "frontend/apps/dms/src/modules/admin/pages/PlatformLegalDocumentsPage*"
  - "frontend/apps/dms/src/modules/admin/pages/StatusPage*"
  - "frontend/apps/dms/src/modules/admin/pages/PlatformStatusPage*"
  - "frontend/apps/dms/src/shared/useStatusPage.ts"
  - "frontend/apps/dms/src/modules/admin/components/business/CopyConfigurationSection*"
  - "frontend/apps/dms/src/modules/admin/components/publishing/**"
  - "frontend/apps/dms/src/modules/admin/components/dataExport/**"
  - "frontend/apps/dms/src/modules/admin/components/setup/**"
  - "tests/platform/test_kan962_*.py"
  - "tests/test_seed_test_betrieb_reset.py"
  - "tests/architecture/test_test_dealership_archive_has_one_caller.py"
  - "frontend/apps/dms/src/shared/routes/LegalAcceptancePrompt.tsx"
  - "frontend/apps/dms/src/shared/routes/activationGate*"
---
<!-- Maintainer note. Dealer Administration D-A-01, D-A-06, D-A-21, D-A-34, D-A-38; ADR-156, ADR-165,
ADR-174, ADR-175, ADR-180. Split out of platform-admin.md (and the status page out of
platform-notifications.md) by KAN-751, 2026-11-18, for platform's `administration` sub-package
(ADR-163) plus onboarding and the legal documents. Last verified against main@e3ef324 (2026-12-21). -->

# A Betrieb's lifecycle: onboarding, activation, copy, export, offboarding, status

- **Onboarding (D-A-06) — built (KAN-210):** staff enter group, legal entity (UID unique),
  entitlements and one manager; **the wizard enters no VAT rate, no bank details and nothing derived from the UID**, and the
  shipped defaults stay. Staff enter them afterwards in the Betrieb's own Verwaltung (D-A-47, D-A-52; KAN-914, `platform-commissioning.md`).
  `POST /v1/platform/onboarding` (`identity/services/onboarding.py`; staff with a factor) runs the
  create services with `commit=False` in one transaction — group, `create_dealership` (seat
  location, number ranges, settings), entitlements, the first manager invited, one
  `platform.dealership.onboarded` row — 409 `uid_already_onboarded`; texts, template and MFA-on
  come from the platform defaults. Screen: `/platform/dealerships/onboarding` (five steps).
  `POST /v1/dealerships` is deprecated in OpenAPI.
- **Activation gate (D-A-21) — built (KAN-214):** `pending_onboarding` until every item of the
  derived checklist (`administration/services/setup_checklist.py`, no stored ticks) that activation
  waits for is done — only what a document needs: `vat_and_rounding`, `bank_account`, `number_ranges`,
  `labour_rates` (with Aftersales; ADR-380 (10), KAN-1267, `requiredForActivation`) — and the manager
  accepted the current ToS and DPA (D-A-34). Each item's text says what to do and why (KAN-1336). Every other item
  (logo, opening hours, users, article groups, the planner's people and workplaces, the settings-store items) is a reminder: «Kann warten» on the checklist, listed with its link
  above «Betrieb aktivieren» and after activation; `POST /v1/dealerships/{id}/activation`
  freezes the ranges, sets `active` + `activated_at` and publishes `platform.dealership.activated`.
  Until then `session_guard` 404s every non-administration route. After activation a missing item
  blocks at most its own action (`platform.public.require_setup_item_for`) — an item may block
  nothing (a setting item whose declaration names no action) — and the nightly job raises
  `administration.checklist_item_regressed`, whose body names the blocked action
  (`notifications.events.checklistItemRegressed.blockedSentence.<code>`, KAN-830) — never for a Betrieb the migration set active
  (`activated_at` null). Production never asks for or activates on a draft (< 1.0) ToS/DPA.
  An acceptance names the manager, or instead a `system_reason`: KAN-345's system path into
  `accept_legal_document`, taken by the test Betrieb's seed alone, refused in production (KAN-962 D4).
- **Reset of Nexotec's test Betrieb (KAN-962 PR-7, D1 = A):** its manager asks
  (`POST /v1/platform/test-dealership/reset`, `test_dealership_reset`, one open per Betrieb; 403 to
  anyone else and in production); the seed's next run archives it (`dealership_reset.py`: offboarded,
  users deactivated, addresses and UID released, renamed «(archiviert, Datum)», nothing deleted;
  KAN-345's system path, the seed its one caller) and makes a new one. `archived_test_dealerships_hidden()`
  keeps archived ones out of staff lists.
- **Publishing profile — built (KAN-225):** `administration/services/publishing_profile.py`,
  `/administration/sales/publishing`; the public stock projection is `reporting`'s (ADR-174, ADR-175).
  The whole profile, lead routing included, is the Betriebs-Admin's and staff's (D-A-49, KAN-914).
- **Copy configuration from a sister Betrieb** (D-A-01, FR-A-01; ADR-156) — built (KAN-220): a
  manager of both Betriebe copies a chosen subset once (`POST /v1/dealerships/{id}/copy-configuration`:
  standard texts, the template's header notes, number-range patterns, contact groups, settings
  (KAN-805: the source's own values, `platform-settings.md`), what each role may read (KAN-872: the source's stored
  cells), labour-rate categories (KAN-832, names only), and a context's own subset through
  `app/core/configuration_copy.py` — registered at `app/configuration_copy_registry.py`, run on
  the copier's own session (rule 12) **after** platform's subsets have committed, told what arrived
  (KAN-863, ADR-241: categories created, settings written), today Aftersales' `service_catalogue`
  (KAN-818, `aftersales.md`); a dry run lists exactly what the commit does — the copier predicts a
  package blocked only by what arrives; the summary row comes last, naming a failed copier's subset), each row through its own write path, audited as one
  `configuration_copied` row on the target — never inheritance, no link to the source.

## Data export and offboarding (KAN-218)
- The manager's export is a job (`export_job`; the web writes the ZIP), downloadable 7 days via
  the authenticated GET (no signed URL until the S3-compatible bucket, KAN-874; KAN-402 is a persistent disk).
- Staff offboard (`POST /v1/platform/dealerships/{id}/offboard`) only after an acknowledged export
  newer than the last write and than its id floor (KAN-716, `test_kan716_*`); the Betrieb's
  principals then get 404 (`session_guard.py`).
  Archive exports: staff only, with a reason. It then leaves every group read
  (`group_read_dealerships.py`, `group_labels.py`; Q2 A).
- `platform.dealership.offboarded` (Q3 A): Stock withdraws live listings (empty feed first,
  `listing_withdrawal.py`), stating `inventory.dealership_listings.withdrawn`; Integration
  disables and revokes every connection, the `marketplace_publish` ones only on it.
- **No automatic deletion** (Anto, 2026-11-14): past `retention_until` (offboarding + 10 years)
  reconciliation reports it nightly (`dealership.archive_due_for_manual_deletion`); staff delete it.

## Status page (D-A-38) — built (KAN-223)
`GET /v1/dealerships/{id}/status`, derived on read (`administration/services/status_page.py`;
every role reads, 404 cross-tenant): number ranges (warning 90 %, blocked 100 %: an item each; the healthy ones
one ok item, `number_range.healthy`, ADR-444), Nexotec's
`platform_status_incident` (staff, `/platform/status`) and contributions through
`app/core/status.py`, registered in `app/status_registry.py` (integration's connections; Google
Business Profile, KAN-776: one item for a Betrieb with a live binding, blocked while Nexotec's client
is interrupted — no client, breaker open, or a client/project refusal as its latest call — no link,
no cause, its own notification `administration.business_profile_interrupted` («nothing to do on your
side»); staff read the cause on `/platform/status` (`GET /v1/integrations/business-profile/client-status`) and
«Erneut prüfen» (`POST …/client-status/check`, one real Google call, staff with a factor) clears it once
Google answers for a location; each call-log row is read exactly as the adapter's `_raise_for_status` maps
it (KAN-782): `invalid_client` at any status or a project reason on a 401/403 raises it, a success or a
400/404/422 for the request clears it, anything else — a timeout, 5xx, quota, refused grant or token-refresh
row — neither raises nor clears it; drift, KAN-226/ADR-205: one item per checked binding, warning on drift or
a failed read; photos, KAN-784/ADR-209: a warning per location whose photo upload was
dead-lettered (→ Integrationen) or whose images Google refused (→ Veröffentlichung)). The daily
`platform.status_page.notifications` raises `administration.status_item_degraded` once per
degradation (`status_item_state`, under a per-Betrieb advisory lock): a warning the source really
announced is exempt, the move to blocked never; an unavailable source keeps its rows, its own
blocked item announced once (ADR-180).
