---
paths:
  - "frontend/apps/dms/src/i18n/**"
  - "frontend/apps/dms/src/hooks/use*Labels*"
  - "frontend/apps/dms/src/hooks/useInlineEditRefusal.ts"
  - "frontend/apps/dms/src/utils/apiRefusal*"
  - "frontend/apps/dms/src/utils/notARefusalReasons.json"
  - "frontend/apps/dms/src/shared/partyAllocationRefusal.ts"
  - "frontend/apps/dms/src/utils/providerText*"
  - "frontend/apps/dms/src/referenceLists.ts"
  - "frontend/apps/dms/src/utils/referenceData*"
  - "frontend/apps/dms/src/hooks/useReference*"
  - "frontend/apps/dms/src/modules/vehicle/hooks/useReference*"
  - "frontend/apps/dms/src/hooks/useCountryOptions.ts"
  - "frontend/apps/dms/src/components/inlineEditRefusal*"
  - "frontend/apps/dms/src/architecture/no-api-error-message-render*"
  - "frontend/apps/dms/src/architecture/language-endonyms*"
  - "frontend/packages/ui-kit/src/kitLabels*"
  - "frontend/packages/ui-kit/src/test/frenchLabels.ts"
  - "scripts/split_locale_bundles.py"
---
<!-- Maintainer note. UI/UX Specification (i18n row), ADR-044; Anto's rulings on KAN-104, KAN-171,
KAN-343, KAN-398, KAN-750. Split out of ui.md by KAN-615 (2026-11-13). Last verified against main@ddd3bda (2026-12-07). -->

# Translations (i18n)

- **Bundles:** `frontend/apps/dms/src/i18n/locales/{de,en,fr,it}/<namespace>.json`, one file per
  top-level namespace. A new key goes into its screen's namespace file in all four languages at
  once (a plural key: `_one`/`_other`, and in fr and it `_many` too — KAN-1025); a new file is four files plus `python3 scripts/split_locale_bundles.py index` (writes
  `locales/<language>.ts` and the parts the app fetches); put a new namespace in a part of
  `i18n/textParts.json` — `ui-i18n-runtime.md`. `localeKeyParity.test.ts` fails on a key or file a language lacks, a
  stale `<language>.ts`, or a file above 25'000 bytes (split: `<namespace>.<key>.json`; a flat child
  into shards `<namespace>.<key>.<shard>.json`, a new refusal reason into its raising context's — ADR-203).
- **A key missing from every bundle renders `⚠ MISSING I18N KEY: <key>`**; one missing only from
  the active locale falls back to English, never German (Anto, KAN-104); the marker shows till
  English is in. No hardcoded user-visible string, labels in dialogs and wizards included.
- **A kit component ships no user-visible string**, accessible names included: it takes required
  labels, so `tsc` refuses a caller without translations — the app's `use…Labels()` hooks
  (`useDataGridLabels`, `useColumnPanelLabels`, `useViewsAndFiltersLabels`, …), a badge's
  `label`, `OverlayProvider`'s `closeLabel`, a `Picker`'s create path and a `DocumentPreview`
  download with their labels. A saved filter's text is one translated template
  per condition, never field + condition + value glued in the kit. `kitLabels*.render.test.tsx`
  renders each in French and refuses any former English default.
- **The one exception: the four language endonyms** (Anto, KAN-343, KAN-750): where a language
  names itself for every user (the reference-data screen's language fields, a contact's
  correspondence language, a legal document's or a status incident's language) it reads
  «Deutsch», «Français», «Italiano», «English» from the one list `i18n/languageEndonyms.ts`
  (`architecture/language-endonyms-one-list.test.ts`). The UI-language picker and the other
  per-language editors translate the names.
- **An API refusal is shown in the UI language** (Anto, KAN-398), never `err.message` (the API's
  English, for logs). The one helper is `utils/apiRefusal.ts::apiRefusalText(t, err,
  fallbackKey)`: a body-less response is `common.requestFailed`; then a stale If-Match 409; a known
  `details.reason` (`REASON_KEYS` — `apiRefusal.test.ts` and its backend twin
  `tests/test_frontend_knows_backend_refusals.py` fail on a `"reason": "…"` in `app/` it does not
  translate (a `NAME` constant, KAN-796; another value: `tests/refusal_reason_value_sites.json`,
  KAN-801), unless `utils/notARefusalReasons.json` lists it (a log or event value, or a refusal
  the SPA never gets) and where; the vitest file pins the twin, KAN-679/KAN-732; a details value
  goes through `REASON_PARAMS`); a 403, 404 and schema 422 by status; anything else, a business
  rule refused without a reason, is the screen's own key — so give it a `details.reason`. A screen with its own wording for a reason
  (merge, contract confirmation, business data) keeps its helper.
  `architecture/no-api-error-message-render.test.ts` refuses a `.message` render in the app and
  the kit (its allow-list: `ConfiguratorOverlay`'s `HostCommitError`, `FormDialog`'s
  existing-record notice, both built from `t(...)`).
- **One form of address per language** (Anto, 2026-12-09, KAN-1077): German «Sie», French «vous», Italian
  «Lei» — every full sentence or instruction that addresses the user («Ricarichi la pagina», «Scelga …»,
  possessive «suo»; «tu» too is gone; the courtesy forms in lower case inside a sentence — «lei», «le», «suo» —
  and where «suo» could mean someone else, that one is named: «il manager dell'azienda»); buttons, menu items, links, action titles and search
  fields use the **short imperative** (Anto, 2026-12-15, KAN-1108 option A): «Salva», «Annulla», «Modifica l'articolo»,
  «Accedi», «Cerca contatto…» — never the infinitive («Salvare») and never «Cerchi …» on a search field; it reads as
  a command, not as «tu». A column header names what the column holds (a noun, or an infinitive phrase such as
  «Ordinare entro», «Passare a»); an action's title is short imperative; a sentence quotes a label as it reads. A select placeholder that asks the user to choose stays a Lei instruction («Scelga …»).
  Never «voi» or «tu» in a sentence, never an infinitive sentence telling the user what to do; a yes/no question
  («Eliminare «…»?») may stay in the infinitive. `i18n/italianShortForm.test.ts` refuses an Italian value starting
  with an infinitive (a question, the nouns and the headers it names aside), a label whose second verb is an infinitive,
  a quoted label or menu step in the infinitive, and «Cerchi …» on a label.
- **DE, FR and IT person nouns use the generic masculine** (Anto, KAN-171; the spec's i18n row):
  "Verkaufsberater", "Conseiller de vente" — no slash, pair, parenthesis or point-médian form.
- Canonical reference data is translated by us; provider option text is stored and rendered **as
  delivered**, never translated (ADR-044).
- Bundle loading, runtime UI strings, a new user's starting language: `ui-i18n-runtime.md`.
