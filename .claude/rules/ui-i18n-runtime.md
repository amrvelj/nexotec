---
paths:
  - "frontend/apps/dms/src/main.tsx"
  - "frontend/apps/dms/src/i18n/index.ts"
  - "frontend/apps/dms/src/i18n/bundleLoaders.ts"
  - "frontend/apps/dms/src/i18n/textParts*"
  - "frontend/apps/dms/src/layout/lazyPage*"
  - "frontend/apps/dms/src/i18n/runtimeTranslations*"
  - "frontend/apps/dms/src/i18n/onDemandBundles*"
  - "frontend/apps/dms/src/shared/useUiPreferences.ts"
  - "frontend/apps/dms/src/shared/UiPreferencesContext.tsx"
  - "frontend/apps/dms/src/architecture/main-waits-for-i18n*"
  - "app/platform/identity/services/user_preference.py"
  - "app/platform/identity/api/user_preferences.py"
  - "tests/platform/test_user_preference.py"
---
<!-- Maintainer note. FR-A-30…32; Anto's ruling on KAN-104 (decision 1 B); ADR-293, ADR-305 (KAN-992). Split out of
ui.md (KAN-615, 2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# Loading translations at runtime

- **No language ships with the app** (ADR-293), **and a language is fetched in parts** (ADR-305):
  `i18n/textParts.json` sorts the namespaces into `core` (the only part before the first paint:
  what the start-up code uses, plus small namespaces that components of several modules use or
  that screens declaring `[]` use) and parts a screen fetches beside its chunk
  (`lazyPage(load, name, parts)` → `needTexts`; parts left out = every part). A namespace
  listed nowhere is in part `other`;
  `chunk-groups.test.ts` fails on start-up code using a non-core namespace and on a screen using a
  part it does not name. Every language switched to fetches every part asked for
  so far. `locales/<language>.<part>.ts`, `textParts.ts` and `bundleLoaders.ts` are generated
  (`split_locale_bundles.py index`); `locales/<language>.ts` is the whole bundle for tests and
  types, never fetched. A key of a part not yet in fetches that part (a screen that did not name
  it), nothing reported. i18next starts in the `ui` preference mirror's language (`storedUiLanguage`, else `de`)
  and `main.tsx` paints only once `i18nReady` resolves, so nobody sees another language first
  (`architecture/main-waits-for-i18n.test.ts`); a switch waits for its bundle (`i18n/index.ts`
  fetches and stores the bundles itself and replaces `changeLanguage`; there is no i18next backend).
  A part that cannot be fetched is asked for twice more, then English's is fetched and those texts
  show in English, and the next screen naming the part, or switch, asks again; when English's cannot be fetched either, a
  switch does not happen and a screen shows the reload screen. No app code reads a non-active bundle.
- **English, the fallback, is fetched only when it is needed** (KAN-992): as the user's language,
  when a part cannot be fetched, and when a key is missing from the active language (then only its
  part) — the marker shows at once (Anto accepted it, 2026-12-06), the key is reported only once
  English's part is in and lacks it too. The four bundles hold
  the same keys, each plural key with exactly the forms its language's `Intl.PluralRules` use — fr and
  it `_many` too, for exact millions (`localeKeyParity.test.ts`, KAN-1025) — so that key is one no bundle has. A render test
  reads English texts because `src/test/texts.ts`, which the shared setup loads for render tests, fetches them
  (`loadFallbackTexts`); a node test only when it imports `test/texts`.
- **Only the entry names the language files**: `i18n/bundleLoaders.ts` is imported by `main.tsx`
  alone, which hands it to `fetchTextsWith`. A file that names them is renamed with every changed
  text; from start-up code other files import, that renamed 121 of 186 built files
  (`architecture/chunk-groups.test.ts`, ADR-280).
- **The platform's published UI strings override the bundles at runtime** (FR-A-30…32):
  `i18n/runtimeTranslations.ts`, started by `main.tsx`, fetches `GET /v1/i18n/{language}` beside
  the bundle; the first paint waits for both, at most `FIRST_PAINT_BUDGET_MS` for the map; a switch
  waits for that language's map and asks again (ETag). Resources are rebuilt as bundle + published
  values (`storeTexts`), never patched; English's published values are stored without its bundle
  too. A key that renders the marker is reported, batched, to `POST /v1/i18n/missing-translations`.
  Backend: `platform-notifications.md`.
- **A new user starts in the home Betrieb's correspondence language** (Anto, KAN-104):
  `GET /v1/me/preferences/ui` for a user who never saved the scope answers
  `{"uiLanguage": <the Betrieb's default_correspondence_language>}` with `updatedAt: null` (a
  stored `ui` row without `uiLanguage` gets it on read) — a starting value the server does not
  store; the first save of any `ui` field stores it as the user's own. The platform mail texts and
  the push title follow it (`user_preference.ui_language_of`). Only the starting value is shared
  (CLAUDE.md, i18n); `useUiPreferences.ts` keeps `'de'` as the offline fallback.
