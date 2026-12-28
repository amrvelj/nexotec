---
paths:
  - "frontend/apps/dms/src/auth/**"
  - "frontend/apps/dms/src/api/client.ts"
  - "frontend/apps/dms/src/shared/sessionDuties*"
  - "frontend/apps/dms/src/shared/typedEntries*"
  - "frontend/apps/dms/src/shared/useDiscardQuestion*"
  - "frontend/apps/dms/src/shared/usePersistedPreference*"
  - "frontend/apps/dms/src/shared/persistedPreferenceStorage*"
  - "frontend/apps/dms/src/layout/recentRecords*"
---
<!-- Maintainer note. KAN-1613, KAN-1655, KAN-1645. Last verified 2026-12-27. -->

# What the browser holds belongs to one person in one Betrieb

- **One place, where the session changes** (KAN-1613): `auth/holderOfTheCache.ts` empties the query cache when the
  user or the Betrieb changes; few query keys name either. Never the Betrieb in every key instead.
- **The answer to a request of a session that has ended reaches nobody** (ADR-NEW-1645; `api/client.ts`): the promise
  stays open, neither kept nor refused, so a save still on its way at a switch, a sign-out or another sign-in writes
  nothing into the next session's cache, whichever way its page would, and its 401 does not end that session. No page
  does anything for it. A request that must be heard anyway (`{ outlivesSession: true }`: the change of session itself,
  a user's own preferences) writes nothing of a session and is listed in
  `architecture/requests-end-with-their-session.test.ts`. What outlives its page asks `auth/signedInUser.ts` who is
  signed in now, never `useAuth()`.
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
