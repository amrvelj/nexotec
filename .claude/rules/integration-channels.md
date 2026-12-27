---
paths:
  - "app/integration/adapters/mail_*.py"
  - "app/integration/adapters/messaging_*.py"
  - "app/integration/adapters/google_business_profile.py"
  - "app/integration/api/mail.py"
  - "app/integration/api/google_business_profile.py"
  - "app/integration/models/mail.py"
  - "app/integration/models/google_business_profile.py"
  - "app/integration/schemas/mail.py"
  - "app/integration/schemas/google_business_profile.py"
  - "app/integration/services/mail_*.py"
  - "app/integration/services/messag*.py"
  - "app/integration/services/gbp_*.py"
  - "app/integration/services/send_readiness.py"
  - "app/integration/services/delivery_reports.py"
  - "app/integration/api/messaging_webhooks.py"
  - "alembic/versions/integration/*_kan215_*.py"
  - "alembic/versions/integration/*_kan217_*.py"
  - "alembic/versions/integration/*_kan226_*.py"
  - "tests/integration/test_kan215_*.py"
  - "tests/integration/test_kan217_*.py"
  - "tests/integration/test_kan226_*.py"
  - "tests/integration/test_kan762_*.py"
  - "tests/integration/test_kan763_*.py"
  - "tests/integration/test_kan776_*.py"
  - "tests/integration/test_kan784_*.py"
  - "tests/integration/test_kan787_*.py"
  - "tests/integration/test_kan793_*.py"
  - "tests/integration/test_kan821_*.py"
  - "tests/architecture/test_kan217_delivery_takes_contacts_verdict.py"
  - "tests/architecture/test_notifications_never_reach_the_mail_port.py"
  - "frontend/apps/dms/src/pages/businessProfile/**"
  - "frontend/apps/dms/src/pages/BusinessProfileLinkCallbackPage*"
  - "frontend/apps/dms/src/pages/mail/**"
  - "frontend/apps/dms/src/pages/MailAdministrationPage*"
  - "frontend/apps/dms/src/pages/MailLinkCallbackPage*"
  - "frontend/apps/dms/src/modules/account/pages/AccountMailboxPage*"
  - "app/integration/services/webhook_guard.py"
  - "app/integration/settings.py"
  - "tests/integration/test_kan1137_*.py"
  - "tests/cross_context/test_kan217_*.py"
  - "frontend/apps/dms/src/shared/mailLink.ts"
---
<!-- Maintainer note. ADR-187, ADR-191, ADR-195, ADR-196, ADR-197, ADR-198, ADR-199, ADR-204, ADR-205,
ADR-209; Dealer Administration D-A-28, D-A-32, D-A-41, FR-A-35, FR-A-40–54. Written by KAN-800 (drift
audit 2026-11-23, N2). Last verified against main@e3ef324 (2026-12-21). -->

# Integration: contact mail, messaging, Google Business Profile

The registry, the call log and the sandbox rule are `vehicle-gateway.md`; the send route is Sales'
(`sales-documents.md`). Every provider request here goes through `call_capability`: a call-log row, the breaker.

## Contact mail (KAN-215, ADR-187)
- **Only the dealer's own mailbox, never a Nexotec sender** (A-RULE-9): `resolve_sender` takes the
  author's own connected M365/Google mailbox in the Betrieb, else the Betrieb's shared one, else a
  409 naming both screens (`no_mailbox_connected`, `own_mailbox_in_error`,
  `business_mailbox_in_error`). An author whose own mailbox is in error is told so, never sent from the
  shared one. A message **without a document** or **without a user as author** («automatisch», `author_user_id`
  None, stored NULL) leaves from the shared mailbox only (409 `no_business_mailbox_connected`; KAN-1547, ADR-458). Identities are `SendingIdentity` rows (a second live one of a kind is 409
  `mailbox_already_connected`); the link round trip (`mail_link`) stores only the `state`'s hash.
- The mail providers are **platform-only** connections (Nexotec's app; 422 `mail_provider_platform_only`
  otherwise). An own mailbox's grant is platform's connected account; its refresh token sits in the
  secrets manager under the grant's id. `send_contact_mail` is not public: nothing above integration
  sends without the consent verdict.

## Messaging (KAN-217, ADR-198)
- SMS through the Betrieb's own Twilio, WhatsApp through its own Meta Cloud API account — tenant-only
  connections (422 `messaging_provider_tenant_only`), one per provider per Betrieb, behind
  `MessagingGateway` (`messaging.send`, not public). None enabled → 409 `messaging_not_connected`.
- Each request is metered under the provider's operation name; the call log keeps the provider's error
  **code** only — never the number or the text. **No retry** (a second attempt may send twice); a
  request refusal (bad number, unapproved template) never charges the breaker.

## `deliver_message` — the one door (ADR-204)
- Every contact message, on every channel, leaves through `integration.public.deliver_message`, which
  takes the verdict the caller read from `contact.public.message_recipient` and refuses without it
  (409 `recipient_refused`; `test_kan217_delivery_takes_contacts_verdict.py`), a channel the type is
  not sent on (422 `channel_not_offered`), and WhatsApp without an approved template (409
  `whatsapp_template_not_approved`; free text never sent). It writes **exactly one
  `integration_message_delivery` row per send** on its own session (ADR-047), failure included, and
  never raises after its refusals.
- **An outcome can be unknown** (KAN-1547, ADR-458): a read or write timeout on the request that sends
  (`ProviderNoAnswerError`, raised by the mail and messaging adapters) is status `unknown`,
  `provider_no_answer` — the message may have gone, so nothing sends it again by itself. A connect
  timeout, a 5xx and every other error stay `failed`. Sales' chip reads «Ausgang unbekannt».

## Delivery reports (KAN-217 PR-8; Anto 2026-12-11, Q1 option 2, Q2 option 1; ADR-350)
- The only routes a provider calls (`api/messaging_webhooks.py`, `services/delivery_reports.py`).
  **Twilio**: each SMS names its own `StatusCallback` with a random one-time token in the query string
  (never logged, KAN-829); only its SHA-256 is on the delivery row, cleared at a final report; never
  the Auth Token. **Meta**: one webhook per `meta_whatsapp` connection, its GET challenge against the
  connection's generated `webhook_verify_token`, each POST verified by `X-Hub-Signature-256` with the
  optional `app_secret` slot **before** parsing; a `wamid` matched within that connection only.
  Every refusal is the same bare 404; a body above 64 KiB is 422.
- **Forward only**: sent → delivered → read (WhatsApp only); undelivered only from sent or unknown; a failed
  send never moves. An `unknown` SMS keeps its callback token: Twilio's first report naming the
  connection's account and a well-formed SID gives it that MessageSid and moves it (sent, delivered,
  undelivered); a report naming no SID is refused; an unknown WhatsApp message has no `wamid` and stays unknown. One call-log row per call that names a connection, a refused one within the bound
  below (no number, no text, no `cost_units`); `ScopedIdempotentRoute` keeps an `Idempotency-Key` under the authenticated Betrieb.
- **Refused calls are bounded** (KAN-1137, ADR-355; `services/webhook_guard.py`, per process): 30 refused
  calls from one address on one connection or token in 60 s cut that pair off before any lookup; 300 over
  all its targets cut the address off, except on a target verified in this process (a provider's working
  connection; an unverified one is cut off then — Meta retries, a Twilio report is lost); a connection's refused calls beyond 10 in 60 s write no call-log row; Meta's App Secret is
  kept 300 s per connection, keyed by its `version` and `rotated_at`, one audited resolution.
- `DMS_PUBLIC_API_BASE_URL` (`app/integration/settings.py`; `config.py` is preserved) — unset, no
  report arrives: chips stay «Gesendet», the status page says so (`deliveryReportsUnavailable`);
  WhatsApp without its App Secret is `deliveryReportsNotSetUp`.

## Google Business Profile (KAN-226)
- **One platform-only provider** (`google_business_profile`): Nexotec's own OAuth client is the one
  platform-scope connection; a location's link is a `GbpLocationBinding` row (pending → active /
  error / disconnected), one live per Nexotec location, a Google location bound once across Betriebe.
  Its refresh token is in the secrets manager under a reference derived from the binding id
  (`secret_ref_for`, slot `refresh_token`) — no `integration_secret_ref` row, never in the app database.
- **Disconnect never revokes at Google** (ADR-195 as amended, KAN-774). A refused grant puts the
  binding in `error`; Google refusing Nexotec's client or project is Nexotec's setup (409
  `business_profile_not_configured`, charged). Staff see the cause on the platform status view, each
  bound Betrieb one item naming nothing (ADR-196); «Erneut prüfen» makes one real request (ADR-197).
- **The push is one way and fact-driven** (ADR-199): `platform.location.updated`,
  `…schedule_changed`, `platform.dealership.updated` and `integration.gbp_location_binding.activated`;
  it reads `platform.public.location_channel_facts`, never the payload, and is debounced by the facts'
  hash (`integration_gbp_push_state.source_hash`). A field Nexotec pushed and now holds empty is
  cleared at Google, the address never. A deactivated location is skipped, never marked closed.
- **Where it is shown** (Anto, 2026-11-25, KAN-792 option A): Verwaltung › Integrationen, one card per
  active location (`BusinessProfileSection`) — connect, pick the Google location, status, disconnect;
  never repeated on a location's screen under Standorte.
- **Photos** (KAN-784, ADR-209): the worker only queues; the web service uploads (the object store is
  its disk). Upload only, never deleted at Google.
- **Nightly**: the horizon push (KAN-793) and the drift check, which **reports and never repairs**
  (`gbp_drift`, ADR-205) — the two ruled exceptions in the bulk-catalogue guard (`tests-architecture.md`).
- None of these providers has a sandbox; platform-only ones are hidden from the dealer view
  (`platformOnly`, KAN-787).
