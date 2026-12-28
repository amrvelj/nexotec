---
name: ticket
description: Run one Nexotec Kanban ticket, or a run of several on one branch and one PR, end to end - read it from Notion, plan, build, check, independent review, push, PR, Notion hand-over (CI confirmed at close). Use when Anto asks to work on, implement or fix a KAN ticket (`/ticket KAN-71`) or several (`/ticket KAN-71 KAN-72`), with `land` when he is about to merge its PR (`/ticket KAN-71 land`), and with `close` after he has merged it (`/ticket KAN-71 close`).
argument-hint: "KAN-<n> [KAN-<m> ...] [land|close]"
---

# /ticket $ARGUMENTS

You are working **$ARGUMENTS** on the Nexotec Kanban board. This skill carries the whole
lifecycle; a ticket's own "DELIVERY" boilerplate is superseded by it. Everything a ticket says
about *what* to build still binds you.

The gates in `.claude/hooks/` enforce the evidence at the end, bound to the exact code tree:
the push needs a passing `scripts/dev/check` for the commit being pushed; the hand-over needs
the PR open for the final commit with no check failed, a reviewer `VERDICT: PASS`, a screenshot
and a Notion update — all for the final code. Green CI is a condition of merging, confirmed at
`/ticket … close` (KAN-619). Do the steps in order and you will never meet a gate by surprise.

**Several tickets are a run** (ADR-403): one branch, one draft PR. Steps 2–4 are done ticket by
ticket; **A run** (after step 5) says how steps 5–7 differ. A single ticket is one PR, however large.

Workspace when this skill was invoked:

!`git status -sb | head -5`

!`scripts/dev/gate status 2>&1 | head -14`

If the status says that a seal was not made in this checkout, another session was cut off: start at
**A run**, point 6. If the argument ends in `land`, skip to **Land before the merge**; if it ends in `close`, to
**Close after merge** at the bottom.

## 1. Preconditions

- You must be in a **worktree** session or a **cloud** session (each works on its own copy).
  If the status above says MAIN CHECKOUT, stop and ask Anto to start a worktree or cloud
  session for this ticket.
- If the session status reported that this checkout has no environment of its own, run
  `scripts/dev/bootstrap` first (its tools and test database are picked up in this session).
  A cloud session always needs it: it starts from a fresh copy, and bootstrap also starts that
  machine's Postgres.
- The repository's hooks must be running: their sign is the `Nexotec session status (from
  .claude/hooks ...)` block the SessionStart hook prints at the start of the session, not the
  commands this skill runs above (they print whether or not a hook runs). A **cloud thread** in a
  project runs without them — Claude Code applies none of a repository's `.claude/settings.json`
  hooks, permission rules or `env` there (code.claude.com/docs/en/settings, «Settings in cloud
  sessions»; KAN-1093) — so there is no push gate, evidence commit or recorded verdict. A thread
  run on Anto's computer through Remote Control uses that machine's Claude Code settings, hooks
  included (code.claude.com/docs/en/claude-projects, «Run a thread on your own computer»). Ticket
  work that pushes runs in a single-repository cloud session (claude.ai/code with the repository
  selected) or at Anto's desk, never in a project thread; threads are for questions, planning and
  Notion work (Anto, 2026-12-15, KAN-1093 option A). Without the hook's status block, push nothing:
  say so, and tell Anto to start the ticket in a single-repository session or at his desk.

## 2. Read the ticket

1. Find it on the board (data source `collection://3cf3e793-34dd-805c-9017-000b5a24915f`,
   property `userDefined:ID` holds the number):
   `SELECT url, Name, Status FROM "collection://3cf3e793-34dd-805c-9017-000b5a24915f" WHERE "userDefined:ID" = <n>`
   via the Notion query tool, then fetch the page and read **all** of it: What is wrong, Root
   cause, Why it matters, Exit criterion, Do not touch, the prompt block.
2. Status gate: **Ready for Development** or **In Progress** → continue — unless the property
   «Attended Session» is Yes: then only in an attended mode, or on Anto's word as the exception
   below says; otherwise stop before any work, as for an **Attended Session** ticket. **Backlog** or **AI
   Review** → stop and ask Anto: the ticket may not be vetted yet. **Anto Review** → a business
   question waits for him: stop and show him the open question from the callout at the top of
   the page; continue only once the callout carries his answer (then Status → In Progress, and
   build on the branch the callout names, if it names one; a ticket that was taken off a run is
   cherry-picked instead: **A run**, point 3). An answered ticket whose property
   «Attended Session» is Yes goes on as an **Attended Session** ticket: a session that is not
   attended sets that Status and stops as said next (unless Anto asked for it in words: the
   exception below). **Attended Session** → the ticket needs
   Anto at the desk and holds no question (ADR-281; the signs are under **Needs Anto
   at the desk** in «3. Re-verify, then plan»). In an attended
   permission mode (`default`, `acceptEdits`, `plan`) continue: Status → In Progress, the
   property «Attended Session» stays Yes; a note at the top of the page, where there is one,
   says what is left and on which branch. In any other mode stop before any work and leave the
   ticket and its Status as they are: a run takes another ticket. One exception (Anto,
   2026-12-05, decision card; ADR-281 (3)): when Anto himself asks for the ticket in words in a
   session that is not attended (a cloud session, a project thread), the session first tells
   him what it cannot do there (the hook denies a preserved or setup edit; his sign-in,
   password or click stays his), then builds only the parts that need no desk (Status → In
   Progress meanwhile, the property stays Yes) and parks the rest again as **Needs Anto at the
   desk** says. A project thread pushes nothing (§1, KAN-1093): there those parts are planned
   and the build is handed to a cloud session. A ticket in the column only because Anto asked
   to watch it is built in the session he asked in, because he watches there (a project thread:
   planned there, built in a cloud session he can follow); the hand-over says so and he can
   correct it.
   A scheduled run's prompt is never his asking. Whether the session is attended: the `Mode`
   line of `scripts/dev/gate status` prints the permission mode the Bash hook was last told (it
   is not established that it follows a change Anto makes while the session runs); a scheduled
   run counts as not attended, and a preserved or setup edit the hook denies settles it. **In Review** or **Done** → ask what he wants (a
   follow-up ticket is usually right).
3. Register it: `scripts/dev/gate start KAN-<n> <ticket url>`. From now on, writes to this
   ticket page count as the ticket's hand-over evidence. No Notion write asks Anto (his ruling,
   2026-10-11).
4. Name the branch `kan-<n>-<short-slug>` (a run: `run-<YYYY-MM-DD>-<slug>`): `git branch -m <name>`
   if the session started on a generated name, `git switch -c <name>` if it started on `main`. A
   session that was told which branch to push to keeps that one.
5. Set the ticket's Status to **In Progress** and comment: branch name, start time.

## 3. Re-verify, then plan

- **Tickets go stale.** Re-check every piece of cited evidence — paths, line numbers,
  symbols, described behaviour — against HEAD before planning. Say what no longer holds.
- Read what the ticket cites (ADRs, PRD sections, sibling tickets), and the ADR or PRD section
  behind any ruling a rule file summarises that your change relies on.
- The plan names: files to change; the test that fails without the change; migrations; API
  contract changes; the Notion updates (below); how you will verify; what the screenshot will
  show.
- **Overlaps (KAN-684):** run `scripts/dev/overlap <the plan's paths or globs>` (a new migration as
  `alembic/versions/<context>/*`). The plan says what overlaps with which open PR and which lands
  first; a same-chain migration lands after the other PR and is re-parented onto its head. It never
  blocks: two tickets may overlap, they must know.
- **Effort (KAN-621):** sessions run at medium. When the change touches a context boundary, a migration with a backfill, a preserved
  file or a public API contract, or the ticket is Severity High and Type Bug, plan at high: delegate the plan to the `Plan` agent with `effort: high`.
- **Size (KAN-1094), before any code:**
  - **One decision.** The plan names the one decision the ticket makes. A ticket that holds a
    measurement and a change, more than one decision, or more than one context's code is split into
    tickets on the board (the board's format, linked from this one) before any code is written; the
    measurement goes first and the change waits for its result (as KAN-1088 did). A fact's new
    payload and its first consumer are one decision and may be one ticket, although two contexts'
    code changes; the same holds for a `public` read added for its first caller (ADR-403).
  - **About 800 lines is what one review reads, not the size of a PR** (ADR-403). The plan estimates the
    ticket's changed lines: code, tests, rules and docs, not `schema.d.ts`, `gridSchemas.json`, evidence
    or lockfiles (about 400 lines of `app/` and `src/` code is about 800 in all: tests are half). Over
    about 800, the plan names the slices it is built and reviewed in, each ending in a commit; the PR is
    never cut for size.
  - **Wide reach.** A small diff with a wide reach (a build setting, a guard or hook, a change proved
    only by measuring) is split into tickets too, or the plan says how it will be proved before the review.
  - The threshold is measured: of the 30 PRs merged 2026-12-12…15, every one that took four or more
    review rounds was over 800 lines, every one at or under 800 passed in two or three (ADR-374).
- **Business questions go to Anto; technical decisions are yours, as architect** (CLAUDE.md,
  «How we work»; ADR-126). State the plan, then sort every open point in it:
  - **Technical** — structure, a context boundary, patterns, a migration, tooling, a public API
    contract's shape, refactoring with no visible change, a technical departure from the
    ticket: decide it, write the ADR when it is a decision, say in one plain sentence what you
    decided, and continue. Do not wait for approval. (An edit to a preserved file or the setup
    is a safety rail, not a question: it raises its permission prompt in an attended session
    and is denied in auto, bypassPermissions or dontAsk — that part is finished in an attended
    session, KAN-255: **Needs Anto at the desk** below says how the ticket gets there. A ticket
    that changes the setup runs `scripts/dev/gate approve-setup "<why>"` first: Anto answers once
    for the session instead of once per edit, KAN-648.)
  - **Business** — what a dealer or user sees or can do, scope or priority (a departure from
    what the ticket asks for included), price, cost or money, legal, tax, compliance or
    contract matters (the auto-i-dat agreement included), retention and privacy, anything that
    changes a ruling of Anto's: ask him — **Asking Anto** below.
  - **Mixed** — split it: decide the technical part, ask only the business part.
- **Asking Anto.** Anto in the conversation and answering — a session at his desk, a project
  thread — → the question is put to him there as a choice (AskUserQuestion where the session has
  it, else a numbered choice in the reply): the options, your recommendation first, and what each
  option costs; his answer is recorded on the ticket. Nobody reads the session — a scheduled run,
  a cloud session nobody watches — or the question stays unanswered → first finish the work that
  does not depend on the answer, then put the question in a callout at the top of the ticket (the
  question, the options, your recommendation, what is done so far, the branch and head), set
  Status → **Anto Review**, and stop that ticket. In a run, whatever is committed of it leaves the branch
  first, a finished part too (**A run**, point 3: the PR never waits); then the run goes on with the next
  ticket, and its final reply ends with a `DECISION NEEDED:` line naming every parked ticket and its question.
- **Needs Anto at the desk** (Status **Attended Session**; Anto, 2026-12-05; ADR-281). It is not
  a question, so it never goes to **Anto Review**, which holds questions only. The signs: the
  hook refuses an edit the ticket needs, to a preserved file or to the setup · the work needs
  Anto's sign-in, password or click in another system · Anto asked to watch it being built. In
  an attended mode there is nothing to park: the prompt asks him and the work goes on. In any
  other mode first finish the work that needs no desk, then put a note in a callout at the top
  of the ticket (what is left, why it needs him, the branch and head), set the property
  «Attended Session» to Yes and Status → **Attended Session**, and stop that ticket. The hook's
  own denial of such an edit says the same. In a run, whatever is committed of it leaves the branch first
  (**A run**, point 3), then the run goes on with the next one; its final reply ends with the
  `DECISION NEEDED:` line naming every ticket parked this way and
  what is left. A ticket that also holds an open question goes to **Anto Review** first, with
  the property already set to Yes and what needs the desk named in the question's callout;
  once the callout carries his answer, the session that reads it moves the ticket to
  **Attended Session** (step 2), unless it is attended itself and continues, or Anto asked for
  it in words (step 2's exception). The property stays
  Yes for the ticket's life.

## 4. Build

- Honest, small commits, each subject starting with `KAN-<n>`: the gate reads from it which ticket a
  commit belongs to. Follow CLAUDE.md and the area rules. Respect "Do not touch".
- A decision the spec does not make is never settled silently in code. Technical: decide it,
  write it as an ADR in the Target Architecture, and tell Anto in one plain sentence. Business:
  **Asking Anto** (step 3) — work that depends on the answer waits; the rest goes on.
- A defect or open question outside this ticket: create a new ticket on the board (Status
  **Backlog**; when it shows one of the signs under **Needs Anto at the desk** above and holds
  no question, Status **Attended Session** with the property «Attended Session» = Yes instead,
  never Backlog or AI Review) in the board's format — What is wrong (with paths and line numbers), Why it
  matters, Exit criterion, Do not touch, Prompt for Claude Code. Mention it in the hand-over.

## 5. Verify — in this order, after the last code change

Review first, then one check (Anto, 2026-12-08, KAN-1087; ADR-359): the review reads the diff and
needs no passed tests, so a finding no longer costs a full check before the next review.

1. Tests: red before green where feasible, on the Postgres lane (plain `pytest`) — the tests the
   change touches, not the whole suite. Commit **everything**.
2. **Independent review** of that commit: delegate to the `reviewer` agent with: the ticket URL, the exit
   criteria verbatim, the range `origin/main..HEAD`, and what you claim is met and not met. It
   ends with `REVIEWED: <sha>` and its verdict, and the verdict counts only for that commit.
   For any Notion obligation (a ticket criterion that is a Notion write, an ADR, and the
   step 7.2 lines once written), give it your one-sentence statement of each change — page,
   row or anchor line, new text — and tell it to check each with a targeted search
   (`notion-search` with `page_url`) or a row query on the Gap register, never a full fetch
   of the PRD, the Gap Analysis or the Target Architecture; a full fetch only for a statement
   the search cannot confirm (ADR-157).
   A ticket over about 800 changed lines is read in **slices**: one full review per slice, each briefed
   with the ticket, the commit before the slice (`SLICE FROM:`) and its last one (`REVIEWED:`), and at
   the end one confirming review (`TICKET: RUN`): it rules on every criterion the slices split between them
   and reads the seams, not the slices again. In a run of several tickets the review of the ticket's last slice
   does that, before the seal (**A run**, point 1). Fix a slice's findings before the next slice is built; it
   is read again as any review: a re-review when `review-scope` allows it, else that slice in full, its fixes included.
   This first review is always a **full review**. `VERDICT: FINDINGS` → fix them (or explain in
   your reply why a finding is wrong) and commit — no review and no check in between.
3. `scripts/dev/check` **once**, on the final tree. It passes, the review said PASS and nothing
   changed since → that PASS already names the checked commit; go on to 4. Otherwise — fixes for
   findings, or anything changed to make the check pass (a fix, a regenerated `schema.d.ts`, a
   comment included): commit, run the check again if the check forced the change, then a short
   **confirming re-review** of the checked commit. It is a **re-review** when
   `scripts/dev/gate review-scope <previously reviewed sha>` allows it (KAN-620; with `RUN` after the sha, and
   `TICKET: RUN`, when the confirming review is the one repeated): give it, on top
   of the above, the previous report in full, the previously reviewed sha, the range
   `<that sha>..HEAD` and any check output that forced a change. It then rules only on each
   previous finding, each criterion clause not yet met and the scope of the new commits, and ends
   with `RE-REVIEW OF: <previous sha>` before `REVIEWED:`. When `review-scope` answers `FULL REVIEW`
   (the range touches a preserved file, a migration or a `public.py`, changes more than 150
   lines, or the previous sha is not a reviewed ancestor), brief a full review as the first
   time. A re-review the hook refuses does not count. Its findings → fix, commit, back to the
   start of 3. The gate takes only a check of the final tree and a `VERDICT: PASS` naming the
   final commit — nothing is weaker, only the order changed.
4. **Screenshot:** run the app in the desktop preview (`.claude/launch.json`: `nexotec-api` +
   `nexotec-frontend`) and screenshot the changed screen — for a fix, the reproduction that no
   longer reproduces; for work without a screen of its own, the nearest visible artefact (the
   migrated record in the running app, say). Preview screenshots are recorded automatically; a
   capture made any other way is saved under `.claude/evidence/` and registered with
   `scripts/dev/gate evidence screenshot <file>`. Only if nothing at all can be shown:
   `scripts/dev/gate no-visual "<why>"`, and say so in the reply. Only one session can run
   the preview (fixed ports 8000/5173).
   **In a cloud session** there is no desktop preview. Start the two `launch.json` commands
   in the background (`scripts/dev/run-api --port 8000` and
   `npm --prefix frontend/apps/dms run dev -- --port 5173 --strictPort`), wait until both
   answer, then `npx playwright screenshot http://localhost:5173/<path> .claude/evidence/<name>.png`
   — the gate records that capture. Stop both servers afterwards.

Any code change after the checked commit invalidates 3–4: check again, confirm again, screenshot again.

**A run** — several tickets, one branch, one PR (ADR-403; KAN-1306). The gate keeps a record per
ticket and refuses a hand-over in which one ticket lacks its review, its screenshot or its Notion update.

1. **One after the other.** For each ticket: `scripts/dev/gate start`, steps 2–4, its tests on Postgres,
   its screenshot (taken while it is the active ticket), and its own independent review of its own commits
   against its own criteria (`TICKET: KAN-<n>` in the brief), until that review says PASS. For a
   ticket read in slices, say in the brief of the last one that it is the last: it also rules on every
   criterion of the ticket as a whole and reads the seams, so no criterion waits for the end of the run. The
   check waits for point 4, unless the run is pushed between two tickets (point 6).
2. **Seal it:** `scripts/dev/gate seal KAN-<n>` proves the review and the screenshot and makes one empty
   commit that says so. Until then the hook refuses the next ticket's first commit: it reads the ticket from
   the command's message, else takes the active one (an `--amend` without a message: the commit's own). A wrong or missing number in a subject counts for the
   wrong ticket: `git commit --amend -m` when it is one commit, the last; several are reverted, newest
   first, and committed again. A commit and its exact revert do not open a seal.
   Every later commit of a sealed ticket opens it again: start it again, show it, have the fix read, seal it.
3. **Nothing waits inside the PR.** Decide whether a ticket can be built before its first commit. One that
   needs Anto or his desk is parked as step 3 says; one that waits for another ticket goes back to **Ready for
   Development** with a callout that names what it waits for; the run goes on. One that parks
   half-way leaves: `git branch kan-<n>-parked`, then `git revert --no-edit <sha>` for each of its commits, newest first, one revert per commit, nothing else in it. Its callout, written after that, names
   the branch and every sha of it: the side branch is local and dies with a cloud machine, the shas stay
   reachable in the run's history on GitHub. It is taken up again by cherry-picking them onto
   a new branch from `origin/main`, because merging `main` into the parked branch would bring the reverts
   along. The gate asks for that callout, and takes no parked ticket whose code is still on the branch, nor a
   taken-off one that says In Review or Done.
4. **Then once for the whole:** merge `origin/main` if it moved, `scripts/dev/check` on the final tree, and one **confirming review**
   of `origin/main..HEAD` (`TICKET: RUN`). It does not read the tickets again; it reads what their own
   reviews could not see: how they work together, the files several of them changed, the order of the
   migrations, the merges. Give it the list of tickets with what each claims. A finding reopens that ticket
   (point 2); the re-review (`scripts/dev/gate review-scope <sha> RUN`) reads the fix.
5. **Push, PR, hand-over** as in steps 6 and 7, with what they say about a run.
6. **A session that is cut off costs one ticket.** Seals are commits, so the next session on the branch runs
   `scripts/dev/gate rebuild` first, before a push or `land`: until then a seal it did not make counts for
   nothing. It takes the sealed tickets over as their seals say, names the one whose evidence is lost, and
   says whether the hand-over is due; then read each ticket's page (`notion-fetch`): for a ticket taken over,
   the gate takes the page as its Notion update when the Status is In Review or Done, the callout names this PR and
   it was edited since the seal. Anto's approval of a preserved file is not rebuilt: he is asked again. **Unpushed
   commits die with a cloud machine:** in a cloud session with a ticket still to come, run the check and push
   after each seal, `gate start` the next ticket and go on. When a turn has to end before the run is finished,
   its reply ends with a line `RUN GOES ON: <what is next>`; the hand-over stays open.
7. **Merged in the middle of a run.** Until the last ticket is handed over, the body's first line says «Not finished, do
   not merge yet» (step 7 changes it). Is it merged all the same: merge `origin/main` and open a new PR for the rest. A
   ticket the merged PR carried whole is handed over and closed (the gate no longer asks for it, it is on `main`). One
   with commits left on the branch is not closed: its callout says which part is merged, and it is handed over with the
   new PR.

**Staging** (KAN-686; Anto, 2026-11-13) is read through Render's connector, never changed: a
deploy comes from a merge, a data correction goes through the API as a platform_admin. SQL only
for a check an exit criterion names or to diagnose a failure; **a query result never enters the
repository, a commit message, a PR, an issue or a rule file** — counts and yes/no go to the Notion
ticket, rows only when the ticket asks and they hold no provider data. The rule in full, with the
tables that are counted and never listed: `.claude/README.md`, «Staging».

## 6. Ship

1. `git push -u origin HEAD`, as its own command — Anto approves the push; the gate blocks it
   unless the check passed for exactly this commit, and — after fetching `origin/main` — unless
   HEAD contains `origin/main` (KAN-683: landing is one at a time). Behind: `git merge --no-edit
   origin/main` (never a rebase), `scripts/dev/check`, commit, push. Run `scripts/dev/overlap` again
   first: its answer is the **Overlaps** line of the PR body and of the In Review callout — `none`
   is written, not left out.
2. Open the PR over GitHub's **REST** API — `gh pr create`/`view`/`checks` use GraphQL, which
   cloud sessions refuse (KAN-155). Use the GitHub MCP tools where the session has them, else
   `gh api -X POST 'repos/{owner}/{repo}/pulls' -f title="KAN-<n>: <what changed>" -f head=<branch>
   -f base=main -F body=@<body file>`, for a run with `-F draft=true`. The body: the ticket link; what changed; an
   exit-criteria table (met / **NOT met**, with the evidence for each); the verification commands
   and results; what you did not verify; the Overlaps line; follow-up tickets. It names no head
   commit: GitHub shows it (KAN-1096). **A run:** the title says what the run is and names its tickets as
   far as they fit; the body links every ticket and holds, per ticket, an exit-criteria table and the
   screenshots (GitHub's API takes no image: attach each to its ticket, the body says which shows what), then what
   was left out and why, what was not verified, **which tickets build on which** (taking one back takes those with
   it), and the output of `scripts/dev/gate status`. It stays a draft until every ticket is handed over, and its first line
   says so until then («Not finished, do not merge yet»). It merges with a merge commit, so each ticket's commits stay
   addressable; the repository allows squash and rebase too, so every callout says it to Anto, and step 7 writes it in
   the first line: «Ready for review, then **Create a merge commit** - neither squash nor rebase».
3. **Do not wait for CI** (Anto, 2026-11-10; KAN-619). Route B: your `scripts/dev/check` is the
   merge gate (the push hook writes it on the commit as the `nexotec/check` status, KAN-625 - a cloud
   session's GitHub access refuses that write, so there the push carries it as an empty evidence commit
   and pr-light's evidence step posts the status, KAN-647, KAN-909: say so in the PR); GitHub's
   `pr-light` runs on every push, drafts included (KAN-653), the full suite at night on `main`. Go on to step 7
   at once — never poll. The hand-over gate stops only on a check that has **already failed**:
   then fix, check → commit → review → push again.

## 7. Hand over

A run hands over **every** ticket: 1 and 2 below once per ticket, each naming the same PR, each in its own
module's PRD; the gate waits for each one's Status In Review, set after its code was pushed; a parked ticket's
callout says it is not in the PR. After the last one, replace the first line of the PR's body («Not finished, …») with
«Ready for review, then **Create a merge commit** - neither squash nor rebase»; Anto marks the draft ready.

1. Ticket Status → **In Review**. At the top of the page, a callout: `In Review — PR #<n>
   (<branch>)`; one line `CI was pending at hand-over — <PR link>` (or what had
   already reported); the Overlaps line; each exit criterion **met** or **NOT met** with its
   evidence; the verification run; the screenshot (attach the file when you have one).
2. **Work is not done when the code merges.** Every time — whether or not the ticket names
   them — write the module PRD's status (what shipped) and the Gap Analysis (citing the PR),
   plus an ADR for any decision taken while building and whatever else the ticket
   names. Write them directly (no Notion write asks Anto, 2026-10-11), and list each spec-page
   change in one plain sentence in the final reply — e.g. "Gap register: add G-175, manual
   configuration accepts unchecked codes, S3." These sentences are what the reviewer and
   `/verify` check, so name the page, the row or line, and what it now says.
   **Never fetch the PRD or the Gap Analysis for this (ADR-157, KAN-622)** — each is a
   targeted write against a fixed anchor or a database row. The two anchors, each one line,
   copied exactly as `old_str` (`new_str` = the anchor, a blank line, then `- <your line>`;
   it lands at the top of the list, newest first):

   ```text
   PRD:  Delivery status — newest first, one line per ticket: date · ticket · what shipped · merged head. Add each line directly below this one; never fetch the page for it (ADR-157).
   Gap:  Heads — newest first, one line per ticket: date · ticket · PR and head (in review) or merge commit · rows touched, or none. Add each line directly below this one; never fetch the page for it (ADR-157).
   ```

   (`PRD:` and `Gap:` are labels here, not part of the anchor.) **While the PR is open, every
   line names the PR number only, never its head** — the callout, the PRD line and the Gap line;
   «Close after merge» writes the merge commit once in each (Anto, 2026-12-08, «2. a»; KAN-1096).
   A new push or «Update branch» rewrites none of these lines. The anchors keep their wording.
   - **PRD status:** one `update_content` on the module's PRD (links in CLAUDE.md) with the PRD
     anchor; your line: `<date> · KAN-<n> · <what shipped, one sentence> · PR #<n> (in review)`.
   - **Gap Analysis, every ticket:** one `update_content` on the Gap Analysis page with the Gap
     anchor; your line: `<date> · KAN-<n> · PR #<n> (in review) · <G-ids touched, or none>`.
   - **Gap register rows** (data source `collection://0c8fe912-888b-40db-862f-9694a07dedae`):
     find a row with `SELECT url, "Gap ID", "Status", "Summary" FROM "collection://0c8fe912-888b-40db-862f-9694a07dedae" WHERE "Gap ID" = 'G-<n>'`
     (a few old ids return two rows; the `Summary` tells them apart). Closing or narrowing a
     gap is one `update_properties` (`Status` Closed or Partly closed, `Cited head` = `PR #<n>
     (in review)`, `Ticket`) plus, when it needs words, one `insert_content` at the end of the
     row's body (what closed it, the PR); «Close after merge» sets `Cited head` to the merge commit.
     A new gap is one page created in that data source: `Gap ID` (the
     highest number in use plus one: `SELECT MAX(CAST(SUBSTR("Gap ID", 3) AS INTEGER)) AS n FROM "collection://0c8fe912-888b-40db-862f-9694a07dedae"`),
     `Summary`, `Status` Open, `Severity` S1–S3, `Context`, `Cited head`, `Ticket`; the body
     holds the finding and its evidence.
   - **Only when an anchor or row is not found:** search the page (`notion-search` with
     `page_url`) for the line; fetch the page whole only when the search finds nothing too, and
     say so in the reply. A PRD that lacks the block gets it at the top (`insert_content`,
     position start: `## Status`, the anchor line, your line).
3. **Self-merging PRs** (Anto, 2026-12-08, «1. a»; KAN-1095, ADR-362): once `scripts/dev/gate
   status` says the hand-over is complete, run `scripts/dev/automerge check`. A PR whose every
   file is tooling, a test, a comment or a document merges itself; the rule that judges is the
   copy at the merge base, never the branch's own, and the gates themselves (hooks, settings,
   `check`, `gate`, `automerge`, workflows, `tests/architecture/`) always wait (Anto, 2026-12-13).
   `scripts/dev/automerge enable <n>` marks it ready and turns on GitHub's auto-merge (merge
   commit), and branch protection still decides (`nexotec/check`, `pr-light`, up to date with
   main). Say so in the PR and on the ticket. Anything else waits for Anto's click; never enable
   it by hand. Auto-merge stays on across pushes, so the push gate refuses one while it is on:
   `scripts/dev/automerge disarm <n>` first (main moved → `disarm`, then `land`, then `enable`
   again once the hand-over is complete). A self-merged ticket is closed as any other, by «Close after merge»: the
   session that enabled it runs it when it sees the merge (a cloud session watching the PR gets
   the merged event); once that session has ended, `/ticket KAN-<n> close` in the next one does.
   The In Review callout says the PR merges itself, so the ticket is not left In Review unnoticed.
4. Final reply to Anto: PR link, criteria met / not met, verification, screenshot, follow-up
   tickets, whether the PR merges itself, and anything waived with its reason.

If the Stop gate blocks you, do exactly what it lists. If something truly cannot be met,
`scripts/dev/gate waive <gate> "<reason>"` asks Anto, and your reply states the reason — if
Notion is unreachable, the reply also carries the exact ticket text (status, callout, criteria
table) for Anto to paste. If you need Anto's decision before you can finish (CI red for a
reason outside the ticket, say), end your reply with a line starting `DECISION NEEDED:` and the
question, and stop: the gate lets that through on the second attempt and keeps the hand-over
open until it is complete. On a branch with one ticket (in a run a parked ticket leaves the branch and the others
are handed over: **A run**, point 3), parking it in **Anto Review** (step 3 of «Re-verify, then plan») is itself a legitimate
stop: once the Status write and the question's callout are on the ticket after the push, the
gate lets the first stop through (KAN-639); the reply still ends with the `DECISION NEEDED:`
line, so the question is in one place. Parking it in **Attended Session** after a
push (**Needs Anto at the desk**) is a legitimate stop too (ADR-281 (5)): once the note's callout and
the Status write are on the ticket after the push, the gate lets the first stop through, and
the reply still ends with the `DECISION NEEDED:` line naming the ticket and what is left. Never skip an update silently.

## Land before the merge (`/ticket KAN-<n> land`)

Run when Anto says he is about to merge (KAN-683; ADR-154, «landing is one at a time»). Once
KAN-626's protection is set, `main` requires the branch to be up to date; Route B leaves the
re-check to the session either way.

1. `git fetch origin main`. HEAD already contains `origin/main` and the PR's head is HEAD → say so; done.
2. `git merge --no-edit origin/main` — never a rebase (the gate refuses the force-push it needs).
   A conflict: resolve it by hand, except in generated files, which are regenerated, not merged
   (`schema.d.ts`: `make generate-frontend-types`); a second Alembic head on a chain: re-parent
   this branch's revision onto the other one. Commit the merge.
3. The hook judges the evidence (`scripts/dev/gate status`): a clean merge whose
   `git diff origin/main...HEAD` is the same patch as before (byte-identical, or per file the same
   `git patch-id --verbatim`, KAN-704) carries the reviewer's PASS and the screenshot over, recorded
   with both shas. A conflict, an edited merge or a different patch carries nothing: review the resolution — a re-review when `scripts/dev/gate review-scope
   <previously reviewed sha>` (a run: `RUN` after the sha) allows it (for a merge it measures the resolution only and prints the
   `git diff` to give the reviewer as the range), else a full review.
4. `scripts/dev/check` always (the tree is new), then `git push -u origin HEAD`.
5. The ticket's In Review callout gets one line, no head (KAN-1096): `Landed — contains main
   <short sha>, check passed, evidence carried | re-reviewed`. In a run the seals stay valid, what must
   carry over is the confirming review (else `TICKET: RUN` again), and the line goes into the PR body once.

## Close after merge (`/ticket KAN-<n> close`)

A run is closed ticket by ticket: for each, `scripts/dev/gate start KAN-<n> <url>`, then the steps below
with `--pr <n>`; the gate knows the ticket by its seal among the PR's commits, whatever the title names.

1. `gh api 'repos/{owner}/{repo}/pulls/<n>' --jq '{merged, merged_at, merge_commit_sha, html_url}'`
   (REST; or the MCP tools). Not merged → stop and say so.
2. **Confirm CI** (KAN-619): `scripts/dev/gate close --pr <n>`, `<n>` the PR the ticket's In Review
   callout names (KAN-1052; the hook cannot read Notion). Without `--pr` it reads the active ticket's
   PR - the branch's if its title or branch names the ticket, else the one PR that does; several or
   none → it refuses and asks for `--pr <n>`. It refuses until that PR is merged, then reads
   the merged PR's checks (its head and its merge commit) and the latest completed nightly run of
   `test.yml` on `main`. A check that **failed** (exit 3, the jobs named): do **not** set Done — file
   a Bug ticket on the board (Status Backlog, the board's format) naming the failing job and the
   run, tell Anto, and stop; the ticket stays In Review. A check still running, a cancelled nightly
   run, or a nightly run that started before the merge is printed and does not hold the close — the
   Done callout then says the nightly run has not covered the merge yet. When `close` prints
   «merged by admin override, <check> was <state>» (a required check of `main`'s protection that
   was not green on the merged head, once KAN-626's protection is set), that line goes on the
   ticket as it stands.
3. **Confirm the deploy** (KAN-686), through Render's connector: `list_workspaces` (one workspace →
   pass its id as `workspaceId`; `select_workspace` is denied), `list_services` → the service named
   `dms-staging` (by name, never a stored id), `list_deploys` with `limit: 1`. Live and its commit is
   the merge commit or a later one on `main` → the ticket gets «deployed live as <short sha> at
   <finishedAt>». Failed (`build_failed`, `update_failed`, …) → name it with the last build and app
   log lines (`list_logs`, `type` build / app, a small `limit`) and file a Bug ticket, as a red
   check does. Still building, or an older commit live → say so; it does not hold the close. To
   learn only whether a deploy ended, `list_events` with `eventTypes: ["deploy_ended"]` is cheaper.
4. Ticket Status → **Done**; change the callout to `Done — merged <date> as <short sha>, PR #<n>`
   and the CI line to what `close` confirmed.
5. Close the loops: PRD status and Gap Analysis against the merged head, and anything else the
   ticket names — written directly, by the cheap path of step 7.2 (no page fetch): a new line
   under each anchor, `<date> · KAN-<n> · merged as <short sha>, PR #<n> · …` (the in-review
   line stays below it), and on each register row the ticket touched, `Cited head` → the merge
   commit. Say what each one changed, as in step 7. Then tell Anto the
   worktree can be removed. A cloud session has no worktree: the session can simply be archived.
