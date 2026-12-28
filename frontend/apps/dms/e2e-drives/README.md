# Recorded test drives (KAN-1010, AS2-13)

A drive is one working day of a garage, or one piece of it such as a sale, written once and
clicked through by a robot in a real browser: signed in as one of the test Betrieb's three users (KAN-962), in German, checking at each
step what the screen shows — never what the API answers. Anto's ruling 214 (5.12.2026); the
mechanism is ADR-367 in the Target Architecture.

```
drives/            one file per drive, `<slice or module>-<what it drives>.drive.ts`, the test titled in German (project «drives»)
harness/           the harness's own tests in the browser it guards (project «harness»), no sign-in
support/target.ts  the only addresses a drive may reach: staging's origin, or a loopback one
support/users.ts   the three users, each with the start page they land on; each password comes from DMS_TEST_BETRIEB_<USER>_PASSWORD
support/drive.ts   signIn (through the login screen), step (a named step + its screenshot), the `phone` and `colleague` windows
support/stepShots.ts the reporter that writes each step's screenshot as a file beside steps.json (KAN-1177)
support/reportFolder.ts a reporter's folder, resolved against the config file wherever the run was started
support/records.ts the records a run makes itself, under a name no other run has
```

## Run them

Locally, against the same seeded Betrieb (the three password variables set):

```
alembic upgrade heads && python scripts/seed_test_betrieb.py
scripts/dev/run-api --port 8000 &
VITE_OUTBOX_WORKER_ABSENT=true npm --prefix frontend/apps/dms run dev -- --port 5173 --strictPort &
npm --prefix frontend/apps/dms run drives
```

`VITE_OUTBOX_WORKER_ABSENT=true` makes the dev server show the deployment notice with «Ereignisse zustellen»,
as staging's build does (staging runs no worker, ADR-263); the sale needs it, the other drives do not mind it.

On staging: `DRIVE_BASE_URL=https://dms-staging-tb9w.onrender.com npm --prefix frontend/apps/dms run drives`.
The sale (`sales-offer-to-invoice`) runs once per reset of the test Betrieb (see «Writing one»): from
its second run before a reset it stops red with «Laura Muster hat keine offene Offerte mehr …». To
run the others then, add `-- --grep-invert "Ein Verkauf"`.
Every other address is refused before a browser starts. Inside the browser the drives' `test` guards
its `page` before the drive gets it (`guardContext`: the whole context, popups included): a request
to another origin is stopped before it leaves, a WebSocket to another origin is closed, a redirect
hop to another origin - which no route can stop - is noted, and any of them fails the step; service
workers are blocked in the config. `harness/guard.harness.ts` shows in the browser that a popup's
request is stopped by the guard, that a WebSocket, a popup and a redirect to another origin are
noted, and that a step which reached for one fails. It does not prove the service-worker block.

**No password in the record.** Playwright writes a typed value into the step's title (`Fill "…"`)
and the HTML record keeps it, so `signIn` sets the password by a page script and never types it, and
traces stay off. While the password is in the field nothing may fail the test: a red test's page
snapshot (`error-context.md`, copied into the record) lists every field's value, taken the moment an
`expect` fails or at teardown for any other failure, the test timeout included. So `signInWith`
first extends the test's timeout by the sign-in's whole budget, waits without `expect`, and fails
only once the field is empty again (or the page closed); `harness/guard.harness.ts` lets a sign-in
fail, once with the test's time nearly spent, and reads what it left. `support/secretScan.ts`, the last reporter, fails the run
(exit code 1) when a password turns up in a step, an error, an attachment or a file of the record.
The record itself was written before and may show green: whatever keeps or publishes a record
reads the exit code first.

The record — each named step in plain words, green or red, with its screenshot — is the HTML
report in `e2e-drives/record/` (not committed): `npx playwright show-report e2e-drives/record`.
The same screenshots are written as files to `e2e-drives/steps/` (not committed, written afresh by
each run): `steps.json` lists every drive with its result and its steps, each step with its
screenshot `<NN drive>/<MM step>.png`, a red drive's screenshots as `failed-<k>.png` and a picture
no step claims as `extra-<k>.png`. That is
what the nightly run reads (KAN-1177). A step's screenshot waits up to ten seconds for the screen
to settle (no loader, busy button or skeleton), then is taken as the screen stands. The secret scan
reads that folder too.

## Writing one

- A drive checks the text a person reads, in German. It calls no API itself.
- Every action sits in a `step(page, testInfo, 'Satz auf Deutsch', …)`: the step guards the
  context first, and its title is the record's sentence. A password is never typed with
  `fill`, `type` or `press` (their titles name the value); `signIn` is the one way in.
- A second person works in a window of their own: a drive that names `phone` in its test gets a
  phone-sized window (the technician's phone screens), and one that names `colleague` gets a desk of
  the same size as `page`; each is guarded like `page`, signed in by that person, checked for strays
  once more after the test and closed whatever that check says.
  The desk's window shows what it read last (data is fresh for 30 seconds), so after the other
  person's work the drive reloads it, as the advisor would.
- The test Betrieb is reset to its seed by KAN-962 (PR-7: the reset is asked for and carried out at
  the next deploy), not between two drives. So a drive still makes the records it changes itself,
  under a run's own name (`records.ts`), and only reads the seed's: it runs again before the reset.
  One drive cannot: the sale (`sales-offer-to-invoice`) needs a car bought into stock, and each run
  would use one up, so it starts from the seed's open offer of Laura Muster and runs once per reset;
  when the offer has its contract it stops with a sentence that says so. The unattended run of
  KAN-962 (`scripts/staging_test_betrieb_run.py`) sells from the same offer and resets afterwards
  through staging's deploy hook (`DMS_STAGING_DEPLOY_HOOK_URL`); when it finds the offer used it
  resets first, or, without the hook, stops and says the Betrieb waits for its reset. So on
  staging, with the deploy hook: that run first, which leaves a fresh Betrieb, then the drives.
  Without the hook that run stops before the reset and the sale stops red as above.
- Every night a scheduled session does exactly that on staging, then asks for the reset
  (`scripts/staging_test_betrieb_run.py --ask-for-reset`, no deploy: the next one carries it out),
  looks at each step's screenshot and files what it finds straight into the Backlog (KAN-1177,
  `.claude/skills/staging-nightly/`). A run that uses the Betrieb up leaves it asked for its reset,
  so the next run, the nightly one or the robot after each merge (KAN-1171), finds a fresh one.
- One drive is a tour, not a working day: `slice1-every-screen` opens every screen of slice 1 once
  (section 4 of the slice page: D1 to D21, PL1 to PL4, P1 and P2 on a phone-sized window, the
  administration screens and the sidebar), each step titled with the screen's name, so its record holds
  one screenshot per screen for a person to look at (KAN-1010 criterion 5, the hand run). The slice-1
  index names the step of each screen (`SCREENS`) and fails when a screen of section 4 has none. It
  proves no check; what the look found is on the ticket, each defect a ticket of its own.
- What each drive covers of slice 1's checks is listed in that slice's index,
  `tests/aftersales/test_slice1_acceptance_checks.py` (`DRIVES`), which fails when a named drive is gone.
  Slice 2's drives are listed in its index, `tests/aftersales_slice2_checks.py` (`DRIVES`), held by
  `tests/architecture/test_aftersales_slice2_checks.py`: a named drive must be there, and a check a drive
  shows must also have a test in `PROOFS`. A slice-2 ticket writes its drive and names it there (KAN-1010,
  criterion 6); the drives of tickets merged before the robot existed are written by KAN-1010 (PR-5).
- A workshop order is one page (KAN-1266): a drive opens a section, a former tab, with `openSection`.
  The header's filled button is the step that is due (KAN-1173), and a section keeps
  its own button of the same name. «Abschluss» (time to bill, quality check, «Rechnungsbereit») is a
  page of its own: `openClosing`, `backToOrder`. So a drive presses a step's button through `support/orderHeader.ts`
  (the filled one, its text asserted, or a header button by name) or the section's by its test id
  (`jobs-add`), never by the name alone in a whole page.
  `src/architecture/drives-press-one-due-step-button.test.ts` refuses a literal name the due step can
  carry, on `main` or any window the drives' `test` provides (KAN-1272, KAN-1277); its comment says
  what it cannot see.
- What a drive cannot prove — time passing, two people at the same instant — stays in pytest on
  Postgres (ADR-011). No test is deleted because a drive covers the same ground.
- No drive calls the identAPI of auto-i-dat; the test Betrieb holds no connection to it.
- Not a merge gate: `scripts/dev/check` stays the gate (Route B), and it does not run the drives —
  they need the seeded Betrieb and its passwords.

## After every deploy: the robot (KAN-1171)

`.github/workflows/drives.yml` runs the drives on staging after every merge to main, and on a
dispatch on main. Render deploys main by itself and tells GitHub nothing, so the robot starts on
the same push, installs, and waits until staging's `/v1/healthz` names the merged commit (Render's
`RENDER_GIT_COMMIT`) five times in a row, five seconds apart (30 minutes at most): Render still
answers 502 now and then in the first seconds after the switch (KAN-1840). For the same reason the
robot sends a read, its sign-in and the request for the reset again, up to three times and saying so
in the log, when a 502, 503 or 504 answers it; never the delivery of events, whose second answer could say
«nothing pending» while the first is still at work. Then, one command of `support/robot.ts` per step:

1. the Geschäftsführer delivers the pending events (the drain on demand, KAN-962 D2, ADR-263) - a
   new Betrieb's starting sets arrive that way; a drive that needs events between two of its steps
   clicks «Ereignisse zustellen» itself;
2. `npm run drives`, with the passwords from the repository secrets `DMS_TEST_BETRIEB_MANAGER_PASSWORD`,
   `…_SELLER_PASSWORD` and `…_TECHNICIAN_PASSWORD` (the values Render's dms-staging holds);
3. the exit code first, then the secret scan's verdict (`e2e-drives/secret-scan.json`): a red
   run's clean record is kept as the run's artifact `drives-record-<sha>` (7 days; Anto, 2026-12-16,
   option B on KAN-1171); a green run's record, one that holds a password, or a run that ended
   before its scan, is deleted and not kept;
4. the Geschäftsführer asks for the reset (KAN-962 PR-7), also when a newer merge cancels the run:
   the next merge's deploy carries it out (ADR-376 (3): no deploy hook), so a merge's run starts on a
   fresh Betrieb when the run before it asked. A run whose reset step failed leaves the next run a
   used Betrieb, and a dispatch has no deploy before it: both find the Betrieb as the last run left
   it, and a drive that runs once per reset turns red there (its issue says which drive).

A red run opens an issue labelled `drives-red` (or comments on the open one) naming the drive, its
named step and the merge - never an error's text: the run's log and record hold it.
`support/outcome.ts` writes which drive turned red at which step for it. A newer merge cancels the
run of the one before (its deploy would replace staging under the drive); a cancelled run opens no
issue. Not a merge gate: Route B is unchanged.
