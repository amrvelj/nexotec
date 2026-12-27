---
name: staging-nightly
description: The nightly staging test (KAN-1177, ADR-367) runs the unattended run and every recorded drive on staging, looks at each step's screenshot, files what it finds straight into Backlog as «[Staging test]» tickets and writes one line on the log page. Runs as the nightly scheduled task; also usable as /staging-nightly.
---
<!-- Deliberately not disable-model-invocation: that flag would also stop the scheduled task from starting it. -->

# /staging-nightly

Every night the test Betrieb «Claude Testgarage AG» on staging goes through a sale and a workshop
day twice: once through the API (the unattended run of KAN-962) and once on the screens (the
recorded drives, ADR-367). This session looks at every screenshot as a person would and files what
it finds **straight into Backlog** (Anto's choice, 15.12.2026). Nobody reads this session: never
ask and never wait for an answer. What needs a person goes into a ticket or into the night's line.

## Limits, all night

- Push nothing, commit nothing, edit no tracked file. The drives' output folders are ignored by git.
- Never print a password or the deploy hook: check each variable only for presence, never run
  `env`, `printenv` or `set -x`, never echo a value.
- Staging changes only through the unattended run (its deploy hook, its reset) and the drives. No
  Render change or deploy of your own, no SQL on staging's database, no identAPI of auto-i-dat, no
  Betrieb but the test one.
- Notion: create tickets on the Kanban board, add a dated line to an open «[Staging test]» ticket,
  add the night's line to the log page, set the one line of the claim page (steps 1.2 and 8). No
  other page, no status of an existing ticket.
- At most **five** new tickets a night.

Log page: «Nightly staging test: log», https://app.notion.com/p/4373e79334dd815087defa82f6a66044.
Claim page: «Nightly staging test: running now», https://app.notion.com/p/4423e79334dd81c9889ff506f961a4b8.
Kanban data source: `collection://3cf3e793-34dd-805c-9017-000b5a24915f`.

## 1. Start

1. `git fetch origin main && git checkout --detach origin/main`. The head
   (`git rev-parse --short=7 HEAD`) and the date in Zurich (`TZ=Europe/Zurich date +%F`) go into
   every ticket and the night's line.
2. **Is this night still this session's, and is nobody else on the test Betrieb?** (KAN-1647: on
   26.12.2026 two sessions cut off by a usage limit started again at the same moment and broke each
   other's runs.) Both checks come before anything touches staging.
   1. **The night is not over.** The session's fire time is in its first system note («This task fired
      at …», UTC); without one, the time this step began. Its date in Zurich is the session's night:
      `python3 -c "from datetime import datetime as d; from zoneinfo import ZoneInfo as z; print(d.fromisoformat('<fire time as YYYY-MM-DD HH:MM>+00:00').astimezone(z('Europe/Zurich')).date())"`.
      When today's date in Zurich is later than that night, the night's line (step 7) is
      «<night> · no test this night: started late (on <today>)», and you stop.
   2. **Claim the night.** The claim page ends with one line, `Running now: none.` when nobody is
      there. `update_content` on it, `old_str` `Running now: none.`, `new_str` your claim:
      `Running now: <night> · fired <fire time, UTC> · since <now, YYYY-MM-DD HH:MM> UTC.`
      Then, whether the write succeeded or matched nothing, wait a minute (`sleep 60`) and **fetch the
      claim page**; the line that stands there decides, never the write's own answer:
      - **It is your claim, word for word**, or names your own fire time (you claimed before a usage limit
        cut you off): go on.
      - **It names another session, less than three hours old** (a night takes at most two and a half):
        the night's line is «<night> · no test this night: another nightly session is running (fired
        <its fire time>)», and you stop. The claim is not yours: leave it.
      - **It names another session, three hours old or older** (one that never reached its end): take it
        over the same way, `old_str` that line exactly as read, then wait, fetch and decide again, once.
      - **`Running now: none.` still stands, or there is no such line:** claim once more; if yours does not
        stand after that either, the night's line is «<night> · no test this night: the claim page
        cannot be written», and you stop.
   From here on every end, «could not start» included, goes through step 8, which hands the claim back.
3. `for v in DMS_TEST_BETRIEB_MANAGER_PASSWORD DMS_TEST_BETRIEB_SELLER_PASSWORD DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD DMS_STAGING_DEPLOY_HOOK_URL; do [ -n "${!v}" ] && echo "$v set" || echo "$v missing"; done`.
   One missing: the night's line says «could not start: <names> missing in the environment», and
   you stop.
4. `scripts/dev/bootstrap` (a few minutes: `.venv`, `node_modules`). Failed: «could not start:
   bootstrap failed (<its last line>)», stop.
5. Staging answers when `curl -s -o /dev/null -w '%{http_code}' https://dms-staging-tb9w.onrender.com/v1/auth/me`
   says 401. Try for up to ten minutes; still nothing: «could not start: staging does not answer», stop.
6. The robot after each merge (KAN-1171, ADR-376, workflow `drives.yml`) uses the same Betrieb.
   Wait while it runs, in foreground calls with a timeout of 600000 ms, at most three:
   `timeout 540 bash -c 'while [ "$(gh api "repos/amrvelj/nexotec/actions/workflows/drives.yml/runs?status=in_progress&per_page=1" --jq .total_count 2>/dev/null)" -gt 0 ] 2>/dev/null || [ "$(gh api "repos/amrvelj/nexotec/actions/workflows/drives.yml/runs?status=queued&per_page=1" --jq .total_count 2>/dev/null)" -gt 0 ] 2>/dev/null; do sleep 30; done'`
   (a 404, while the workflow does not exist yet, ends the wait at once). Still running after 30
   minutes: start anyway, and the night's line says so. A merge while this night runs can still
   make either robot red for nothing. So at the end compare `git ls-remote origin refs/heads/main`
   with the head of step 1: a red step that only a new merge explains (staging was deploying it, or
   the offer was sold by that robot) is not filed, and the night's line names the merge.

## 2. The unattended run

`mkdir -p /tmp/nightly`, then as a background command **with a timeout of 7200000 ms** (the
default of 30 minutes would kill it between its two deploys):
`.venv/bin/python scripts/staging_test_betrieb_run.py > /tmp/nightly/api-run.log 2>&1; echo $? > /tmp/nightly/api-run.exit`.
It resets a Betrieb that an earlier run used, sells, takes a workshop order to «Rechnungsbereit» and
resets again: one or two staging deploys (two when the Betrieb is still used at the start), each waited
for up to 30 minutes. Wait in foreground calls of at most nine minutes
(`timeout 540 bash -c 'until [ -f /tmp/nightly/api-run.exit ]; do sleep 15; done'`), at most 80
minutes in all. Then read the log. Whatever its end, the lines «Started a staging deploy» are the
deploys of the night's line.

- **0**, «The run passed.»
- **2**, a refused setting: «could not start: <its line>», stop (the drives need the same settings).
- **1**, «The run stopped. <reason>»: a finding (step 4), the reason and the lines before it its
  evidence. The drives still run; the sale may then stop red with «Laura Muster hat keine offene
  Offerte mehr …», a consequence of the stop and not a finding of its own.
- Still running after 80 minutes: a finding as for 1, with the last lines of the log.

## 3. The drives

From `frontend/apps/dms`, in the foreground **with a timeout of 600000 ms** (it takes a minute or
two; the default of two minutes is too short):
`DRIVE_BASE_URL=https://dms-staging-tb9w.onrender.com npx playwright test -c playwright.drives.config.ts --project=drives > /tmp/nightly/drives.log 2>&1; echo $?`.

**Then, whatever the drives' end, ask for the reset.** From the repository's root:
`.venv/bin/python scripts/staging_test_betrieb_run.py --ask-for-reset > /tmp/nightly/ask-reset.log 2>&1; echo $?`,
in the foreground with a timeout of 300000 ms. It starts no deploy; the next one (a merge's, or
tomorrow night's) carries the reset out, so the robot after each merge (KAN-1171, ADR-376) starts
on a fresh Betrieb. Exit 1 is a finding (key «unattended run · ask for reset · <its reason>»),
unless the unattended run stopped for the same reason: one defect, one finding.

The record of the run is `e2e-drives/steps/`: `steps.json` lists each drive with its result,
seconds and error, and each step with its sentence, result and screenshot
(`<NN drive>/<MM step>.png`); a red drive also has `failed-<k>.png`, and a picture no step claims is
`extra-<k>.png`.

**A password in the record.** If `drives.log` holds «A password of the test Betrieb is in this run's
record», delete the three folders (`rm -r e2e-drives/record e2e-drives/results e2e-drives/steps`;
`rm -rf` is refused by the settings), look at no screenshot and upload nothing of this run. The
finding is a Bug «[Staging test] A password of the test Betrieb reached the drives' record»
(Severity High, Domain plattform, key «drives · record · password»), without a screenshot or a
quote of the record. It and every other finding of the night so far (a stop of the unattended
run, a failed request for the reset) go through steps 5 and
6 like any other finding; then the night's line, which takes each drive's result from the list
reporter's lines in `drives.log` (✓ or ✘ per drive), and you stop.

**No record.** No `steps.json` (the run was cut off, or a reporter failed): one more finding, a Bug
with the last lines of `drives.log` (key «drives · run · no record»), through steps 5 and 6; the
night's line says «drives: no record».

## 4. Look

For each drive and each step, in order: read the step's sentence and result, then the screenshot
itself (the Read tool shows the image), then a red drive's failure screenshots and any extra ones.
The drive's file (`e2e-drives/drives/<file>`) says what each step is meant to show. Judge the
screen as the person of that step would.

- **Bug:** a red step or drive, or a stop of the unattended run; on a green step, a screen that is
  wrong: a missing or wrong value, a figure that disagrees with another screen, an error message,
  a text in English, French or Italian or a translation key in the German screen, a raw id or an
  ISO date where a person reads text, text cut off, overlapping or hidden, a loader still turning
  (the screenshot waited ten seconds for it).
- **Improvement:** it works, but a person stumbles: the step that is due is not where the eye
  goes, a button says something other than what it does, the result of the step is only in a
  tooltip, the next step is below the fold at 1440 × 900, two screens name one thing differently.
- **Feature:** something the person of that step needs and cannot do there, filed only when the
  module's PRD or the UI/UX Specification says the screen offers it, or the step cannot be finished
  without it. A wish without that ground is not filed.

Not findings:

- What staging is meant to show: the banner «Diese Umgebung betreibt keinen Hintergrund-Worker …»
  with «Ereignisse zustellen» (ADR-263), and a value that waits for that delivery until the drive
  delivers.
- The test Betrieb's invented data (names, plates, VINs, figures); the empty dashboard «Noch nichts hier».
- «Version 1 · unterzeichnet» after a contract is confirmed: confirming is signing (KAN-928).
- Whatever a «[Staging test]» ticket in **Wont Do** covers (step 5).

**A ruling first.** Before filing, find the code behind the screen (`grep -rn` the German text in
`frontend/apps/dms/src` and the translations) and read its comments and the ADR, PRD section or
ticket they cite (`notion-search` with the number or the German words). What a ruling decides is
not a finding. Still unsure: file it, with the line «Possibly ruled: <which>; check before building.»

One defect seen on several steps is one finding naming all of them.

## 5. Against the board

`SELECT url, Name, Status FROM "collection://3cf3e793-34dd-805c-9017-000b5a24915f" WHERE Name LIKE '%Staging test]%'`,
then fetch each that is not Done or Wont Do, and each Done or Wont Do one whose title is near a
finding. Same defect means the same screen and the same fault, whatever the words or the key.

- **Open ticket** (any status but Done and Wont Do): no new ticket. Unless the ticket already has a
  «Seen again» line from the last seven days, add one (`insert_content`, before `## What is wrong`):
  `<b>Seen again</b> by the nightly run on <date>, main <code><head></code>, drive «…» step <NN>.`
- **Wont Do:** nothing; Anto decided.
- **Done:** a new Bug, «Seen again after KAN-<n> was done», naming it.
- **New:** file up to five, High before Medium before Low; the rest go into the night's line as
  «not filed, over five: <keys>». They are seen again tomorrow.

## 6. File

`notion-create-pages` in the Kanban data source, properties: `Name` «[Staging test] <what is wrong,
in one sentence>» · `Status` Backlog · `Type` Bug, Improvement or Feature · `Domain` the screen's
module (Sales, aftersales, inventory, parts, Customers, MDM, plattform, finance) · `Severity` High
(a red step, a wrong figure, a person cannot finish the step), Medium (every sale or order
stumbles), Low (it only looks wrong). The body follows KAN-1173
(https://app.notion.com/p/4373e79334dd81d28655f862bac9e6a5):

- **Found by** the nightly run, the drive (or the unattended run), the date, `main <head>`, the
  steps, and the line `<b>Staging test key:</b> drive «<first words of its title>» · steps <NN> ·
  <subject>` (or `unattended run · <step> · <subject>`).
- `## What is wrong` (what the screenshot shows, the code behind it as `path:line` on that head),
  `## Why it matters`, `## Exit criterion`, `## Do not touch`, `## Prompt for Claude Code` (a code
  block), `## Screenshots`.

Each screenshot: first copy it to `/tmp/nightly/shot.png` (curl cannot send a path with a comma or
a semicolon, and step titles have them), then `notion-create-file-upload` with a plain ASCII file
name, then
`curl -sS -X POST "<upload_url>" -H "Authorization: Bearer <token from that answer>" -F "file=@/tmp/nightly/shot.png;type=image/png"`,
then `<image source="file-upload://<id>" />` under `## Screenshots`, with one sentence above it. An
upload not placed within the hour expires. An upload that fails leaves the ticket with the step's
file name in place of the picture, and the night's line says so.

## 7. The night's line

`update_content` on the log page, `old_str` the anchor line exactly:

```text
Nights — newest first, one line per night: date · main head · unattended run · drives · tickets new / seen again · not filed. Add each line directly below this one; never fetch the page for it.
```

`new_str`: the anchor, a blank line, then `- <line>`, for example
`2026-12-16 · main 1a2b3c4 · unattended run passed (2 deploys) · drives: «Ein Verkauf» passed, «Ein Auftrag entsteht» passed, «Ein Werkstatttag» red at step 07 · 29 screenshots looked at · new: KAN-1180 (Bug, High) · seen again: KAN-1173 · not filed: banner of the missing worker (meant so)`.
A night that stopped early writes its «could not start» or «stopped» line all the same.

## 8. End

Hand the claim back: `update_content` on the claim page, `old_str` your own claim exactly as step 1.2
wrote it, `new_str` `Running now: none.` If it matches nothing, another session took it over: leave it.
A session that stopped in step 1.2 has no claim and changes nothing there.

`git status --short` lists nothing. Reply with the night's line and the links of the tickets filed
or seen again. The record, the screenshots and the logs end with this session; the tickets and the
log page keep what was found.
