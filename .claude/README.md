# How Claude Code is set up for Nexotec

For Anto and any future developer. Claude does not load this file automatically — it opens it
when it needs to explain or change the setup.

The repository `amrvelj/nexotec` is **public for now** (Anto, 2026-11-13) and returns to private;
until then nothing the identAPI agreement's §5 or §12 covers enters it (`.claude/rules/vehicle-gateway.md`).

## What a rule file may contain (KAN-614)

`CLAUDE.md` loads in every session and a rule file whenever a matching file is read — in the
builder and again in every reviewer pass — so each line costs on every ticket. A rule file holds
**only what a session cannot learn from the code or from a failing test**:

- **A ruling a test enforces:** one line, naming the test. The test is the rule; the line is the
  pointer.
- **A ruling stated in Notion:** the ruling in a sentence and its ADR or PRD reference — never the
  reasoning, which lives at the reference.
- **An invariant a session would otherwise get wrong** (a trap the code does not show, an open
  question, "not built" where the code looks finished): kept, as short as it can be said.
- **Never:** ticket history («KAN-n because …»), what the code already says (routes, columns,
  function signatures), or a second copy of a PRD section.

Budget: a rule file at most **12,000 bytes**, `CLAUDE.md` at most **16,000 bytes** (and 200 lines);
`events.md` and `tests.md`, which load for nearly every service file and test, at most **4,000**; a
full-stack sales ticket at most **60,000 bytes** of rules in total and a one-file frontend fix
**15,000** (KAN-615). `scripts/dev/check`'s `config` lane runs `scripts/rule_budget.py check`,
which prints every file's size and the scenarios' totals and fails over any of these, with no
allowlist and no exception; under **3,000 bytes** of a scenario's headroom it prints a `WARN:` line and
still passes (KAN-1051) — split then, moving what another audience needs into a file the scenario
does not load. A file that outgrows its budget is split by sub-area, each part with
globs for its own files only — in the frontend, its module's folder (ADR-161) or a list of files in it.
`scripts/rule_budget.py scenarios` shows which rule files three typical tickets load, before and
after a change.

## The pieces and their jobs

| Piece | Loaded | Job |
|---|---|---|
| `CLAUDE.md` | every session | Rules true in every session. No build status. At most 200 lines. |
| `.claude/rules/*.md` | when Claude reads a file matching the rule's `paths` | Rulings for one area (UI, contact, vehicle, sales, …) |
| `.claude/skills/*/SKILL.md` | when invoked (`/ticket`, `/verify`, `/spec-review`, `/architect`, `/drift-audit`, `/staging-nightly`) | Workflows |
| `.claude/agents/reviewer.md` | when delegated to | Independent review with fresh context; cannot edit |
| `.claude/hooks/nexotec_hooks.py` | on events, via `settings.json` | Every gate and guard |
| `.claude/settings.json` | every session | Model and effort, permissions, hooks, env |
| `.claude/launch.json` | desktop preview | `nexotec-api` (:8000), `nexotec-frontend` (:5173), `nexotec-prototype` (:8123) |
| `.worktreeinclude` | worktree creation | Copies the gitignored `.env` into new worktrees |
| `scripts/dev/bootstrap` | once per checkout, and in every cloud session | Own `.venv`, `npm ci`, own test and dev databases, `.env`; re-installs from `pyproject.toml` when it is newer than `.venv/.nexotec-installed` or `uv pip check` finds a conflict with the pins (KAN-385) |
| `scripts/dev/cloud-postgres` | cloud sessions, from bootstrap and check | Starts the cloud machine's own Postgres 16 with the `dms` user, without crash safety (`fsync`, `full_page_writes`, `synchronous_commit` off: a throwaway test database; ADR-309, KAN-1015). Docker's Postgres on the Mac keeps its defaults |
| `scripts/dev/run-api` | desktop preview (`nexotec-api`) | Starts this checkout's uvicorn with the macOS library path set |
| `scripts/dev/check` | before every push | CI-equivalent lanes (pytest on one Postgres database per worker, KAN-627); records a pass for the exact tree, with the lanes left out, the test counts, each lane's seconds and the load average (KAN-1118). The backend lane runs the tests the diff can reach by the nightly coverage map on `ci/coverage-map`, or the whole suite and the reason where the map cannot tell; `--full` runs it all (KAN-1075, ADR-354; `scripts/coverage_map.py`). `npm ci` (when `package-lock.json` is newer than `node_modules`) and the `api-types` lane run first, alone (they rewrite what other lanes read); the `frontend` lane then runs beside the others, its output replayed after them (KAN-999); it takes the Playwright layout step (`dms layout`) when the diff touches the shell, the app's layout or that lane, and on `--full` (KAN-986, ADR-323). pytest runs one worker per core unless the memory free at the start holds fewer at 2 GiB a worker (it then says so), and a worker killed from outside is reported as likely out of memory, not as an ordinary failure (KAN-675). Before any lane that runs Python it compares the `.venv` with `pyproject.toml` (KAN-385): a marker older than `pyproject.toml` or a conflict `uv pip check` (else `pip check`) reports records a FAIL, runs no lane and names `scripts/dev/bootstrap` |
| `scripts/dev/gate` | any time | Gate status, ticket start/close, waivers; in a run of several tickets `seal` and `rebuild` (KAN-1306, «A run» below) |
| `scripts/dev/api-type` | any time | One schema or API path from the generated `schema.d.ts`, which is never read whole (KAN-618) |
| `scripts/dev/overlap` | `/ticket` step 3 (the plan's paths or globs) and step 6 (the branch's changes) | Which open PRs change the same files, with their ticket and head, and which add a revision to the same Alembic chain; REST only, file names only (never another PR's diff), never blocks, exit 0; `--json` for callers, `--selftest` in the `config` lane (KAN-684) |
| `scripts/dev/automerge` | `/ticket` step 7.3, once the hand-over is complete | `check`: by the merge base's copy of the rule, is every file the branch changes tooling, a test, a comment or a document (default-deny; the gates themselves, `tests/architecture/`, `alembic/`, `render.yaml`, dependencies, locales and the SPA's code always wait; a Python file elsewhere passes only when its syntax tree, docstrings included, is unchanged)? `enable <n>`: that, the hand-over complete and the PR's head this checkout's HEAD, then ready for review and GitHub's auto-merge (merge commit); branch protection still decides. `disarm <n>`: auto-merge off; the push gate refuses a push while it is on (KAN-1095, ADR-362) |
| `scripts/dev/usage-report` | on a Mac with the sessions' transcripts (not in a cloud session) | Claude usage per session from the local transcripts: tokens per agent, where the input went, the largest tool results; counts and file names only, no network (KAN-613) |

There is no `AGENTS.md` (only Claude Code works in this repository) and no `.mcp.json` (Notion
and Render come from claude.ai connectors, GitHub goes through `gh api` (REST only — KAN-155), screenshots through the desktop
preview). Add either only when a concrete need appears.

## The gates

Evidence is recorded against a **git tree hash** — the tree the working copy would produce if
everything were committed — in `<git dir>/nexotec-gates/state.json`, per worktree.

| Gate | Hook | Blocks when |
|---|---|---|
| Push | PreToolUse `Bash` | the working copy differs from HEAD, `scripts/dev/check` has not passed for HEAD's tree, the target is `main` (also `HEAD` while on `main`, `--all`, `--mirror`), the push is forced, or — after `git fetch origin main` — the pushed commit does not contain `origin/main` (KAN-683: landing is one at a time; the refusal names `git merge --no-edit origin/main` and `scripts/dev/check`), or the branch's open PR has auto-merge on (KAN-1095: GitHub keeps it armed across pushes; the refusal names `scripts/dev/automerge disarm <n>`; asked only of a GitHub remote, a failed lookup is a note). A failed fetch never blocks: the gate says so and judges by the last known `origin/main` |
| Evidence across a merge of main (KAN-683) | PostToolUse `Bash` (`git merge`/`pull`/`commit`), Stop | never blocks. On a merge commit at HEAD (or under the hook's evidence commit): when git reproduces it without conflict (`git merge-tree --write-tree`), its tree is git's own result, and `git diff origin/main...HEAD` is the same patch as the first parent's — byte-identical, or file by file the same `git patch-id --verbatim` (KAN-704, ADR-154: hunk offsets and blob ids ignored, every line compared as it is, whitespace included; recorded as `same: patch`) — the reviewer's PASS and the screenshot of the first parent's tree are recorded again for the merge's tree (`evidence-carried`, both shas). Otherwise nothing carries (`evidence-not-carried`, the reason) and the resolution is reviewed: for a merge of main (second parent on `origin/main`) whose first parent is the reviewed commit, `review-scope` and the re-review rule measure the **resolution** — git's own merge result, conflict markers included, against the merge commit — not every line main gained, and `review-scope` prints the `git diff` to brief. The check never carries: the tree is new. `/ticket KAN-n land` is the step that uses it. `gate status` stays read-only: no fetch, no carry |
| Hand-over | Stop | after a push in this session: no open PR for HEAD (a merged PR whose head is GitHub's «Update branch» merge on top of HEAD passes when only main came in between, each such merge being git's own result, and CI on that head was green; for that case only, the Stop hook first runs `git fetch origin main refs/pull/<n>/head` — KAN-116), a CI check that has already **failed** (a pending one does not hold it — KAN-619), no reviewer `VERDICT: PASS` for the final tree, no screenshot (or `no-visual` note) for it, or no Notion ticket update after the push. A branch with several tickets is asked for all of it per ticket («A run» below). `gate close` then refuses while the merged PR's checks or the latest nightly run on `main` are red — a nightly run that started before the merge does not cover it, so it is printed and does not refuse (KAN-886) — and prints «merged by admin override, <check> was <state>» for a check `main`'s protection requires that was not green on the merged head — `/ticket … close` puts it on the ticket (KAN-626) |
| Check status on the PR (KAN-625) | PostToolUse `Bash` (the push), Stop (again, while GitHub was not reached) | never blocks. After a push lands, the hook posts the commit status `nexotec/check` = `success` on each pushed commit whose tree equals the recorded pass, saying which lanes ran («frontend only» / «all lanes»), the tree and the test counts; no pass for that tree, no status. A commit whose message carries the evidence commit's trailer (KAN-647) gets nothing from the hook (`skipped-evidence-commit`): pr-light's evidence step alone judges it, so the two writers never meet on one commit (KAN-696). |
| | | Only the hook writes it: a typed `gh`/`curl` call to a commit-status or check-run write path is refused, whatever its context (a rail against the plain mistake, not a boundary: a path hidden in a variable or script is not seen). A refusal by GitHub is recorded (`gate status`: `PR status`) and reported, never worked around. |
| Check evidence commit (KAN-647) | PreToolUse `Bash` (a push the gates let through) | where the status write is refused (a cloud session, or a checkout whose last write GitHub refused with 403), the hook first adds one empty commit on HEAD's tree whose message carries the recorded pass (tree, lanes, lanes not run, counts) under the `Nexotec-Check-Evidence:` trailer; only for a tree with a recorded pass and a push of the current branch the gates let through, never two in a row. The tree does not change, so the review, the screenshot and the push gate still hold. A push that does not land has the commit dropped again; a push whose permission prompt is declined leaves it, unpushed, for the next push. The first step of `pr-light` (`.github/workflows/pr.yml`, KAN-909; the job alone holds `statuses: write`; not for forks; it runs the PR head's own copy of `evidence_verdict`, never the merge ref's) posts `nexotec/check` = `success` on a head that has one parent, is empty against it and names its own tree, saying it came from an evidence commit; `error` with the reason for a marked head that fails that; nothing otherwise. A typed `git commit`/`commit-tree` carrying the trailer is refused: inline, in a file, a template, a `<` redirect, piped in with the marker written in the command, or reused (`--amend`, `-C`/`-c`). A squash merge folds the evidence commit's message into the squash commit's (the repository's setting), trailer included; a run's PR is never squashed (ADR-403). Not signed, and judged by the PR's own copy of the rules (ADR-129). |
| | | Proven from a cloud session on 2026-11-13 (KAN-647, criterion 4): a real PR whose head is the hook's evidence commit got `nexotec/check` = `success` from `github-actions`, and a marked head naming a wrong tree got `error`. |
| Generated files | PreToolUse `Edit|Write`, `Read`, `Bash` | editing `schema.d.ts` or the built prototype HTML; reading `schema.d.ts`, `openapi.json` or `frontend/package-lock.json` whole (KAN-618) — a `Read` without a `limit` of at most 200 lines, and `cat`, `less`, `sed` without a bounded range or `head`/`tail` over 200 lines, are refused with a pointer to `scripts/dev/api-type` and `grep -n`. Not a `Read(...)` deny rule: Claude Code applies one to `grep` on the same path too |
| Applied migrations | PreToolUse `Edit|Write` | editing a migration file that exists on `origin/main` |
| Preserved files and the setup | PreToolUse `Edit|Write`, `Bash` | a write to a CLAUDE.md preserve-verbatim file, `.claude/hooks/`, `.claude/agents/`, `.claude/settings.json`, `.claude/settings.local.json` (it can carry allow rules and hooks too, KAN-881) or `scripts/dev/`: asks Anto in an attended permission mode (`default`, `acceptEdits`, `plan`); **denied** in every other mode (`auto`, `bypassPermissions`, `dontAsk`, an unknown or missing mode), with a message that says where the ticket goes (a note at its top, the property Yes, Status **Attended Session**; with no ticket, tell Anto in chat) — an unattended session never changes these files (KAN-255); the ticket then waits in the board Status **Attended Session** (ADR-281; «Changing the setup», below). **One approval per session for the setup (KAN-648):** `scripts/dev/gate approve-setup "<why>"` is asked once (an `ask` rule and the hook's own ask; denied outside the three attended modes and for the reviewer); once Anto says yes, the post-tool hook binds it to that session's id, and that session's writes to `.claude/hooks/`, `.claude/agents/`, `.claude/settings.json`, `.claude/settings.local.json` and `scripts/dev/` go through without a prompt while it runs in `default` or `acceptEdits` mode (not `plan`, which edits nothing unprompted). Subagents run under their session's id, so they share its approval (the read-only reviewer is refused regardless). The approval ends with the session: SessionEnd clears every approval in the checkout, and a new session's start clears every other session's — both fail safe, at worst asking once more; a resumed session keeps its own. Another session, and every unattended mode, is refused as before. `settings.json` holds no `ask` rule for those paths, so the hook is the one place that decides; the approval lookup therefore never fails open — a state file it cannot read means the write is asked about (or denied) as before. Preserved `app/core/` files keep asking on every write, and `git push` keeps its `ask` rule. `gate status` shows a standing approval on its `Setup` line |
| Commit | PreToolUse `Bash` | committing on `main`, or `--no-verify`; the first commit of a ticket while another ticket on the branch is not sealed (KAN-1306): the ticket is read from the typed message (`-m`, a here-document), else an `--amend` keeps the commit's own, else it is the active one, a `gate start` in the same command included |
| Wrong environment | PreToolUse `Bash` | executing another checkout's `.venv` |
| Notion writes | PreToolUse `mcp__…Notion…` | allows every Notion write without a prompt (Anto, 2026-10-11), except from the read-only `reviewer`, which is denied, and except `notion-update-page` with `replace_content` on a page that is neither the active ticket nor one this session created (the post-tool hook records what `notion-create-pages` returns): it rewrites the whole page from what the session fetched, so a parallel session's edit would silently disappear — the refusal names `update_content` and `insert_content` (KAN-685); a write to the active ticket, or to another ticket of the run, is recorded as that ticket's hand-over evidence. Claude says in one plain sentence which page changed and how (CLAUDE.md). Reads need no prompt either: `settings.json` allows the whole Notion server under both names it appears as (`mcp__claude_ai_Notion` on the Mac, `mcp__Notion` in a cloud session); the selftest holds the allow rules, the hook matcher and `notion_decision` to every name in `NOTION_SERVERS` (KAN-640). **A prompt that still appears is not the repository's (KAN-640):** none came from it in a scheduled cloud run (2026-11-11) or an attended cloud session (2026-12-07). Claude's docs (code.claude.com/docs/en/mcp, «Organization controls on connector tools», read 2026-12-07) name the one source no repository file can lift: a connector tool set to *ask* in the claude.ai organisation's controls prompts on every call, in `acceptEdits`, `auto` and `bypassPermissions` too, and allow rules do not skip it; Claude chat, Cowork and project threads follow the account's own connector settings (claude.ai/customize/connectors). `/mcp` in a terminal session shows which setting applies per tool |
| Render (KAN-686) | `settings.json` permissions, PreToolUse `mcp__…Render…` | the twelve read tools (`list_workspaces`, `list_services`, `get_service`, `list_deploys`, `get_deploy`, `list_events`, `list_logs`, `list_log_label_values`, `get_metrics`, `list_postgres_instances`, `get_postgres`, `query_render_postgres`) are allowed and every other tool of the connector is denied by name, under `mcp__Render` (cloud) and `mcp__claude_ai_Render` (the Mac — by the Notion connector's pattern, not yet read off a Mac session); the hook denies every non-read under any server name. The recorded tool list is `RENDER_TOOLS` in the hook; the selftest fails when one is in neither list. Rules: «Staging» below |
| Gate state | PreToolUse `Edit|Write`, `Bash` | writing `nexotec-gates/state.json`, recording a check result other than through `scripts/dev/check`, or waiving other than through `scripts/dev/gate waive` |
| Protected files via the shell | PreToolUse `Bash` | `sed -i`, `cp`, `mv`, `rm`, `tee`, `git mv`/`rm`/`restore`, redirects onto an applied migration or a generated file (denied), or onto a preserved file or the setup itself (asks Anto in an attended mode, denied otherwise — the row above). **Interpreters (KAN-700, KAN-642):** `python`/`python3`/`node`/`ruby`/`perl` with an inline program — `-c`, `-e`/`--eval`/`-p`, a here-string, or a here-document in the same command line (`python3 - <<'EOF'`, `cat > x.py <<'EOF' … python3 x.py`) — whose statement both names a guarded path (a literal, literals joined by `os.path.join`/`Path(…) / …`, or a variable bound to one earlier) and calls a write (`open(…, 'w'/'a'/'x'/'+')` — the mode in `open`'s own arguments — `write_text`, `os.remove`/`rename`/`replace`, `shutil.move`, `fs.writeFileSync` and kin, `File.write`, `FileUtils`, Perl `open(…, '>')`/`unlink`); a copy (`shutil.copy*`, `fs.copyFile*`, `FileUtils.cp`) writes only its destination — `dst=`, else its second positional argument (keyword arguments are not positional; `r'…'`, `f'…'`, `d := …`, `str(…)`, `Path(…)` and a path builder around a literal — `os.path.abspath(…)`, `Path(…).resolve()`, `path.resolve(…)` — seen through; Ruby's bracket-less call ends at `if`/`unless`/`rescue`/`and`/`or`), counted when the text shows it is one path (a literal, joined literals, a bound variable); a destination built at run time, or put together from parts (`'/tmp/bak/' + 'x'`, `path.resolve('/tmp', 'x')`), is no target — and a variable is bound only to one path. Python's `mode=` and Ruby's `mode:` count wherever they stand in `open`'s arguments. Also through `uv run`. Reading stays allowed, a copy's source included; a here-string beside `-c` is stdin, not the program. One statement that both reads a guarded file and writes elsewhere (`open('/tmp/x','w').write(open('app/core/auth.py').read())`) is taken as a write to it: split it in two. **Fixers (KAN-642):** `ruff format`, `ruff check --fix`/`--unsafe-fixes`/`--add-noqa`, `black`, `isort`, `prettier --write`, `eslint`/`oxlint --fix` — also through `npx`, `npm exec`, `uv run`, `python -m` — count as writing their operands, and a directory operand (`.` and none included) as writing the guarded tracked files below it that the tool handles, so `ruff format .` is refused for the applied migrations it would rewrite. A guard against accidents, not a sandbox — a rail against the plain mistake, not a boundary: a script file run by path, a path built at run time, a subprocess inside the program, `make` or `find -exec` are not seen beforehand; for preserved files the next row catches them after the command, for the rest nothing does |
| Preserved files by content (KAN-418) | PostToolUse `Bash`, `Edit|Write|MultiEdit|NotebookEdit`; PreToolUse `Bash` (the push) | after every Bash or edit call, each preserved file (CLAUDE.md «Preserve verbatim»: the list plus `app/core/outbox*.py`) is compared by content (`git hash-object` against `git ls-tree`) with main's version — at `origin/main` or at the merge-base with it, so main moving on is never a change on the branch — and with the versions Anto approved for the active ticket or another ticket of the branch. A difference (changed, added or deleted) blocks the call's result with a message once per content: put it back, or stop and ask Anto; in an unattended mode, stop and tell him. The push gate refuses a commit carrying one. **Approval:** a yes at the hook's own prompt for that very write (an Edit, or a shell write the hook asked about — tied by the tool-use id) records the content it left; or `scripts/dev/gate approve-preserved <file>` (an `ask` rule and the hook's own ask, showing the diff; denied unattended and for the reviewer) records the file as it is now. A later change needs a new approval; an approval belongs to its ticket. **Not covered:** it cannot undo a write; it does not see a file outside this checkout; without a fetched `origin/main` it is silent; approvals live in the gate state, which the hooks guard but cannot make tamper-proof; a fresh checkout of a branch that changes a preserved file asks for the approval again |
| Read-only reviewer | PreToolUse `Bash`, `Edit|Write`, `mcp__…Notion…` | the `reviewer` agent writing inside the checkout or to Notion, committing, fixing, updating snapshots or running `scripts/dev/check`; of the gate's subcommands it may run only `status`, `review-scope` and `selftest` (which writes only temporary repositories), and `git --version` / `git help` are allowed (KAN-896) |

Commands are parsed, not pattern-matched: quotes, here-documents (data such as commit messages — except in a
command line that runs an interpreter, where they are read as its program, KAN-700), `$(…)`,
subshells, pipes, `timeout`/`nohup`/`env` wrappers and `sh -c` are seen through, and a push in
the same command line as a commit, merge or switch is refused. Evidence only counts for the tree
it was recorded on: a reviewer verdict for the commit named on its `REVIEWED:` line (a
re-review's, which also names `RE-REVIEW OF: <previous sha>`, only when that commit is an ancestor
with a recorded review of the same ticket, or of the run for `TICKET: RUN`, and the range between them changes at most 150 lines and no preserved file,
migration or `public.py` — otherwise the verdict is recorded as refused; `scripts/dev/gate
review-scope <sha>` answers beforehand, KAN-620),
screenshots from the desktop preview / built-in browser (or a file under `.claude/evidence/`
registered with `scripts/dev/gate evidence screenshot`). Writers hold a lock, so hooks firing
at once never lose each other's events.

### A run: several tickets on one branch, one PR (KAN-1306, ADR-403)

A session given several tickets builds them on one branch and opens one PR; `/ticket`, «A run», has the
steps. What the gates hold is a record **per ticket**, read from the branch: a commit belongs to the
ticket whose number its subject starts with (a subject without one: to the ticket before it).

- **The seal.** `scripts/dev/gate seal KAN-n` asks for a reviewer PASS that read every commit of the ticket
  (its own review, or its slices together; the report's `TICKET:` and `SLICE FROM:` lines say what was
  read) and a screenshot or `no-visual` note, recorded while the ticket was active, of code that holds them all. Then it makes one empty commit
  carrying the `Nexotec-Ticket-Seal:` trailer: ticket, Notion page, tree, commits, review, what was shown.
  The tree does not change, so check, review and screenshot still hold. A typed commit with the trailer is
  refused like the evidence commit's; one that is not empty or names another tree is ordinary work. **A seal
  counts only in the checkout whose gate made it, or that took it over with `gate rebuild`;** a seal made round
  the gate proves nothing, and `rebuild` leaves out one that was committed in this checkout. A later commit of the ticket, or later FINDINGS on it, opens the seal again. Not
  signed (as ADR-129): a rail, not a boundary - `rebuild` trusts what the branch says, and prints it.
- **The hand-over of a run** needs, on top of PR, CI and push: every ticket sealed; the final PASS from the
  **confirming review** (`TICKET: RUN`), which a ticket's own PASS never replaces, even when it names the final commit; and for
  every ticket a write that sets its Status to In Review (or Done), after the push that first carried its last commit:
  a note or a picture put on its page while the run goes on hands nothing over. A parked ticket
  does not let the run stop, and its code may not stay on the branch. One ticket reviewed in slices needs the
  confirming review too.
- **A ticket taken off** has every commit undone by its exact revert, compared patch by patch; a revert that changes
  anything else leaves the ticket on the branch. It needs no seal, but a callout written on its page since then, and a
  Status there that is neither In Review nor Done. So does a ticket that was started on the branch and written to, and
  left no commit under its number here or on another branch (a `kan-<n>-parked` one does not count). Reverting a
  commit of main is the work of the ticket that does it.
- **A lost session.** `scripts/dev/gate rebuild` in a new checkout takes over the seals and registers their
  tickets; when the branch is on GitHub it registers the push too and opens the hand-over. The session start
  names the run and says when this is due (both fetch `origin/main` first where a cloud clone lacks it, and add it to that clone's `remote.origin.fetch` so that it stays current). On a detached HEAD, as a cloud session may start, `rebuild` asks for `git switch <branch>` first. Reviews and screenshots of a ticket without a seal are lost, and so
  is the confirming review. What was written to Notion comes back by reading each page: for a
  ticket taken over, a `notion-fetch` counts when the Status is In Review or Done, the callout names this
  branch's PR and the page was edited since the seal; for one that session had taken off, when the page was edited
  since and the Status is neither; for a ticket this checkout built, only its own write counts. Not rebuilt:
  Anto's approval of a preserved file, and commits that were never pushed.
- **Between two tickets,** after a push, a reply with a line `RUN GOES ON:` lets the session stop when every
  ticket but the active one is sealed, and the active one is not and was started after that push. The hand-over
  stays open.
- **Close:** ticket by ticket, `gate close --pr <n>`; the PR is recognised by the ticket's seal among its
  commits. The open hand-over ends with the last ticket this checkout knows.
- **A branch with one ticket** is judged as before, except that a ticket reviewed in slices needs the confirming
  review; that its review, a re-review and a waiver count only when they are that ticket's; that a ticket started on
  it and written to, with nothing built, owes its page a callout; and that a commit for another ticket waits for
  the seal.
- Unchanged: `scripts/dev/automerge` (a run merges itself only when every file in it would, ADR-362) and the push
  gate (one check for the pushed tree).

A soft reminder (one block per turn) fires when Claude claims "done" with uncommitted changes.
**Pausing for Anto:** after a push, the first stop attempt is blocked with the list of
what is missing — unless the ticket is parked for Anto (below) and is the only one on the branch. If Claude needs Anto's decision, it ends its reply with a line starting
`DECISION NEEDED:` and stops again; that second stop is let through. A ticket parked for a
business question — after the push, a write to the active ticket setting its Status to **Anto
Review** and a write of the question's callout (CLAUDE.md, ADR-126), the latest Status written being
Anto Review — is let through on the first stop (KAN-639). A ticket parked in **Attended Session** after a push
(no question, but Anto is needed at the desk; ADR-281 (5), KAN-1019) is let through the same way: the latest Status
written is Attended Session and one write holds the note's callout (what is left, why, branch and head). The hook's
denial of a preserved or setup edit outside an attended mode says where such a ticket goes, and the `Mode` line of
`scripts/dev/gate status` prints the permission mode the Bash hook was last told (a subagent's call counts; the session start prints
it too when its event carries one). Only this session's writes to the ticket of the push
being handed over count: a later session in the worktree, or another ticket's hand-over, is gated as before. Either way the missing items show
as `OPEN HAND-OVER` at every session start and in `scripts/dev/gate status` — and gate the next
session in that worktree — until a hand-over completes. `scripts/dev/gate close` (after the
merge) clears it; `close --abandon` drops a ticket without a merge and asks Anto.
**Waivers:** `scripts/dev/gate waive <ci|review|screenshot|notion|all> "<reason>"` asks Anto,
is bound to the current tree and to the active ticket (`ci` to the PR), and must be stated in Claude's reply. In a
run, `waive review` for a ticket that is sealed already waives the confirming review; `all` waives every gate of the
active ticket, every ticket's Notion update, CI and the confirming review - each ticket is still sealed. Claude Code
releases a stop gate after eight blocks in a row without progress, so no session can be trapped. A hook that
crashes never blocks (fail-open with a message); a missing hook script exits 0.

`scripts/dev/gate status` prints what the push and the hand-over would say right now, and on its
`Venv` line the installed `cryptography`, `webauthn`, `argon2-cffi` and `pyotp` beside the check
result, with `STALE` when `pyproject.toml` is newer than the last install (KAN-385).

## One-time machine setup (macOS)

- `brew install gh uv pango`, then `gh auth login`; Docker Desktop running.
- **Pango** is the system library WeasyPrint (PDFs) needs; without it nothing that imports the
  app runs. Homebrew on Apple Silicon keeps it in `/opt/homebrew/lib`, which macOS does not
  search, so `bootstrap`, `check`, the session hook and `scripts/dev/run-api` (what the
  preview's `nexotec-api` starts) set `DYLD_FALLBACK_LIBRARY_PATH` themselves. It cannot go
  in `launch.json`'s `env`: the desktop app starts preview servers through a launcher signed
  with the hardened runtime, which strips every `DYLD_*` variable before uvicorn sees it
  (KAN-109). A shell of your own needs the same prefix for app commands:
  `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib:/usr/local/lib:/usr/lib .venv/bin/…`, or
  `scripts/dev/run-api` for the API.
- **Port 5432 must be free for the project's Docker database.** Another Postgres on it (for
  example the postgresql.org installer, `/Library/PostgreSQL/<version>`, which starts at boot)
  makes bootstrap stop with "the user dms was rejected". Stop it:
  `sudo launchctl bootout system/<label>` and `sudo launchctl disable system/<label>`, with
  the label from `plutil -extract Label raw /Library/LaunchDaemons/postgresql-<version>.plist`.

## Worktrees and the main checkout

- Code work happens in worktree sessions (desktop app, worktree option) or in cloud sessions
  (next section). The main checkout stays
  on `main` and clean; a background hook fast-forwards it at session start.
- Each checkout gets its own `.venv` (an editable install points at the checkout it was built
  from — a borrowed `.venv` runs another checkout's code), its own test database
  `dms_test_<checkout>` and, in a worktree, its own dev database `dms_dev_<checkout>`: a copy of
  the main checkout's `dms_platform` (users and data included, so the preview can log in),
  migrated to the branch's heads. `scripts/dev/bootstrap --reset-dev-db` copies it again.
  Every session puts its checkout's `.venv/bin` first on PATH and points `pytest` at its test
  database from the start, so bootstrapping mid-session needs no restart.
- The Docker Compose project is pinned to `nexotec`, so a worktree never starts a second
  Postgres. Only one session can run the desktop preview at a time: CORS and the frontend's API
  base URL are fixed to ports 5173 and 8000 — stop Docker's `app` container
  (`docker compose stop app worker`) before starting the preview. Logged-in screens need a user
  in `dms_platform` and a working local log-in: Nexotec's own (D-A-07, KAN-196) — seed one with
  `DMS_SEED_DEMO_PASSWORD=… python scripts/seed_staging_demo.py`, or read an invitation link out
  of the API log (the `logging` mail sender). A worktree's dev database is copied from
  `dms_platform`, so it has whatever users that has.

## Cloud sessions

Start one from the desktop app or claude.ai/code with the environment set to **Cloud**, or from
the phone's Code tab: repository `amrvelj/nexotec`, branch `main`, then `/ticket KAN-n`. The
session clones the repository from GitHub, so CLAUDE.md, the rules, the skills, the reviewer
and the hooks apply exactly as on the Mac. It works on its own fresh copy, as isolated as a
worktree, so ticket work runs there; afterwards there is no worktree to remove — archive the
session. Several can run at once, each on its own machine, with the Mac closed.

- `scripts/dev/bootstrap` runs in every cloud session, because each starts fresh. There is no
  Docker daemon there: bootstrap first starts the machine's own PostgreSQL 16 and creates the
  `dms` user (`scripts/dev/cloud-postgres`), and `scripts/dev/check` starts it again when a
  paused machine has lost it.
- There is no desktop preview. The screenshot step starts the API and the frontend in the
  background and captures with `npx playwright screenshot`, which the gate records.
- The Drive folder (UI prototype, auto-i-dat PDFs) is out of reach: tickets that need it run on
  the Mac.
- Notion comes from the same claude.ai connector, but its server is named `mcp__Notion` here
  (`mcp__claude_ai_Notion` on the Mac) and its tools are deferred: an agent with a `tools:` list
  needs both names and `ToolSearch` to reach it (KAN-695). `gh` is pre-installed and authenticated
  through the cloud's GitHub proxy, which refuses GraphQL (`gh pr view`, `gh pr checks`,
  `gh pr create`): the gates and `/ticket` use `gh api` REST calls, which work here and on the
  Mac. The weekly `/drift-audit` routine is a cloud session too.
- Staging is read through Render's connector (`mcp__Render` here), under the rules in «Staging»
  below: the reads are allowed without a prompt, every tool that changes Render is denied.

## Staging (KAN-686; Anto, 2026-11-13; ADR-155)

Sessions may read staging — the service `dms-staging`, its deploys, events, logs and metrics, and
the staging database through `query_render_postgres` (Render runs every query in a read-only
transaction) — and never change it.

- **What SQL is for:** a check a ticket's exit criterion names, or diagnosing a failure. Nothing else.
- **A query result never enters the repository, a commit message, a PR, an issue or a rule file**
  (the repository and its PRs are public for now). Counts and yes/no go to the Notion ticket; rows
  only when the ticket asks for them and they hold no provider data.
- **Provider-derived tables are counted, never listed:** the seen-variant store, a cache of what
  lookups returned (`store_seen_variants`, ADR-112: `vehicle_brand`, `vehicle_model_group`,
  `vehicle_model_variant`, `vehicle_variant_provider_code`, `vehicle_provider_entity_ref`) and what is
  stored with a variant (`vehicle_variant_price`, `vehicle_type_approval`,
  `vehicle_model_variant_type_approval`, `vehicle_model_variant_energy_rating`,
  `vehicle_model_variant_energy_label`); the per-tenant catalogue mirror (`vehicle_colour_cache`,
  `vehicle_tyre_spec_cache`, `vehicle_image_ref`, `vehicle_variant_option`,
  `vehicle_variant_option_equipment_feature`, `vehicle_variant_option_relation`,
  `vehicle_variant_option_provider_code`); the detail and lookup caches (`vehicle_variant_detail_state`,
  `vehicle_plate_lookup_cache`); the call log (`integration_call_log`, `integration_call_payload`); the
  provider captions (`integration_provider_caption`, `integration_provider_caption_fetch`); and the
  valuation's provider quotes (`valuation_provider_quote`). A table not named here that holds what a
  provider delivered is counted too: when in doubt, count.
- **A session never changes staging:** a deploy is triggered by a merge; a data correction goes
  through the API as a platform_admin. No agent login on staging (§3, §8: personal logins). The one
  exception is Nexotec's own test Betrieb «Claude Testgarage AG» (KAN-962, ADR-310): its three users
  sign in, the unattended run sells and repairs in it and resets it through staging's deploy hook,
  and the recorded drives click through it; the nightly run does both (KAN-1177, ADR-367).
- **Resolve by name, at run time:** `list_workspaces` (one workspace → pass its id as `workspaceId`;
  `select_workspace` is denied), the service named `dms-staging`, the Postgres instance from
  `list_postgres_instances`. No id goes into the repository.
- **Cost:** `list_deploys` returns each commit's whole message (a squash merge runs to thousands of
  words): ask for `limit: 1`; `list_events` with `deploy_ended` when the status alone is enough.
- The application's rule is unchanged: provider data is never exposed through an MCP server
  (`.claude/rules/vehicle-gateway.md`, `test_no_mcp_server.py`). This ruling is about the tooling.

## Changing the setup

- Hooks run from the checkout the session started in (`$CLAUDE_PROJECT_DIR`), and settings come
  from its `.claude/settings.json`. The hook script is re-read on every call, so an edit to
  `.claude/hooks/` acts at once in the session that made it. Edits to `.claude/hooks/`, `.claude/settings.json`,
  `.claude/agents/` and `scripts/dev/` therefore ask Anto, and only an attended session
  (`default`, `acceptEdits` or `plan` mode) can make them: in `auto`, `bypassPermissions` or
  `dontAsk` the hook denies the edit (KAN-255). A session working a setup ticket runs
  `scripts/dev/gate approve-setup "<why>"` first: one prompt instead of one per edit (KAN-648). Everyone else gets a change
  once it is merged and their checkout is up to date.
- **Where the gates do not run (KAN-1093).** In a **cloud thread** of a claude.ai project, Claude Code applies none of a
  repository's `.claude/settings.json` hooks, permission rules or `env`, however many repositories the project has
  (code.claude.com/docs/en/settings, «Settings in cloud sessions», read 2026-12-13). Its CLAUDE.md, `.claude/rules/`,
  skills and agents still load, so `/ticket` itself runs, but there is no push gate, no evidence commit and no recorded
  verdict. `--add-dir` brings no hooks either (its settings give plugin keys only; code.claude.com/docs/en/permissions).
  `/ticket` therefore pushes nothing without the status block the SessionStart hook prints (its «1. Preconditions»). A
  single-repository cloud session or a desk session starts inside the checkout and has every gate; so does a thread
  run on Anto's own computer through Remote Control, which uses that machine's Claude Code settings, hooks included
  (code.claude.com/docs/en/claude-projects, «Run a thread on your own computer»). **So ticket work that pushes runs
  in a single-repository cloud session (claude.ai/code with the repository selected) or at Anto's desk, never in a
  project thread; threads stay for questions, planning and Notion work** (Anto, 2026-12-15, KAN-1093 option A).
- **Where such work waits (ADR-281; Anto, 2026-12-05).** A ticket that needs one of these edits or an edit to a
  preserved file, Anto's sign-in, password or click in another system, or that he asked to watch, and that holds no
  question, has the board Status **Attended Session** and the property «Attended Session» = Yes. Only Anto starts
  it: at the desk, where `/ticket` builds all of it in an attended mode, or in words in a session that is not attended
  (a cloud session, a project thread), where `/ticket` builds only the parts that need no desk and puts the ticket
  back in the Status for the rest (his ruling of 2026-12-05) - in a project thread, which pushes nothing (KAN-1093),
  that build happens in a cloud session the thread hands the plan to. No scheduled run picks it (the daily
  runs carry that rule in their own prompts, which are not in the repository). **Anto Review** holds questions
  only. How a session parks a ticket there: `/ticket`, «3. Re-verify, then plan», **Needs Anto at the desk**.
- `scripts/dev/check` runs the `config` lane whenever `.claude/`, `CLAUDE.md`, `scripts/dev/` or
  the rule budget's script or test change, and on any diff that deletes or renames a tracked file
  (KAN-705, KAN-822): JSON validity, hook selftest, frontmatter, the CLAUDE.md line budget, the
  rule budget (`scripts/rule_budget.py check`, top of this file), the rule-glob guard
  (`tests/architecture/test_rule_globs_match_a_file.py`), and `tests/test_dev_check_lanes.py` —
  the check's own lane choice, which a diff touching only `scripts/dev/` would otherwise never run
  (KAN-732). The config lane needs the `.venv` for it. A `frontend/` change that does not run the
  backend lane runs the `cross-tree` lane: the backend tests that read `frontend/`, found by
  scanning `tests/` and the `tests/` and `scripts/` modules they import; a `tests/` file the SPA's
  own tests read (the refusal twin) runs the `frontend` lane (KAN-530).
- Rule files carry a maintainer note (an HTML comment, stripped before Claude sees it) naming
  their Notion sources and the commit they were verified against. `/drift-audit` compares them
  weekly with Notion and the code and files tickets for what drifted.
- Model: `claude-opus-5-5` at `effortLevel: medium` (KAN-621). `/architect` and `/spec-review`
  run at `high` (`effort:` in their frontmatter, for the turn that invokes them), and `/ticket`
  plans at `high` through the `Plan` agent for the cases it lists; the reviewer runs at `high`
  (KAN-620). `CLAUDE_CODE_EFFORT_LEVEL`, when set, overrides all of these. Upgrading is a
  deliberate one-line change.

## Weekly routine

Code tab → Routines → New routine → **Cloud** → repository `amrvelj/nexotec`, weekly on Monday
07:07, instructions `/drift-audit`, connectors: Notion only.

## Nightly staging test (KAN-1177)

A scheduled task starts a fresh cloud session every night at about 01:41 Zurich, repository
`amrvelj/nexotec` on `main`, in the environment that holds `DMS_TEST_BETRIEB_*_PASSWORD` and
`DMS_STAGING_DEPLOY_HOOK_URL`, instructions `/staging-nightly`, connectors: Notion only. It runs the
unattended run and every recorded drive on staging (up to two staging deploys a night, for the
test Betrieb's reset), asks for the reset again after the drives so the robot after each merge
(KAN-1171, ADR-376) finds a fresh Betrieb, looks at each step's screenshot and files what it finds straight into Backlog as
«[Staging test]» tickets, at most five a night, with one line a night on the Notion page «Nightly
staging test: log». Before it touches staging a session stops when its night is already over, and
claims the test Betrieb on the page «Nightly staging test: running now», so two sessions never run
there at once (KAN-1647). Its limits are in the skill; ADR-367 as amended records the design.
