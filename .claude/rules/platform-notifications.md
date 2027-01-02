---
paths:
  - "app/platform/identity/api/notifications.py"
  - "app/platform/reference/api/ui_translations.py"
  - "app/platform/identity/api/user_preferences.py"
  - "app/platform/identity/services/notification*.py"
  - "app/platform/identity/services/push_subscriptions.py"
  - "app/platform/reference/services/web_push.py"
  - "app/platform/identity/services/security_*.py"
  - "app/platform/reference/services/ui_translation.py"
  - "app/platform/identity/services/user_preference.py"
  - "app/platform/identity/models/notification.py"
  - "app/platform/reference/models/ui_translation.py"
  - "app/platform/identity/models/user_preference.py"
  - "app/platform/consumers.py"
  - "app/platform/daily_jobs.py"
  - "app/platform/identity/schemas/notification.py"
  - "app/platform/reference/schemas/ui_translation.py"
  - "app/platform/identity/schemas/user_preference.py"
  - "frontend/apps/dms/src/layout/DmsShell.tsx"
  - "tests/**/test_*notification*.py"
  - "tests/platform/test_platform_ui_translations.py"
  - "tests/platform/test_user_preference.py"
  - "tests/architecture/test_notif*.py"
  - "tests/architecture/test_notify_*.py"
  - "scripts/import_ui_translation_bundles.py"
  - "frontend/apps/dms/src/modules/account/pages/Notifications*"
  - "frontend/apps/dms/src/modules/account/components/NotificationInbox*"
  - "frontend/apps/dms/src/shared/useNotifications.ts"
  - "frontend/apps/dms/src/shared/webPush.ts"
  - "frontend/apps/dms/public/sw.js"
  - "tests/test_spa_file_response.py"
  - "frontend/apps/dms/src/modules/admin/pages/TranslationsPage*"
  - "frontend/apps/dms/src/modules/admin/components/translations/**"
  - "frontend/apps/dms/src/i18n/runtimeTranslations*"
---
<!-- Maintainer note (stripped before Claude sees it). Summarises the Dealer Administration PRD's
notifications (D-A-40, FR-AU-26) and UI translations (FR-A-30…32), ADR-047. Cut from platform.md by
KAN-614 (2026-11-10); the status page moved to platform-administration.md (KAN-751). Last verified against main@e3ef324 (2026-12-21). -->

# Notifications and UI translations

## Notifications (D-A-40) — built
- Staff notifications are **in-app and push only, never e-mail** (no notification module reaches the
  mailer: `test_notifications_never_reach_the_mail_port.py`); the user decides everything; the
  `security` family is always immediate and cannot be switched off. No preference row means
  immediate, in-app and push; `in_app` cannot be switched off while a family delivers (422
  `in_app_is_the_record`).
- `notification_event` is the catalogue: the code declaration (`services/notification_catalogue.py`)
  **and** a platform migration inserting its rows, in the PR that raises them
  (`tests/platform/test_migrated_notification_catalogue.py` keeps the two equal). `notification` is the
  inbox and the record, kept 90 days.
- `platform.public.notify(db, code, user_id=…, subject=…)` runs in the caller's transaction; per
  the user's family preference it writes nothing (`off`), delivers at once and publishes
  `platform.notification.delivered` (`immediate`), or holds the row for the daily digest, which
  publishes `platform.notification_digest.released`. An unknown code raises; every call site names
  a literal registered code (`test_notify_call_sites_use_registered_codes.py`).
- **`notify` is platform-internal today** (every caller is platform's own: the security family, and
  the `administration` family — `administration.integration_expiring` (KAN-222: platform's consumer
  of integration's `integration.connection.expiry_approaching` fact raises it for each active
  manager of the Betrieb; integration sends no e-mail and never calls `notify`),
  `administration.checklist_item_regressed` (KAN-214), `administration.status_item_degraded`
  (KAN-223, `platform-administration.md`) and `administration.business_profile_interrupted`
  (KAN-776: the status job raises it for the item that names it, `StatusItem.notification_event`) and
  `administration.stock_ageing` (KAN-926: `…_on_stock_ageing` of `inventory.stock_item.ageing_threshold_crossed`, each active manager)), and
  the `assignment` family's first event, `assignment.workshop_job_stopped` (KAN-861, ruling 48:
  platform's consumer `platform.assignment_notification_on_workshop_job_stopped` of Aftersales'
  `aftersales.service_order_job.stopped` tells each person named in `people` who still works in the
  Betrieb, once, linking to the phone's job screen `/workshop/jobs/{jobId}` (KAN-814 part 4b; so do the position-done and clock-corrected ones)), `assignment.workshop_bookings_released` (KAN-866:
  `…_on_bookings_released` tells the order's advisor of a decline, delete or stop, body per `cause`),
  `assignment.workshop_position_done` (KAN-814 part 2a, decision 56: `…_on_workshop_position_done` of
  `aftersales.service_order_position.done` tells each person in `people` but the one who marked it, under the
  same rules) and `assignment.workshop_clock_corrected` (KAN-814 part 3b, decision 81: `…_on_workshop_clock_corrected`
  of `aftersales.service_order_clock.corrected` tells the clock's person when somebody else corrected it),
  `assignment.workshop_quality_check_failed` (KAN-815, decision 58: `…_on_quality_check_failed` of
  `aftersales.service_order_quality_check.failed` tells each person in `people` but the checker (`checkedBy`; a «Selbstkontrolle», KAN-1125), with the note cut to 64, linking
  to the job of his latest clock on the phone, `jobs`), and KAN-1005's `assignment.workshop_position_done_for` (the done consumer, when
  `recordedBy` is not him) and `assignment.workshop_clock_added` (`…_on_workshop_clock_added`), and KAN-1873's five of an absence
  (`handle_absence_message` of `worktime.absence.*`: `assignment.absence_requested`/`_reported` to
  `list_superiors_of`, `_approved`/`_refused`/`_changed` to the person, never for their own act, body per
  `occasion`; **no text and no parameter names the category**, Z-RULE-4), and KAN-1876's `assignment.worktime_corrected`
  (`…_on_worktime_corrected` of `worktime.day.corrected`: the person, linking to `/time`). From
  another context `notify` would write
  platform's tables in that context's transaction (rule 12, ADR-047): **ADR-172 is the design** — the
  context states its own outbox fact and platform's consumer raises the notification on its own
  session; `test_adr_047_no_shared_transaction.py` refuses an unclassified cross-context `notify` by
  name.
- `digest` holds rows until the daily `platform.notifications.digest`, which publishes one release
  per user filed under no Betrieb (a digest may span sister Betriebe).
- The security family hangs on `auth_events.record` (`services/security_alerts.py`): new-device
  login, factor enrolled or removed, recovery code used, lockout, password reset or replaced, a
  session ended by someone else, connected account linked (KAN-215's mailbox link, KAN-799) or revoked, and staff recovery (the action as a
  closed code, never the reason). Impersonation start and end (`security.impersonation_started`/`_ended`) are raised by
  `services/support_sessions.py` to the supported user (KAN-221 PR-4).
- **Web Push is a port with no working adapter**: no VAPID key is configured — its home is
  `app/core/config.py`, a preserved file, so adding it is Anto's decision — so
  `GET /v1/me/push/config` says unavailable and nothing is pushed. Pushes carry title + link only,
  and only to a **live** session's subscriptions; a revoked session's subscription is deleted.
  Whether the subscription keys may be stored (`EncryptedString`) is open with Anto — CLAUDE.md
  names the TOTP seed as the only secret.

## UI strings at runtime (FR-A-30…32) — built
- `ui_translation`: namespace = a bundle's top-level object, key = the dotted path below it,
  language, `value`, `seed_value`, `source` (`bundle_seed` / `platform`), version;
  `reference/services/ui_translation.py` is its one writer. `scripts/import_ui_translation_bundles.py` seeds
  `bundle_seed` rows from the bundles (dry run by default; a script, not a migration — the bundles
  live in the frontend tree and keep changing).
- **Only `platform` values are served:** `GET /v1/i18n/{language}` is unauthenticated (the sign-in
  page needs it), answers with `ETag` = the one global revision and `Cache-Control: public,
  no-cache`; a seed row is never served, so a later bundle change is never shadowed by its seeded
  copy. A published value must keep the seed's placeholders (422
  `ui_translation_placeholders_changed`). Writes are `require_write("ui_translations")`, If-Match,
  audited, tenant null. Dealers never override UI strings.
- `POST /v1/i18n/missing-translations` logs keys that rendered the marker (a session, ≤ 50 keys,
  the log capped at 5000 rows).
- The screen is `/platform/content/translations`; its sources (`modules/admin/components/translations/translationSources.ts`)
  are `ui`, `standardTexts` and `aiPrompts` (KAN-227's seeds, `integration-ai.md`), each a panel on
  the shared `FourLanguageEditor`. The SPA side is `ui-i18n-runtime.md`.
