# Recorded test drives (KAN-1010, AS2-13)

A drive is one working day of a garage, written once and clicked through by a robot in a real
browser: signed in as one of the test Betrieb's three users (KAN-962), in German, checking at each
step what the screen shows — never what the API answers. Anto's ruling 214 (5.12.2026); the
mechanism is an ADR in the Target Architecture (KAN-1010).

```
drives/            one file per drive, `<slice>-<day>.drive.ts`, the test titled in German
support/target.ts  the only addresses a drive may reach: staging's origin, or a loopback one
support/users.ts   the three users; each password comes from DMS_TEST_BETRIEB_<USER>_PASSWORD
support/drive.ts   signIn (through the login screen), step (a named step + its screenshot)
support/records.ts the records a run makes itself, under a name no other run has
```

## Run them

Locally, against the same seeded Betrieb (the three password variables set):

```
alembic upgrade heads && python scripts/seed_test_betrieb.py
scripts/dev/run-api --port 8000 &
npm --prefix frontend/apps/dms run dev -- --port 5173 --strictPort &
npm --prefix frontend/apps/dms run drives
```

On staging: `DRIVE_BASE_URL=https://dms-staging-tb9w.onrender.com npm --prefix frontend/apps/dms run drives`.
Every other address is refused before a browser starts, and inside the browser a request to another
origin is aborted.

The record — each named step in plain words, green or red, with its screenshot — is the HTML
report in `e2e-drives/record/` (not committed): `npx playwright show-report e2e-drives/record`.

## Writing one

- A drive checks the text a person reads, in German. It calls no API itself.
- Until the test Betrieb can be reset (KAN-962 PR-5), a drive finds the records of every run
  before it: it makes the records it changes itself, under a run's own name (`records.ts`), and
  only reads the seed's.
- What a drive cannot prove — time passing, two people at the same instant — stays in pytest on
  Postgres (ADR-011). No test is deleted because a drive covers the same ground.
- No drive calls the identAPI of auto-i-dat; the test Betrieb holds no connection to it.
- Not a merge gate: `scripts/dev/check` stays the gate (Route B), and it does not run the drives —
  they need the seeded Betrieb and its passwords.
