---
paths:
  - "frontend/apps/dms/src/auth/**"
  - "frontend/apps/dms/src/shared/sessionDuties*"
  - "frontend/apps/dms/src/shared/typedEntries*"
  - "frontend/apps/dms/src/shared/useDiscardQuestion*"
  - "frontend/apps/dms/src/shared/usePersistedPreference*"
  - "frontend/apps/dms/src/shared/persistedPreferenceStorage*"
  - "frontend/apps/dms/src/layout/recentRecords*"
---
<!-- Maintainer note. KAN-1613, KAN-1655. Last verified 2026-12-27. -->

# What the browser holds belongs to one person in one Betrieb

- **One place, where the session changes** (KAN-1613): `auth/holderOfTheCache.ts` empties the query cache when the
  user or the Betrieb changes; few query keys name either. Never the Betrieb in every key instead.
- **The page is mounted anew at the same address** (ADR-NEW-1655; `shared/sessionDuties.tsx::PerSession`, both shells),
  so no notice, chosen location, ticked row or open overlay of the Betrieb before stays. A refused switch and a session
  read again mount nothing. Router state answered once is dropped (`navigate(…, { state: null })`), or the new mount
  answers it again.
- **The switch asks «Eingaben verwerfen?» first** when something is typed (ADR-401). A form in the page says so with
  `useTypedEntries(dirty)` (`shared/typedEntries.ts`); `SectionCard` and `useDiscardQuestion` do it for theirs. A dialog
  need not: the switcher is behind it.
- **A stored preference's copy in the browser carries its user** (ADR-NEW-1655-b): `dms.preferences.<scope>@<userId>`
  (`userMirrorKey`), read and written only while he is signed in; keys without one are removed at start. The bare
  `dms.preferences.ui` holds one thing, the browser's last language, for the sign-in page (KAN-438); it is never offered
  as a new user's own (KAN-104).
