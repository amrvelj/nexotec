---
paths:
  - "frontend/apps/dms/src/shared/apiRefusal*"
  - "frontend/apps/dms/src/shared/notARefusalReasons.json"
  - "frontend/apps/dms/src/i18n/locales/*/apiRefusal*"
  - "frontend/apps/dms/src/shared/useInlineEditRefusal.ts"
  - "frontend/apps/dms/src/test/screens/inlineEditRefusal*"
  - "frontend/apps/dms/src/shared/partyAllocationRefusal.ts"
  - "frontend/apps/dms/src/shared/refusal*"
  - "frontend/apps/dms/src/architecture/no-api-error-message-render*"
  - "tests/test_frontend_knows_backend_refusals.py"
  - "tests/refusal_reason_value*"
  - "tests/test_refusal_reason_value_sites.py"
---
<!-- Maintainer note. Anto's ruling on KAN-398; KAN-679, KAN-732, KAN-796, KAN-801. Split out of ui-i18n.md by
KAN-1164/KAN-1275 (2026-12-21): a locale file of another namespace does not need it. Last verified against main@e3ef324 (2026-12-21). -->

# Refusals in the UI language

- **An API refusal is shown in the UI language** (Anto, KAN-398), never `err.message` (the API's
  English, for logs). The one helper is `shared/apiRefusal.ts::apiRefusalText(t, err,
  fallbackKey)`: a request without an answer (below); a body-less response is `common.requestFailed`; then a stale If-Match 409; a known
  `details.reason` (`REASON_KEYS` — `apiRefusal.test.ts` and its backend twin
  `tests/test_frontend_knows_backend_refusals.py` fail on a `"reason": "…"` in `app/` it does not
  translate (a `NAME` constant, KAN-796; another value: `tests/refusal_reason_value_sites.json`,
  KAN-801), unless `shared/notARefusalReasons.json` lists it (a log or event value, or a refusal
  the SPA never gets) and where; the vitest file pins the twin, KAN-679/KAN-732; a details value
  goes through `REASON_PARAMS`); a 403, 404 and schema 422 by status; anything else, a business
  rule refused without a reason, is the screen's own key — so give it a `details.reason`. A screen with its own wording for a reason
  (merge, contract confirmation, business data) keeps its helper.
  `architecture/no-api-error-message-render.test.ts` refuses a `.message` render in the app and
  the kit (its allow-list: `ConfiguratorOverlay`'s `HostCommitError`, `FormDialog`'s
  existing-record notice, both built from `t(...)`).
- **A change nobody answered is unknown, not refused** (KAN-1719, ADR-NEW-1719): `NoAnswerError` (`api/client.ts`: the limit passed,
  or the connection was lost while online) says `common.noAnswer.write`, a read `common.noAnswer.read`. A helper with
  wording of its own asks `noAnswerText` first, and no title or frame around it says «nicht möglich». The typed values and the
  Idempotency-Key stay (`useIdempotencyKey`, renewed only after a success), so sending again does it once; a create without a key
  (KAN-1789) may be done twice. The reload is offered where `asksToReload(err)`. A 409 with
  `details.idempotencyKey` (the first attempt still runs, or was another text) is `common.noAnswer.earlierAttempt`. Only a request that
  saves nothing the user entered passes `{ mayRepeat: true }` (a sign-in, a suggested text): it is said as a read.
