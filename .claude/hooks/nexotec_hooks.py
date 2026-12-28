#!/usr/bin/env python3
"""Nexotec's Claude Code hooks and the `scripts/dev/gate` command line.

One file on purpose: every gate reads and writes the same state, and one file
is easier to review than eight. Standard library only, Python 3.8+, because
hooks run with whatever `python3` the machine has, not the project's .venv.

How the gates stay exact
------------------------
"Green", "reviewed" and "screenshotted" are recorded against a git TREE hash:
the tree the working copy would produce if everything in it were committed.
A push is only allowed when the local check passed for exactly the tree being
pushed, and the hand-over only passes when the review and the screenshot are
for that same tree. Any later edit, rebase or merge changes the tree and so
invalidates the evidence. Nothing here trusts a timestamp alone.

State lives in `<git dir>/nexotec-gates/state.json` - per worktree, never
committed, removed with the worktree. Writers hold `state.lock` (flock), so
hooks that fire at the same moment never lose each other's events.

Shell commands are parsed, not pattern-matched: quotes, here-documents,
`$(...)`, subshells, pipes, wrappers such as `timeout`/`nohup`/`env`, and
`sh -c` scripts are seen through, so a push or a write cannot hide in an
unusual shape - and text inside a commit message is never taken for a command.

Subcommands (hooks)            | CLI (`scripts/dev/gate <cmd>`)
-------------------------------+---------------------------------------------
session-start  (SessionStart)  | start KAN-n <notion url|id>   active ticket
session-sync   (async)         | status                        what gates want
pre-bash       (PreToolUse)    | waive <gate> "<reason>"       (asks Anto)
pre-edit       (PreToolUse)    | no-visual "<why>"             no screen exists
pre-read       (PreToolUse)    |
pre-notion     (PreToolUse)    | evidence screenshot <file>    register a file
pre-render     (PreToolUse)    | review-scope <sha>            re-review allowed?
post-tool      (PostToolUse)   | close [--abandon]             after the merge
subagent-stop  (SubagentStop)  | fingerprint / stamp-checks    used by check
stop           (Stop)          | selftest                      used by check

Failure policy: an internal error in a hook never blocks work (exit 1, which
Claude Code treats as a non-blocking error, with the traceback on stderr). A
gate that cannot decide says so in its reason.

The gate state is written only by these hooks and `scripts/dev/gate`: writes
to it, direct `stamp-checks` calls and direct `cli waive` calls are denied.
"""

import contextlib
import datetime
import glob
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import socket
import subprocess
import urllib.parse
import sys
import tempfile
import traceback

try:
    import fcntl
except ImportError:  # pragma: no cover - not on macOS or Linux
    fcntl = None

# --------------------------------------------------------------------------
# Constants - the few facts about the project the gates need
# --------------------------------------------------------------------------

GENERATED_FILES = {
    "frontend/apps/dms/src/api/schema.d.ts": (
        "schema.d.ts is generated from the backend's OpenAPI schema (KAN-35). "
        "Change the backend model or schema instead, then run "
        "`make generate-frontend-types`."
    ),
}
# KAN-618: generated files far larger than a context window. The `Read` hook (`pre-read`) and the
# pre-bash hook refuse printing them whole - a lookup or `grep -n` instead. Not a `Read(...)` deny
# rule in settings.json: Claude Code applies one to `grep` on the same path too.
WHOLE_READ_GUARDED = {
    "frontend/apps/dms/src/api/schema.d.ts": "~800 KB of generated API types",
    "frontend/apps/dms/openapi.json": "the generated OpenAPI document",
    "frontend/package-lock.json": "~120 KB of lockfile",
}
WHOLE_READ_MAX_LINES = 200
GENERATED_SUFFIXES = {
    "nexotec-prototype.html": (
        "nexotec-prototype.html is a built file, and the prototype is maintained from the spec side "
        "(.claude/rules/ui.md)."
    ),
}
MIGRATIONS_DIR = "alembic/versions/"
MAIN_BRANCHES = ("main", "master")
# CLAUDE.md "Preserve verbatim" - writes ask Anto, whichever tool makes them.
PRESERVED_FILES = (
    "app/core/tenancy.py", "app/core/auth.py", "app/core/uuid7.py", "app/core/base.py",
    "app/core/concurrency.py", "app/core/idempotency.py", "app/core/pagination.py",
    "app/core/errors.py", "app/core/schemas.py", "app/core/audit.py", "app/core/consumer.py",
    "app/core/processed_event_model.py", "app/core/types.py", "app/core/config.py",
)
PRESERVED_PATTERN = re.compile(r"^app/core/outbox[^/]*\.py$")
# The gates themselves - a change to them asks Anto.
SETUP_PREFIXES = (".claude/hooks/", ".claude/agents/", "scripts/dev/")
# settings.local.json is read by Claude Code too and can add allow rules and hooks (KAN-881)
SETUP_FILES = (".claude/settings.json", ".claude/settings.local.json")
# "Nexotec Kanban Board": its database id and its data source id.
KANBAN_IDS = {"3cf3e79334dd80f69bb8c2e6a19481ef", "3cf3e79334dd805c9017000b5a24915f"}
# Writes to the active ticket's page count as its hand-over evidence (PostToolUse).
NOTION_TICKET_WRITES = ("notion-update-page", "notion-create-comment")
NOTION_READ_PREFIXES = (
    "notion-fetch", "notion-search", "notion-query", "notion-get", "notion-list",
    "notion-ai-search", "notion-read", "notion-download", "notion-check",
    "notion-show", "notion-wait",
)
# Render's connector (KAN-686; Anto, 2026-11-13: sessions may read staging, read-only SQL included).
# Every tool the connector offers, recorded from a cloud session on 2026-11-13. settings.json allows
# the reads and denies every other tool by name under each server name; the selftest fails when a
# recorded tool is in neither list, and the pre-render hook denies any Render tool not a read, under
# whatever name the server appears (a third name would otherwise reach the default permission flow).
RENDER_READ_TOOLS = (
    "list_workspaces", "list_services", "get_service", "list_deploys", "get_deploy", "list_events", "list_logs",
    "list_log_label_values", "get_metrics", "list_postgres_instances", "get_postgres", "query_render_postgres",
)
RENDER_TOOLS = RENDER_READ_TOOLS + (
    "approve_blueprint", "cancel_flow_run", "create_blueprint", "create_cron_job", "create_key_value",
    "create_postgres", "create_static_site", "create_web_service", "create_workflow", "create_workflow_version",
    "get_blueprint", "get_flow", "get_flow_run", "get_flow_run_results", "get_flow_run_step", "get_key_value",
    "get_selected_workspace", "get_workflow", "get_workflow_run", "get_workflow_run_results", "get_workflow_task",
    "get_workflow_version", "list_flow_run_steps", "list_flow_runs", "list_flows", "list_key_value",
    "list_workflow_runs", "list_workflow_tasks", "list_workflow_versions", "list_workflows", "plan_blueprint",
    "select_workspace", "start_flow_run", "trigger_deploy", "update_blueprint", "update_environment_variables",
)
# `mcp__Render` in a cloud session (seen 2026-11-13); `mcp__claude_ai_Render` on the Mac by the Notion
# connector's pattern - not yet read off a Mac session (KAN-686).
RENDER_SERVERS = ("mcp__Render", "mcp__claude_ai_Render")
# Screenshots count as evidence only from the desktop preview / built-in browser.
PREVIEW_TOOLS = ("claude_preview", "claude_browser")
COMPLETION_CLAIM = re.compile(
    r"\b(done|fixed|finished|completed?|shipped|merged|ready for review|"
    r"fertig|erledigt|abgeschlossen)\b",
    re.IGNORECASE,
)
REVIEW_VERDICT = re.compile(r"VERDICT:\s*(PASS|FINDINGS)", re.IGNORECASE)
REVIEWED_COMMIT = re.compile(r"REVIEWED:\s*`?([0-9a-fA-F]{7,40})\b")
# The commit status that carries a session's check result to the PR (KAN-625). GitHub cuts a
# status description at 140 characters.
CHECK_STATUS_CONTEXT = "nexotec/check"
CHECK_STATUS_MAX = 140
# A re-review (KAN-620) names the commit the previous review ruled on. It is narrow, so it is
# allowed only for a small range that touches nothing a full review must see. The marker is a
# line of its own, as reviewer.md writes it: prose that says "re-review of <sha>" is not one.
REREVIEW_OF = re.compile(r"^\W{0,4}RE-REVIEW OF:\W{0,4}([0-9a-fA-F]{7,40})\b", re.MULTILINE)
REREVIEW_MAX_LINES = 150
# After a push, a stop that needs Anto's decision says so with this marker.
DECISION_NEEDED = re.compile(r"^\W{0,6}decision needed\W{0,3}:", re.IGNORECASE | re.MULTILINE)
PG_HOST, PG_PORT = "localhost", 5432

# --------------------------------------------------------------------------
# Small utilities
# --------------------------------------------------------------------------


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def run(cmd, cwd=None, env=None, timeout=30, stdin=None):
    """Run a command, `stdin` (text) on its standard input; return (returncode, stdout). Never raises for a
    non-zero exit."""
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=timeout,
            **({"input": stdin} if stdin is not None else {}),
        )
        return proc.returncode, proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def git(cwd, *args, **kw):
    return run(["git"] + list(args), cwd=cwd, **kw)


def toplevel(cwd):
    if not cwd or not os.path.isdir(cwd):
        return None
    rc, out = git(cwd, "rev-parse", "--show-toplevel")
    return out if rc == 0 and out else None


def git_dir(root):
    rc, out = git(root, "rev-parse", "--absolute-git-dir")
    return out if rc == 0 else None


def common_dir(root):
    rc, out = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return out if rc == 0 else None


def current_branch(root):
    rc, out = git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    return out if rc == 0 else None


def head_tree(root):
    rc, out = git(root, "rev-parse", "HEAD^{tree}")
    return out if rc == 0 else None


def head_commit(root):
    rc, out = git(root, "rev-parse", "HEAD")
    return out if rc == 0 else None


def is_worktree(root):
    gd, cd = git_dir(root), common_dir(root)
    return bool(gd and cd and os.path.normpath(gd) != os.path.normpath(cd))


def main_checkout(root):
    cd = common_dir(root)
    return os.path.dirname(cd) if cd else None


def fingerprint(root):
    """Tree hash of the working copy as if everything (tracked + untracked,
    minus ignored) were committed. Uses a throwaway index, so the real index
    and the working copy are never touched."""
    gd = git_dir(root)
    if not gd:
        return None
    fd, tmp_index = tempfile.mkstemp(prefix="nexotec-fp-", suffix=".index")
    os.close(fd)
    try:
        real_index = os.path.join(gd, "index")
        if os.path.exists(real_index):
            shutil.copyfile(real_index, tmp_index)  # keeps stat caches: fast
        else:
            os.remove(tmp_index)
        env = dict(os.environ, GIT_INDEX_FILE=tmp_index)
        rc, _ = run(["git", "add", "-A"], cwd=root, env=env, timeout=120)
        if rc != 0:
            return None
        rc, tree = run(["git", "write-tree"], cwd=root, env=env)
        return tree if rc == 0 else None
    finally:
        for path in (tmp_index, tmp_index + ".lock"):
            try:
                os.remove(path)
            except OSError:
                pass


def status_lines(root):
    """`git status --porcelain` lines, leading status columns intact."""
    try:
        out = subprocess.run(["git", "status", "--porcelain"], cwd=root, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line for line in out.splitlines() if line.strip()]


def slug(text):
    s = re.sub(r"[^a-z0-9_]+", "_", (text or "").lower()).strip("_")
    return s or "x"


def worktree_slug(root):
    return "root" if not is_worktree(root) else slug(os.path.basename(root))[:40]


def test_db_name(root):
    return "dms_test_" + worktree_slug(root)


def test_db_url(root):
    return "postgresql+psycopg://dms:dms@{}:{}/{}".format(PG_HOST, PG_PORT, test_db_name(root))


def postgres_reachable(timeout=0.3):
    try:
        with socket.create_connection((PG_HOST, PG_PORT), timeout=timeout):
            return True
    except OSError:
        return False


UUID_RE = re.compile(r"(?<![0-9a-fA-F])([0-9a-fA-F]{8})-([0-9a-fA-F]{4})-([0-9a-fA-F]{4})-"
                     r"([0-9a-fA-F]{4})-([0-9a-fA-F]{12})(?![0-9a-fA-F])")
HEX32_RE = re.compile(r"(?<![0-9a-fA-F])([0-9a-fA-F]{32})(?![0-9a-fA-F])")


def notion_id(value):
    """Normalise a Notion page/database id or URL to 32 lowercase hex chars.
    The first id wins: in a page URL the page id comes before any ?v= view id."""
    if not isinstance(value, str):
        return None
    m = UUID_RE.search(value)
    if m:
        return "".join(m.groups()).lower()
    m = HEX32_RE.search(value)
    return m.group(1).lower() if m else None


def all_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            for s in all_strings(v):
                yield s
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            for s in all_strings(v):
                yield s


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------


def state_path(root):
    gd = git_dir(root)
    if not gd:
        return None
    d = os.path.join(gd, "nexotec-gates")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "state.json")


@contextlib.contextmanager
def state_lock(root):
    """Serialise read-modify-write of the state between concurrent hooks."""
    path = state_path(root)
    if not path or fcntl is None:
        yield
        return
    fh = open(os.path.join(os.path.dirname(path), "state.lock"), "a")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        fh.close()  # closing the file releases the lock


def load_state(root):
    path = state_path(root)
    if path and os.path.exists(path):
        try:
            with open(path) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            pass
    return {}


def save_state(root, state):
    path = state_path(root)
    if not path:
        return
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".state-")
    with os.fdopen(fd, "w") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


EVENTS_MAX = 1000  # a run of twenty tickets records several hundred (KAN-1306)


def update_state(root, change):
    """Apply `change(state)` under the lock and save; returns what `change` returns."""
    with state_lock(root):
        state = load_state(root)
        result = change(state)
        events_list = state.get("events")
        if isinstance(events_list, list):
            del events_list[:-EVENTS_MAX]  # keep the file small
        save_state(root, state)
        return result


def append_event(root, kind, **fields):
    fields.update({"kind": kind, "at": now()})
    update_state(root, lambda state: state.setdefault("events", []).append(fields))


def events(state, kind):
    return [e for e in state.get("events", []) if e.get("kind") == kind]


def latest(items, **match):
    for item in reversed(items):
        if all(item.get(k) == v for k, v in match.items()):
            return item
    return None


def handover_open(state):
    """The latest `handover-open` event that no `handover-complete` followed, or None."""
    for e in reversed(state.get("events", [])):
        if e.get("kind") == "handover-complete":
            return None
        if e.get("kind") == "handover-open":
            return e
    return None


# --------------------------------------------------------------------------
# Hook I/O
# --------------------------------------------------------------------------


def read_input():
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def emit(obj):
    sys.stdout.write(json.dumps(obj))
    sys.stdout.flush()


def pre_decision(decision, reason):
    emit({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }})


def root_from(data):
    return toplevel(data.get("cwd") or os.getcwd())


# --------------------------------------------------------------------------
# Reading shell commands
# --------------------------------------------------------------------------

HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
SEPARATOR_CHARS = "\n;&|()"
WRITE_REDIRECTS = (">", ">>", ">|", "&>", "&>>", "<>")
SHELLS = ("bash", "sh", "zsh", "dash")
RESERVED_WORDS = ("!", "{", "}", "then", "do", "else", "elif", "if", "while", "until", "fi", "done", "esac",
                  "exec", "command", "builtin", "nohup", "noglob", "sudo")


def strip_heredocs(command):
    """Drop here-document bodies: their lines are data (commit messages), not commands."""
    out, pending = [], []
    for line in (command or "").split("\n"):
        if pending:
            strip_tabs, delim = pending[0]
            if (line.lstrip("\t") if strip_tabs else line) == delim:
                pending.pop(0)
            continue
        out.append(line)
        for m in HEREDOC_RE.finditer(line):
            pending.append((m.group(1) == "-", m.group(3)))
    return "\n".join(out)


def matching_paren(text, open_idx):
    """Index of the `)` that closes the `(` at `open_idx` (quotes respected)."""
    depth, i, n = 0, open_idx, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            j = text.find("'", i + 1)
            i = n if j == -1 else j + 1
            continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\":
                    i += 2
                    continue
                if text.startswith("$(", i):
                    i = matching_paren(text, i + 1) + 1
                    continue
                i += 1
            i += 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def split_commands(text):
    """Split shell text into simple commands: a list of (words, redirects), where
    redirects is a list of (operator, target). Operators outside quotes separate
    commands; `$(...)` and backquotes become commands of their own and leave a
    placeholder in the word that contained them."""
    commands = []
    state = {"words": [], "redirects": [], "word": None, "redirect": None}

    def add(chars):
        state["word"] = (state["word"] or "") + chars

    def finish_word():
        if state["word"] is not None:
            if state["redirect"]:
                if state["redirect"] != "heredoc":
                    state["redirects"].append((state["redirect"], state["word"]))
                state["redirect"] = None
            else:
                state["words"].append(state["word"])
            state["word"] = None

    def finish_command():
        finish_word()
        if state["words"] or state["redirects"]:
            commands.append((state["words"], state["redirects"]))
        state["words"], state["redirects"], state["redirect"] = [], [], None

    def substitution(start, inner_start, end):
        commands.extend(split_commands(text[inner_start:end]))
        return end + 1

    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            if text[i + 1] != "\n":
                add(text[i + 1])
            i += 2
            continue
        if c == "'":
            j = text.find("'", i + 1)
            j = n if j == -1 else j
            add(text[i + 1:j])
            i = j + 1
            continue
        if c == '"':
            i += 1
            buf = ""
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n and text[i + 1] in '"\\$`\n':
                    buf += text[i + 1]
                    i += 2
                    continue
                if text.startswith("$(", i) and not text.startswith("$((", i):
                    i = substitution(i, i + 2, matching_paren(text, i + 1))
                    buf += "$(...)"
                    continue
                if text[i] == "`":
                    j = text.find("`", i + 1)
                    j = n if j == -1 else j
                    i = substitution(i, i + 1, j)
                    buf += "`...`"
                    continue
                buf += text[i]
                i += 1
            add(buf)
            i += 1
            continue
        if text.startswith("$(", i) and not text.startswith("$((", i):
            i = substitution(i, i + 2, matching_paren(text, i + 1))
            add("$(...)")
            continue
        if c == "`":
            j = text.find("`", i + 1)
            j = n if j == -1 else j
            i = substitution(i, i + 1, j)
            add("`...`")
            continue
        if c in " \t":
            finish_word()
            i += 1
            continue
        if c == "#" and state["word"] is None:
            j = text.find("\n", i)
            i = n if j == -1 else j
            continue
        if c in "<>" or (c == "&" and text[i + 1:i + 2] == ">"):
            if state["word"] is not None and state["word"].isdigit():
                state["word"] = None  # a file-descriptor prefix such as 2>
            else:
                finish_word()
            j = i
            while j < n and text[j] in "<>&|":
                j += 1
            op = text[i:j]
            i = j
            while i < n and text[i] in " \t":
                i += 1
            if op in (">&", "<&") and i < n and (text[i].isdigit() or text[i] == "-"):
                while i < n and (text[i].isdigit() or text[i] == "-"):
                    i += 1
                continue
            if op.startswith("<<") and op != "<<<":
                state["redirect"] = "heredoc"
            else:
                state["redirect"] = op
            continue
        if c in SEPARATOR_CHARS:
            finish_command()
            i += 1
            continue
        add(c)
        i += 1
    finish_command()
    return commands


def unwrap(words):
    """Drop what does not change which program runs: variable assignments,
    reserved words and wrappers (env, time, nice, timeout, nohup, stdbuf, xargs)."""
    w = list(words)
    while w:
        head, base = w[0], os.path.basename(w[0])
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", head):
            w = w[1:]
        elif base in RESERVED_WORDS:
            w = w[1:]
        elif base == "time":
            w = w[1:]
            while w and w[0] == "-p":
                w = w[1:]
        elif base == "env":
            w = w[1:]
            while w and w[0].startswith("-"):
                opt, w = w[0], w[1:]
                if opt in ("-u", "--unset", "-C", "--chdir") and w:
                    w = w[1:]
        elif base == "nice":
            w = w[1:]
            if w and w[0] in ("-n", "--adjustment") and len(w) > 1:
                w = w[2:]
            elif w and re.match(r"^(-n?-?\d+|--adjustment=.*)$", w[0]):
                w = w[1:]
        elif base == "timeout":
            w = w[1:]
            while w and w[0].startswith("-"):
                opt, w = w[0], w[1:]
                if opt in ("-s", "--signal", "-k", "--kill-after") and w:
                    w = w[1:]
            w = w[1:]  # the duration
        elif base == "stdbuf":
            w = w[1:]
            while w and w[0].startswith("-"):
                opt, w = w[0], w[1:]
                if opt in ("-i", "-o", "-e") and w:
                    w = w[1:]
        elif base == "xargs":
            w = w[1:]
            while w and w[0].startswith("-"):
                opt, w = w[0], w[1:]
                if opt in ("-I", "-L", "-n", "-P", "-d", "-E", "-s", "-a") and w:
                    w = w[1:]
        else:
            break
    return w


def shell_commands(command, depth=0):
    """Every simple command in `command` as (words, redirects): wrappers removed,
    here-document bodies dropped, `sh -c` / `eval` scripts expanded."""
    out = []
    for words, redirects in split_commands(strip_heredocs(command)):
        w = unwrap(words)
        if depth < 3 and w and os.path.basename(w[0]) in SHELLS and "-c" in w[1:]:
            idx = w.index("-c", 1)
            if idx + 1 < len(w):
                out.extend(shell_commands(w[idx + 1], depth + 1))
            continue
        if depth < 3 and w and w[0] == "eval":
            out.extend(shell_commands(" ".join(w[1:]), depth + 1))
            continue
        out.append((w, redirects))
    return out


def located_commands(command, cwd):
    """Yield (words, redirects, directory it runs in), following `cd` and `git -C`."""
    for words, redirects in shell_commands(command):
        if words and words[0] in ("cd", "pushd"):
            if len(words) > 1:
                cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(words[1])))
            continue
        where = cwd
        if words and os.path.basename(words[0]) == "git":
            i = 1
            while i < len(words) and words[i].startswith("-"):
                if words[i] == "-C" and i + 1 < len(words):
                    where = os.path.normpath(os.path.join(where, os.path.expanduser(words[i + 1])))
                i += 2 if words[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
        yield words, redirects, where


def git_verb(tokens):
    """For a git command return (verb, args) skipping global options like -C."""
    if not tokens or os.path.basename(tokens[0]) != "git":
        return None, []
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        i += 2 if tokens[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
    if i >= len(tokens):
        return None, []
    return tokens[i], tokens[i + 1:]


def option_letters(args, takes_value="", takes_attached=""):
    """Short-option letters in `args`, splitting clusters like `-uf`. A letter in
    `takes_value` consumes the rest of its cluster or, at the end of it, the next
    token; a letter in `takes_attached` consumes only the rest of its cluster."""
    letters, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if a == "--":
            break
        if len(a) < 2 or a[0] != "-" or a[1] == "-":
            continue
        body = a[1:]
        for i, ch in enumerate(body):
            letters.append(ch)
            if ch in takes_value:
                skip = i == len(body) - 1
                break
            if ch in takes_attached:
                break
    return letters


def operands(args):
    return [a for a in args if a and not a.startswith("-")]


def gate_cli_command(tokens):
    """The subcommand of a direct `scripts/dev/gate ...` or `nexotec_hooks.py cli ...`
    call, 'status' when none is given, None when `tokens` is not such a call."""
    for i, tok in enumerate(tokens[:3]):
        if tok.endswith("scripts/dev/gate"):
            return tokens[i + 1] if i + 1 < len(tokens) else "status"
        if tok.endswith("nexotec_hooks.py"):
            rest = tokens[i + 1:]
            if rest[:1] == ["cli"]:
                return rest[1] if len(rest) > 1 else "status"
            return None
    return None


# --------------------------------------------------------------------------
# git push
# --------------------------------------------------------------------------

PUSH_VALUE_OPTIONS = ("--push-option", "--repo", "--receive-pack", "--exec")
# git commands that move HEAD or change the tree: a push after one of them in the
# same command line would push something the gate never saw.
TREE_CHANGING_GIT = ("commit", "merge", "pull", "rebase", "cherry-pick", "revert", "am", "switch",
                     "checkout", "reset", "stash", "restore", "apply", "rm", "mv", "add")


def push_positionals(args):
    """The remote and refspecs of a `git push` argument list, options removed."""
    positional, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if a in PUSH_VALUE_OPTIONS:
            skip = True
            continue
        if a.startswith("-"):
            if a[1:2] != "-" and "o" in a[1:]:
                skip = a[1:].index("o") == len(a) - 2  # `-o <option>`: skip its value
            continue
        positional.append(a)
    return positional


def push_refspecs(args):
    return push_positionals(args)[1:]


def push_pairs(args, branch):
    """(source, remote branch) for each ref a `git push` updates; HEAD stays HEAD."""
    refspecs = push_refspecs(args)
    if not refspecs:
        return [("HEAD", branch or "HEAD")]
    pairs = []
    for spec in refspecs:
        spec = spec[1:] if spec.startswith("+") else spec
        src, colon, dst = spec.partition(":")
        if not colon:
            dst = src
        if src in ("@", branch):
            src = "HEAD"
        if dst in ("HEAD", "@"):
            dst = branch or "HEAD"
        pairs.append((src, re.sub(r"^refs/heads/", "", dst)))
    return pairs


def push_destinations(args, branch):
    """Remote branch names a `git push` would update; HEAD resolves to `branch`."""
    return [dst for _src, dst in push_pairs(args, branch)]


def push_mode(args):
    """'dry-run', 'delete' or 'push' for a `git push` argument list."""
    letters = option_letters(args, takes_value="o")
    if "--dry-run" in args or "n" in letters:
        return "dry-run"
    refspecs = push_refspecs(args)
    if "--delete" in args or "d" in letters or (refspecs and all(s.startswith(":") for s in refspecs)):
        return "delete"
    return "push"


def fetch_main(root):
    """`git fetch origin main` for the push gate (KAN-683). (fetched, note): fetched is None when the
    checkout has no `origin` remote (nothing to judge by, nothing to say); a failed fetch is a note,
    never a refusal - the gate then judges by the last known origin/main."""
    if git(root, "remote", "get-url", "origin")[0] != 0:
        return None, None
    if git(root, "fetch", "--quiet", "origin", "main", timeout=30)[0] == 0:
        return True, None
    return False, ("The push gate could not fetch origin/main, so it judged by the last known origin/main "
                   "(KAN-683). If main has moved since, the merge gate will say so: run `git fetch origin main` "
                   "once the network is back.")


FOLLOW_MAIN = "git remote set-branches --add origin main && git fetch origin main"


def main_missing(root, timeout=10):
    """KAN-1306: None when the branch can be told from main, else why not and the command that helps. Fetches
    origin/main when this copy has none: a cloud session's clone can hold its own branch only. Such a clone is also
    told to follow main - a ref fetched once would stand still, and `land` and the push gate would judge by it."""
    def known():
        return git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}")[0] == 0

    def fetched():
        return git(root, "fetch", "--quiet", "origin", "main", timeout=timeout)[0] == 0
    if not known() and fetched() and not known():
        git(root, "remote", "set-branches", "--add", "origin", "main")
        fetched()
    if not known():
        return "origin/main is not in this copy and could not be fetched: `{}`".format(FOLLOW_MAIN)
    if not merge_base_main(root):
        return "This copy holds no common commit with origin/main: `git fetch --unshallow origin`"
    return None


def behind_main_problem(root, src):
    """KAN-683: why the commit `src` would be pushed without current main in it, or None. Landing is one
    at a time: a head that does not contain origin/main was never checked together with it."""
    rc, main = git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}")
    if rc != 0:
        return None
    rc, commit = git(root, "rev-parse", "--verify", "--quiet", src + "^{commit}")
    if rc != 0 or git(root, "merge-base", "--is-ancestor", main, commit)[0] == 0:
        return None
    rc, count = git(root, "rev-list", "--count", "{}..{}".format(commit, main))
    return ("`{}` does not contain origin/main ({}): {} commit(s) of main are not in it, so no check ever ran on "
            "this change together with them (KAN-683: landing is one at a time). Merge main in - never a rebase, "
            "the gate refuses a force-push - and check the result:\n"
            "    git merge --no-edit origin/main\n"
            "    scripts/dev/check\n"
            "then push again. Conflicts in generated files are regenerated, not merged "
            "(`make generate-frontend-types`).".format(src, main[:10], count if rc == 0 else "some"))


def push_problems(root, args, notes=None, fetch=True):
    """Why a `git push` with `args` is refused: [text]. `notes` (a list) collects what the gate says
    without refusing - a failed fetch of origin/main (KAN-683). `fetch=False` (`gate status`, which
    stays read-only) judges by the last fetched origin/main."""
    problems = []
    branch = current_branch(root)
    force = [a for a in args if a.startswith("--force") or (a.startswith("+") and len(a) > 1)]
    if "f" in option_letters(args, takes_value="o"):
        force.append("-f")
    if force:
        problems.append("Force pushes are never allowed (found `{}`). If the branch needs main's "
                        "changes, merge origin/main into it instead of rebasing.".format(force[0]))
    if "--no-verify" in args:
        problems.append("`--no-verify` is never allowed.")
    if any(a in ("--all", "--mirror", "--branches") for a in args):
        problems.append("Push one branch at a time - `--all` / `--mirror` would push `main` too.")
    if any(d in MAIN_BRANCHES for d in push_destinations(args, branch)):
        problems.append("Pushing to `main` is never allowed - push a branch and open a PR.")
    if problems or push_mode(args) != "push":
        return problems
    checks = load_state(root).get("checks") or {}
    last = ("{} for tree {}".format(checks.get("result"), (checks.get("tree") or "?")[:12])
            if checks.get("at") else "none")
    _fetched, note = fetch_main(root) if fetch else (None, None)
    if note and notes is not None:
        notes.append(note)
    for src, dst in push_pairs(args, branch):
        behind = behind_main_problem(root, src)
        if behind:
            problems.append(behind)
        if fetch:
            armed, armed_note = armed_pull_problem(root, dst)
            if armed:
                problems.append(armed)
            elif armed_note and notes is not None:
                notes.append(armed_note)
        for d in preserved_drift(root, source=src):  # KAN-418: by content, whatever wrote it
            problems.append(
                "`{0}` is on CLAUDE.md's preserve-verbatim list and differs from main ({1}, {2}) in `{3}` without "
                "Anto's approval (KAN-418). Put it back (`git checkout origin/main -- {0}`, then commit) or have Anto "
                "approve this content (`scripts/dev/gate approve-preserved {0}`, asked in an attended session), "
                "then push again.".format(d["path"], d["kind"], drift_stat(root, d["path"], src), src))
        if src == "HEAD":
            tree = head_tree(root)
            fp = fingerprint(root)
            if fp and tree and fp != tree:
                problems.append("The working copy differs from HEAD, so HEAD is not what was checked. "
                                "Commit (or remove) these first:\n" +
                                "\n".join("    " + l for l in status_lines(root)[:15]))
        else:
            rc, tree = git(root, "rev-parse", "--verify", "--quiet", src + "^{tree}")
            if rc != 0:
                problems.append("Cannot resolve `{}` to a commit.".format(src))
                continue
        if not tree or checks.get("tree") != tree or checks.get("result") != "pass":
            problems.append(
                "No passing local check for the tree being pushed ({} -> {}). Last recorded check: {}. "
                "Run `scripts/dev/check` - it records a pass for the tree it verified - then push again."
                .format(src, (tree or "?")[:12], last))
    return problems


def armed_pull_problem(root, branch):
    """(refusal or None, note or None) for a push to `branch` while its open PR has auto-merge on
    (KAN-1095): GitHub keeps auto-merge armed across later pushes, so a commit pushed after the
    hand-over would merge unreviewed the moment CI is green. Asked only of a GitHub remote; a
    lookup that fails is a note, never a refusal."""
    rc, url = git(root, "remote", "get-url", "origin")
    if rc != 0 or "github.com" not in url or not branch or not shutil.which("gh"):
        return None, None
    pull, problem = branch_pull(root, branch)
    if problem:
        return None, "Could not see whether the PR for `{}` has auto-merge on: {}".format(branch, problem)
    if pull and pull.get("state") == "open" and pull.get("auto_merge"):
        n = pull.get("number")
        return ("PR #{0} has auto-merge on, so this push would merge unreviewed once CI is green. Run "
                "`scripts/dev/automerge disarm {0}` first (where that route is missing - outside a cloud session - turn "
                "auto-merge off on the PR's GitHub page); enable it again once the hand-over is complete "
                "(KAN-1095).".format(n)), None
    return None, None


def push_landed(root, args):
    """True when every ref of a `git push` now matches its remote-tracking ref."""
    positional = push_positionals(args)
    remote = positional[0] if positional else "origin"
    branch = current_branch(root)
    pairs = [(s, d) for s, d in push_pairs(args, branch) if s]
    for src, dst in pairs:
        rc1, local = git(root, "rev-parse", "--verify", "--quiet", src + "^{commit}")
        rc2, tracked = git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/{}/{}".format(remote, dst))
        if rc1 != 0 or rc2 != 0 or local != tracked:
            return False
    return bool(pairs)


# --------------------------------------------------------------------------
# Writes through the shell
# --------------------------------------------------------------------------


# Single-letter options of sed and perl that take an argument: in a cluster such as `-pi` or `-ni`, an `i`
# after one of these belongs to that argument (`-Mstrict`, `-es/x/i/`), not to an in-place flag (KAN-882).
IN_PLACE_ARG_LETTERS = {"sed": "efl", "perl": "CdDeEFImMx"}
# perl's -0 and -l take only optional octal digits (`-0777`, `-l012`) and the cluster goes on after them;
# `-0x…` inside a cluster is read by perl as -0 then -x (an argument letter), so it ends the cluster
PERL_DIGIT_OPTIONS = re.compile(r"0[0-7]*|l[0-7]*")


def edits_in_place(base, arg):
    """True when `arg` makes `sed`/`perl` edit its operands in place: `--in-place[=…]`, or an `i` in a
    single-dash option cluster before any letter that takes an argument (`-i`, `-i.bak`, `-pi`, `-ni`,
    perl's `-0pi`, `-0777pi`, `-lpi`)."""
    if arg.startswith("--"):
        return arg.startswith("--in-place")
    if not arg.startswith("-") or arg == "-":
        return False
    rest = arg[1:]
    while rest:
        digits = PERL_DIGIT_OPTIONS.match(rest) if base == "perl" else None
        if digits:
            rest = rest[digits.end():]
            continue
        if rest[0] == "i":
            return True
        if rest[0] in IN_PLACE_ARG_LETTERS[base]:
            return False
        rest = rest[1:]
    return False


def write_targets(words, redirects, where):
    """Paths a simple command may write, move or delete, resolved against `where`."""
    targets = [t for op, t in redirects if op in WRITE_REDIRECTS]
    if words:
        base, args = os.path.basename(words[0]), words[1:]
        ops = operands(args)
        if base in ("sed", "perl") and any(edits_in_place(base, a) for a in args):
            targets += ops
        elif base in ("rm", "unlink", "truncate", "shred", "tee", "mv"):
            targets += ops
        elif base in ("cp", "install", "ln", "rsync") and ops:
            targets.append(ops[-1])
            targets += [os.path.join(ops[-1], os.path.basename(src)) for src in ops[:-1]]
        elif base == "dd":
            targets += [a[3:] for a in args if a.startswith("of=")]
        elif base == "git":
            verb, gargs = git_verb(words)
            if verb in ("mv", "rm", "restore"):
                targets += operands(gargs)
            elif verb == "checkout" and "--" in gargs:
                targets += gargs[gargs.index("--") + 1:]
    resolved = []
    for t in targets:
        if not t or t == "/dev/null" or "$(" in t or "`" in t:
            continue
        resolved.append(os.path.normpath(os.path.join(where, os.path.expanduser(t))))
    return resolved


# --------------------------------------------------------------------------
# Writes an interpreter's program or a fixer makes (KAN-642, KAN-700)
#
# A rail against the plain mistake, not a boundary: a program counts as writing a guarded path when one of
# its statements both names that path (or a variable bound to it earlier) and calls a write; a formatter or
# fixer counts as writing its operands. A script run by path, a path built at run time, a subprocess inside
# the program are not seen beforehand - for preserved files the content check (KAN-418) catches them after.
# --------------------------------------------------------------------------

INTERPRETER_NAME = re.compile(r"^(?:python(?:\d+(?:\.\d+)*)?|node(?:js)?|ruby|perl)$")
# The first argument of a call: anything but a top-level comma or bracket, one level of nested call allowed
_FIRST_ARG = r"""(?:[^,()'"]|'[^'\n]*'|"[^"\n]*"|\((?:[^()]|\([^()]*\))*\))*"""
PROGRAM_WRITE = re.compile("|".join((
    r"""\bopen\s*\(""" + _FIRST_ARG + r""",\s*(?:mode\s*=\s*)?['"][rbtU]*[wax+]""",  # Python / Ruby open(p, 'w')
    r"""\bopen\s*\(""" + _FIRST_ARG + r"""(?:,""" + _FIRST_ARG + r""")*?,\s*mode\s*[=:]\s*['"][rbtU]*[wax+]""",  # mode=, mode:
    r"""\.open\s*\(\s*(?:mode\s*=\s*)?['"][rbtU]*[wax+]""",             # Path(p).open('w')
    r"""\bopen\b\s*\(?\s*(?:my\s+)?[$\w]+\s*,\s*['"]\s*(?:\+<|\+?>)""",  # Perl open(my $f, '>', p) / open FH, ">p"
    r"\.(?:write_text|write_bytes|unlink|rename|touch|rmdir|symlink_to|hardlink_to)\s*\(",
    r"\bos\.(?:remove|unlink|rename|renames|replace|truncate|rmdir|removedirs|symlink|link)\s*\(",
    r"\bshutil\.(?:move|rmtree)\s*\(",
    r"\bfileinput\b.*\binplace\s*=\s*(?:True|1)",
    r"\.(?:writeFile|writeFileSync|appendFile|appendFileSync|renameSync|rmSync|unlinkSync|"
    r"truncateSync|rm|truncate)\s*\(",                                               # Node fs / fs.promises
    r"\bcreateWriteStream\s*\(",
    r"\b(?:File|IO)\.(?:write|binwrite|delete|unlink|rename|truncate|symlink|link)\b",  # Ruby
    r"\bFileUtils\.(?!cp\b|copy\w*)\w+",
    r"""(?<![\w.$])(?:unlink|rename|truncate)\b\s*[("'$]""",                         # Perl built-ins
)), re.S)
# A copy writes only its destination - the last path it names; a move or rename also removes its source
PROGRAM_COPY = re.compile(r"\bshutil\.copy\w*\s*\(|\.(?:copyFile|copyFileSync|cpSync|cp)\s*\(|"
                          r"\bFileUtils\.(?:cp|copy\w*)\b")
# A path joined from literals: os.path.join('a', 'b'), Path('a') / 'b', path.join(...), File.join(...)
JOINED_PATH = re.compile(r"""(?:\b(?:pathlib\.)?(?:Pure)?Path|\bos\.path\.join|\bpath\.join|\bFile\.join)\s*"""
                         r"""\(([^()]*)\)((?:\s*/\s*(?:'[^'\n]*'|"[^"\n]*"))*)""")
STRING_LITERAL = re.compile(r"""'((?:\\.|[^'\\\n])*)'|"((?:\\.|[^"\\\n])*)"|`([^`]*)`""")
ASSIGNMENT = re.compile(r"^\s*(?:(?:const|let|var|my|our)\s+)?(\$?[A-Za-z_]\w*)\s*=(?![=~])(.*)$", re.S)
PATHLIKE = re.compile(r"^[\w.~/@+-]+$")
# A variable bound to a path: its value is literals joined by path builders, nothing that reads the file
PATH_BUILDERS = re.compile(r"\b(?:pathlib\.)?(?:Pure)?Path\b|\bos\.path\.(?:join|abspath|expanduser|realpath)\b|"
                           r"\bpath\.(?:join|resolve)\b|\bFile\.(?:join|expand_path)\b|\.(?:resolve|absolute)\b")
PATH_EXPRESSION = re.compile(r"[\s'()+/,]*")
FIXER_EXTENSIONS = {
    "ruff": (".py", ".pyi", ".ipynb"), "black": (".py", ".pyi"), "isort": (".py", ".pyi"),
    "prettier": (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".md", ".css", ".scss", ".html", ".yml",
                 ".yaml"),
    "eslint": (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"), "oxlint": (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"),
}
RUFF_SUBCOMMANDS = ("check", "format", "rule", "config", "linter", "clean", "server", "analyze", "version", "help")


def without_runner(words):
    """`words` without a leading `uv run` (and its options): what it runs is the command."""
    w = list(words)
    if w and os.path.basename(w[0]) == "uv" and w[1:2] == ["run"]:
        w = w[2:]
        while w and w[0].startswith("-"):
            w = w[2:] if w[0] in ("--with", "--python", "-p", "--directory", "--project", "--env-file") else w[1:]
    return w


def is_interpreter(words):
    words = without_runner(words)
    return bool(words) and bool(INTERPRETER_NAME.match(os.path.basename(words[0])))


def heredoc_bodies(command):
    """The here-document bodies `strip_heredocs` drops: data for most commands, the program for an interpreter."""
    bodies, pending, body = [], [], []
    for line in (command or "").split("\n"):
        if pending:
            strip_tabs, delim = pending[0]
            if (line.lstrip("\t") if strip_tabs else line) == delim:
                pending.pop(0)
                bodies.append("\n".join(body))
                body = []
            else:
                body.append(line)
            continue
        for m in HEREDOC_RE.finditer(line):
            pending.append((m.group(1) == "-", m.group(3)))
    if pending and body:
        bodies.append("\n".join(body))  # unterminated: the shell would still run it
    return bodies


def inline_programs(words, redirects):
    """The program text an interpreter command carries inline: `python -c`, `node -e/--eval/-p`,
    `perl -e`/`ruby -e` (clusters such as `-ne` too) and here-strings (`<<<`)."""
    if not is_interpreter(words):
        return []
    words = without_runner(words)
    base, args, programs, i = os.path.basename(words[0]), words[1:], [], 0
    while i < len(args):
        a = args[i]
        if not a.startswith("-") or a in ("-", "--"):
            break  # a script path, stdin, or the end of the options
        if base.startswith("python"):
            m = re.match(r"^-([A-Za-z]*)c(.*)$", a, re.S)
            if m and not a.startswith("--"):
                programs.append(m.group(2) or (args[i + 1] if i + 1 < len(args) else ""))
                break  # -c ends option parsing
            i += 2 if a in ("-m", "-W", "-X") else 1
            continue
        if base.startswith("node"):
            m = re.match(r"^--(?:eval|print)=(.*)$", a, re.S)
            if m:
                programs.append(m.group(1))
            elif a in ("-e", "--eval", "-p", "--print") and i + 1 < len(args):
                programs.append(args[i + 1])
                i += 1
            elif a in ("-r", "--require", "--import", "--loader"):
                i += 1
            i += 1
            continue
        m = re.match(r"^-([A-Za-z]*)[eE](.*)$", a, re.S)  # perl, ruby: -e may repeat
        if m and not a.startswith("--"):
            if m.group(2):
                programs.append(m.group(2))
            elif i + 1 < len(args):
                programs.append(args[i + 1])
                i += 1
        i += 1
    # a here-string is the program only when the command carries none inline; next to `-c` it is stdin data
    return programs or [target for op, target in redirects if op == "<<<"]


def program_statements(text):
    """Split program text into statements: at `;` and line ends outside brackets and quotes, so a call spread
    over several lines stays one statement."""
    statements, buf, depth, quote, i, n = [], [], 0, None, 0, len(text)
    while i < n:
        c = text[i]
        if quote:
            buf.append(c)
            if c == "\\" and i + 1 < n:
                buf.append(text[i + 1])
                i += 2
                continue
            if c == quote or (c == "\n" and quote != "`"):
                quote = None
        elif c in "'\"`":
            quote = c
            buf.append(c)
        elif c in "([{":
            depth += 1
            buf.append(c)
        elif c in ")]}":
            depth = max(0, depth - 1)
            buf.append(c)
        elif c in ";\n" and depth == 0:
            statements.append("".join(buf))
            buf = []
        else:
            buf.append(c)
        i += 1
    statements.append("".join(buf))
    return [s for s in statements if s.strip()]


def literal_value(match):
    return next(g for g in match.groups() if g is not None)


def path_tokens(statement, bound=None):
    """The paths `statement` names, in order: [(position, [paths])]. A literal that looks like a path (Perl's
    `>`/`>>`/`+<` mode prefix removed); a path joined from literals (`os.path.join('a', 'b')`, `Path('a') / 'b'`)
    as one token, its parts not counted again; a variable an earlier statement bound to a path."""
    tokens, spans = [], []
    for m in JOINED_PATH.finditer(statement):
        parts = [literal_value(l) for l in STRING_LITERAL.finditer(m.group(1) + " " + m.group(2))]
        if len(parts) > 1 and all(p and PATHLIKE.match(p) for p in parts):
            tokens.append((m.end(), [posixpath.join(*parts)]))
            spans.append((m.start(), m.end()))
    for m in STRING_LITERAL.finditer(statement):
        if any(start <= m.start() < end for start, end in spans):
            continue
        text = re.sub(r"^\s*(?:\+?<|\+?>>?|\|)\s*", "", literal_value(m))
        if text and PATHLIKE.match(text) and re.search(r"[A-Za-z]", text) and ("/" in text or "." in text):
            tokens.append((m.start(), [text]))
    code = STRING_LITERAL.sub(lambda m: "'" + " " * (len(m.group(0)) - 2) + "'", statement)  # positions kept
    for name, values in (bound or {}).items():
        for m in re.finditer(r"(?<![\w$])" + re.escape(name) + r"(?!\w)", code):
            tokens.append((m.start(), list(values)))
    return sorted(tokens, key=lambda t: t[0])


def call_arguments(statement, start):
    """The top-level arguments of the call whose `(` is at `start`, each as its source text; for a call
    without brackets (Ruby's `FileUtils.cp a, b`), the rest of the statement."""
    i = start
    while i < len(statement) and statement[i] in " \t":
        i += 1
    bracketed = i < len(statement) and statement[i] == "("
    arguments, depth, quote, buf, j = [], 0, None, "", i + 1 if bracketed else i
    while j < len(statement):
        c = statement[j]
        if quote:
            buf += c
            if c == "\\" and j + 1 < len(statement):
                buf += statement[j + 1]
                j += 2
                continue
            if c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
            buf += c
        elif c in "([{":
            depth += 1
            buf += c
        elif c in ")]}":
            if depth == 0 and bracketed:
                break
            depth -= 1
            buf += c
        elif c == "," and depth == 0:
            arguments.append(buf)
            buf = ""
        else:
            buf += c
        j += 1
    if not bracketed:  # Ruby's paren-less call ends where a modifier or an operator begins
        buf = re.split(r"\s+(?:if|unless|rescue|and|or|while|until)\s|\s*(?:&&|\|\|)", buf, maxsplit=1)[0]
    arguments.append(buf)
    return [a.strip() for a in arguments if a.strip()]


def copy_destination(arguments):
    """A copy call's destination as source text: its `dst=` keyword, else its second positional argument
    (keyword arguments - `name=`, Ruby's `name:` - are not positional), with a string prefix (`r'…'`,
    `f'…'`) and a `str()` / `Path()` / `os.fspath()` wrapper removed. '' when it has none. A callback or a
    mode flag comes after the destination in every copy call covered, so it needs no rule."""
    keyword = [a.split("=", 1)[1].strip() for a in arguments if re.match(r"^dst\s*=(?!=)", a)]
    positional = [a for a in arguments if not re.match(r"^\w+\s*(?:=(?!=)|:(?![:=]))", a)]  # not `name :=`
    value = keyword[-1] if keyword else positional[1] if len(positional) > 1 else ""
    # a walrus (`d := 'x'`, `(d := 'x')`) first, so a wrapper inside it is still unwrapped; the brackets
    # are stripped only as a pair - a bare walrus keeps the `)` its value ends in (KAN-883)
    walrus = re.fullmatch(r"\(\s*\w+\s*:=\s*(.*?)\s*\)|\w+\s*:=\s*(.*)", value, re.S)
    if walrus:
        value = (walrus.group(1) if walrus.group(1) is not None else walrus.group(2)).strip()
    for _ in range(3):
        unwrapped = re.fullmatch(r"(?:str|(?:pathlib\.)?Path|os\.fspath)\s*\((.*)\)", value, re.S)
        if not unwrapped:
            break
        value = unwrapped.group(1).strip()
    return re.sub(r"^[rRbBuUfF]{1,2}(?=['\"])", "", value)


def program_write_targets(text, where):
    """Absolute paths a program writes, as far as its text shows. In a statement that calls a write: every
    path it names (literals, joined literals, variables an earlier statement bound to a path). In one that
    only copies: its destination (`dst=`, else the second positional argument) when the text shows it is a
    path - a copy's source is read, not written."""
    targets, bound = [], {}
    for statement in program_statements(text or ""):
        tokens = path_tokens(statement, bound)
        assignment = ASSIGNMENT.match(statement)
        if assignment and PATH_EXPRESSION.fullmatch(
                PATH_BUILDERS.sub("", STRING_LITERAL.sub("''", assignment.group(2)))):
            value = path_tokens(assignment.group(2), bound)
            if len(value) == 1:  # one path, not a read - and not '/tmp/bak/' + 'x', whose parts are no path
                bound[assignment.group(1)] = value[0][1]
        if PROGRAM_WRITE.search(statement):
            targets += [p for _pos, paths in tokens for p in paths]
        else:
            for copy in PROGRAM_COPY.finditer(statement):
                start = copy.end() - 1 if statement[copy.end() - 1] == "(" else copy.end()
                destination = copy_destination(call_arguments(statement, start))  # walrus stripped (KAN-883)
                # counted when the text shows it is ONE path - a literal, joined literals, a path builder
                # around one (as a bound variable's value may be), a bound name. Built at run time, or put
                # together from parts (`'/tmp/bak/' + 'x'`): no target - its parts are not the destination
                found = path_tokens(destination, bound)
                if len(found) == 1 and (destination in bound or JOINED_PATH.fullmatch(destination) or
                                        PATH_EXPRESSION.fullmatch(PATH_BUILDERS.sub(
                                            "", STRING_LITERAL.sub("''", destination)))):
                    targets += found[0][1]
    resolved = []
    for t in targets:
        path = os.path.normpath(os.path.join(where, os.path.expanduser(t)))
        if path != os.path.normpath(where) and path not in resolved:
            resolved.append(path)
    return resolved


def fixer_call(words):
    """(tool, args) of a formatter or fixer, through `npx`, `npm/pnpm/yarn exec`, `uv run` and `python -m`;
    (None, []) for any other command."""
    w = list(words)
    while w:
        base = os.path.basename(w[0])
        if base in ("npx", "pnpx", "bunx"):
            w = w[1:]
        elif base in ("npm", "pnpm", "yarn") and len(w) > 1 and w[1] in ("exec", "dlx", "x"):
            w = w[2:]
        elif base == "uv" and w[1:2] == ["run"]:
            w = w[2:]
        elif base.startswith("python") and INTERPRETER_NAME.match(base) and "-m" in w[1:3]:
            w = w[w.index("-m") + 1:]
            continue
        else:
            break
        while w and w[0].startswith("-"):
            w = w[1:]
    if not w or os.path.basename(w[0]) not in FIXER_EXTENSIONS:
        return None, []
    return os.path.basename(w[0]), w[1:]


def fixer_operands(words):
    """(tool, operands) when the command rewrites files - operands default to `.` - else (None, [])."""
    tool, args = fixer_call(words)
    flags, ops = set(args), operands(args)
    if tool == "ruff":
        # the first subcommand word, also after a global option with a value (`ruff --config x format`)
        sub = next((o for o in ops if o in RUFF_SUBCOMMANDS), None)
        rest = ops[ops.index(sub) + 1:] if sub else ops
        if sub == "format" and not flags & {"--check", "--diff"}:
            return tool, rest or ["."]
        if sub in ("check", None) and "--diff" not in flags and "--no-fix" not in flags and \
                any(a.startswith(("--fix", "--unsafe-fixes", "--add-noqa")) for a in args):
            return tool, rest or ["."]
    elif tool in ("black", "isort") and not flags & {"--check", "--diff", "-c", "--check-only"}:
        return tool, ops or ["."]
    elif tool == "prettier" and flags & {"--write", "-w"}:
        return tool, ops or ["."]
    elif tool in ("eslint", "oxlint") and any(a.startswith("--fix") and a != "--fix-dry-run" for a in args):
        return tool, ops or ["."]
    return None, []


def guarded_rel(rel):
    """True for a checkout-relative path one of the write gates cares about."""
    return (rel in PRESERVED_FILES or bool(PRESERVED_PATTERN.match(rel)) or rel in SETUP_FILES
            or rel.startswith(SETUP_PREFIXES) or rel.startswith(MIGRATIONS_DIR) or rel in GENERATED_FILES
            or rel.endswith(tuple(GENERATED_SUFFIXES)))


def fixer_targets(words, where, root):
    """Absolute paths a formatter or fixer would rewrite that a gate cares about: an operand that is a file,
    and for a directory operand (`.` included) the guarded tracked files below it that the tool handles - at
    most one applied migration, which is enough for the refusal."""
    tool, ops = fixer_operands(words)
    if not tool or not root:
        return []
    rootn, targets = os.path.normpath(root), []
    for op in ops:
        path = os.path.normpath(os.path.join(where, os.path.expanduser(op)))
        if not os.path.isdir(path):
            targets.append(path)
            continue
        if not (path == rootn or path.startswith(rootn + os.sep)):
            continue
        rel = os.path.relpath(path, rootn).replace(os.sep, "/")
        rc, out = git(root, "ls-files", "--", "." if rel == "." else rel)
        files = [f for f in out.splitlines() if guarded_rel(f) and f.endswith(FIXER_EXTENSIONS[tool])] if rc == 0 else []
        migrations = [f for f in files if f.startswith(MIGRATIONS_DIR)]
        applied = set(applied_migrations_under(root, MIGRATIONS_DIR)) if migrations else set()
        files = [f for f in files if not f.startswith(MIGRATIONS_DIR)] + [f for f in migrations if f in applied][:1]
        targets += [os.path.join(rootn, f) for f in files]
    return list(dict.fromkeys(targets))


# --------------------------------------------------------------------------
# Preserved files by content (KAN-418)
#
# Whatever wrote it - an Edit, a redirect, an interpreter, a formatter - a preserved file is checked by its
# content after every Bash and edit call and again at the push: it must equal main's version (at origin/main
# or at the merge-base with it) or a version Anto approved for the active ticket, either at the hook's own
# prompt for that very write or with `scripts/dev/gate approve-preserved <file>`.
# --------------------------------------------------------------------------

PRESERVED_APPROVALS_MAX = 50
PENDING_ASK_TTL = 1800  # seconds a pre-hook "ask" waits for its post-tool call
PENDING_ASKS_MAX = 20


def is_preserved(rel):
    return rel in PRESERVED_FILES or bool(PRESERVED_PATTERN.match(rel))


def preserved_blobs(root, rev):
    """{rel: blob} of the preserved files in commit `rev`, or None when it does not resolve."""
    rc, out = git(root, "ls-tree", "-r", rev, "--", "app/core/")
    if rc != 0:
        return None
    blobs = {}
    for line in out.splitlines():
        meta, _tab, path = line.partition("\t")
        if is_preserved(path) and len(meta.split()) == 3:
            blobs[path] = meta.split()[2]
    return blobs


def working_blobs(root):
    """{rel: blob} of the preserved files in the working copy (git's own hash, line-ending filters applied)."""
    rels = set(PRESERVED_FILES) | {os.path.relpath(p, root).replace(os.sep, "/")
                                   for p in glob.glob(os.path.join(root, "app", "core", "outbox*.py"))}
    present = sorted(r for r in rels if os.path.isfile(os.path.join(root, r)))
    if not present:
        return {}
    rc, out = git(root, "hash-object", "--", *present)
    hashes = out.split()
    return dict(zip(present, hashes)) if rc == 0 and len(hashes) == len(present) else None


def preserved_drift(root, state=None, source=None):
    """The preserved files whose content is neither main's nor approved for a ticket of this branch: a list of
    {path, blob, kind (changed|added|deleted)}. `source` None judges the working copy, else that commit.
    Empty when there is no origin/main to compare with (the check never fetches)."""
    rc, main = git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}")
    if rc != 0:
        return []
    current = working_blobs(root) if source is None else preserved_blobs(root, source)
    if current is None:
        return []
    rc, base = git(root, "merge-base", "HEAD" if source is None else source, main)
    accepted = [t for t in (preserved_blobs(root, main), preserved_blobs(root, base) if rc == 0 else None)
                if t is not None]
    state = load_state(root) if state is None else state
    given = [a for a in (state.get("preserved_approvals") or [] if isinstance(state, dict) else [])
             if isinstance(a, dict)]
    # an approval holds for its ticket: the active one, and each ticket of a run this branch carries (KAN-1306)
    tickets = {active_ticket(state)} | {c["ticket"] for c in branch_chain(root) if c.get("ticket")} if given else set()
    approved = {(a.get("path"), a.get("blob")) for a in given if a.get("ticket") in tickets}
    drift = []
    for rel in sorted(set(current).union(*accepted)):
        blob = current.get(rel, "absent")
        if any(t.get(rel, "absent") == blob for t in accepted) or (rel, blob) in approved:
            continue
        kind = ("added" if all(rel not in t for t in accepted) else "deleted" if blob == "absent" else "changed")
        drift.append({"path": rel, "blob": blob, "kind": kind})
    return drift


def drift_stat(root, rel, source=None):
    """'+a -b' for `rel` against origin/main (the working copy, or commit `source`)."""
    rc, out = git(root, "diff", "--numstat", "refs/remotes/origin/main", *([source] if source else []), "--", rel)
    parts = out.split() if rc == 0 else []
    return "+{} -{}".format(parts[0], parts[1]) if len(parts) >= 2 else "differs"


def record_preserved_approval(root, rels, by, session=None):
    """Record the preserved files' current content as approved by Anto for the active ticket."""
    blobs = working_blobs(root) or {}

    def record(state):
        ticket = (state.get("ticket") or {}).get("id")
        kept = [a for a in state.get("preserved_approvals") or [] if isinstance(a, dict)]
        made = [{"path": rel, "blob": blobs.get(rel, "absent"), "ticket": ticket, "at": now(), "by": by,
                 "session": session} for rel in rels]
        state["preserved_approvals"] = (kept + made)[-PRESERVED_APPROVALS_MAX:]
        return made
    return update_state(root, record)


def ask_key(data):
    """What ties a pre-hook "ask" to its post-tool call: the tool-use id, else the tool input's hash."""
    if data.get("tool_use_id"):
        return "id:" + str(data["tool_use_id"])
    return "in:" + hashlib.sha1(json.dumps(data.get("tool_input") or {}, sort_keys=True,
                                           default=str).encode()).hexdigest()


def note_preserved_ask(root, data, rels):
    """Remember that the hook itself asked Anto about these preserved files for this tool call (KAN-418)."""
    def note(state):
        pending = [p for p in state.get("preserved_asks") or [] if isinstance(p, dict)
                   and seconds_since(p.get("at")) <= PENDING_ASK_TTL]
        pending.append({"key": ask_key(data), "paths": sorted(set(rels)), "at": now(),
                        "session": data.get("session_id")})
        state["preserved_asks"] = pending[-PENDING_ASKS_MAX:]
    update_state(root, note)


def take_preserved_ask(root, data):
    """The preserved files the hook asked Anto about for this very tool call, removed from the pending list."""
    key = ask_key(data)
    if not load_state(root).get("preserved_asks"):
        return []  # nothing pending: no lock, no write

    def take(state):
        pending = [p for p in state.get("preserved_asks") or [] if isinstance(p, dict)]
        mine = [p for p in pending if p.get("key") == key and p.get("session") == data.get("session_id")
                and seconds_since(p.get("at")) <= PENDING_ASK_TTL]
        state["preserved_asks"] = [p for p in pending if p not in mine]
        return sorted({rel for p in mine for rel in p.get("paths") or []})
    return update_state(root, take)


def seconds_since(stamp):
    try:
        return (datetime.datetime.now(datetime.timezone.utc)
                - datetime.datetime.fromisoformat(stamp)).total_seconds()
    except (TypeError, ValueError):
        return float("inf")


def preserved_note(root, rel):
    """Said in the ask for a preserved write when the file already differs from main unapproved."""
    if any(d["path"] == rel for d in preserved_drift(root)):
        return (" It already differs from main by a change nobody approved; a yes approves the file as this "
                "command leaves it (KAN-418).")
    return ""


def preserved_drift_message(root, drift, mode):
    """The post-tool text for preserved files that changed without Anto's approval."""
    files = ", ".join("`{}` ({}, {})".format(d["path"], d["kind"], drift_stat(root, d["path"])) for d in drift)
    first = drift[0]["path"]
    text = ("KAN-418: a preserved file changed without Anto's approval - {}. CLAUDE.md «Preserve verbatim»: these "
            "files change only with Anto's yes, whatever writes them (this command or an earlier one: an "
            "interpreter, a formatter, a redirect). ".format(files))
    if mode in ATTENDED_MODES:
        text += ("Either put it back - `git checkout origin/main -- {0}` (an added file: remove it), which asks "
                 "Anto - or, if the change is meant, stop and ask Anto: he approves exactly this content with "
                 "`scripts/dev/gate approve-preserved {0}`.".format(first))
    else:
        text += ("This session runs in `{}`: it can neither revert nor approve a preserved file here (KAN-255). "
                 "Leave it to an attended session and say in the ticket's note which file changed and how. "
                 .format(mode or "unknown") + PARK_AT_DESK)
    if os.path.exists(os.path.join(git_dir(root) or "", "MERGE_HEAD")):
        text += " A merge is in progress: a resolution that keeps main's or the approved content passes."
    return text + " Until then the push gate refuses the push."


def preserved_post(root, data):
    """PostToolUse (Bash and edits): record an approval Anto gave at the hook's own prompt, then report a
    preserved file that differs unapproved - once per content. Returns the text to block with, or None."""
    taken = take_preserved_ask(root, data)
    if taken and data.get("permission_mode") in ATTENDED_MODES and data.get("agent_type") != "reviewer" \
            and not (data.get("tool_response") or {}).get("interrupted"):
        record_preserved_approval(root, taken, by="prompt:" + (data.get("tool_name") or "?"),
                                  session=data.get("session_id"))
    drift = preserved_drift(root)

    def mark(state):
        warned = state.get("preserved_warned") if isinstance(state.get("preserved_warned"), dict) else {}
        fresh = [d for d in drift if warned.get(d["path"]) != d["blob"]]
        state["preserved_warned"] = {d["path"]: d["blob"] for d in drift}
        return fresh
    fresh = update_state(root, mark) if drift or load_state(root).get("preserved_warned") else []
    return preserved_drift_message(root, fresh, data.get("permission_mode")) if fresh else None


def applied_migrations_under(root, rel):
    """Migration files at or under `rel` that already exist on origin/main."""
    rc, out = git(root, "ls-tree", "-r", "--name-only", "origin/main", "--", rel.rstrip("/") or ".")
    if rc != 0:
        return []
    return [p for p in out.splitlines() if p.startswith(MIGRATIONS_DIR) and p.endswith(".py")]


def classify_write(root, abspath):
    """(decision, reason) for a write to `abspath`: ('deny'|'ask'|None, text)."""
    norm = abspath.replace(os.sep, "/")
    if "/nexotec-gates/" in norm or norm.endswith("/nexotec-gates"):
        return "deny", "The gate state is written only by the hooks and `scripts/dev/gate`."
    for suffix, why in GENERATED_SUFFIXES.items():
        if norm.endswith(suffix):
            return "deny", why
    if not root:
        return None, ""
    rootn = os.path.normpath(root)
    if not (abspath == rootn or abspath.startswith(rootn + os.sep)):
        return None, ""
    rel = os.path.relpath(abspath, rootn).replace(os.sep, "/")
    if rel in GENERATED_FILES:
        return "deny", GENERATED_FILES[rel]
    if rel == "." or rel == "alembic" or rel.startswith("alembic/"):
        applied = applied_migrations_under(root, rel)
        if applied:
            return "deny", (
                "{} is (or contains) a migration that is already on main, and applied migrations are "
                "immutable: every environment that ran it would silently diverge. Write a new migration "
                "that corrects it instead (see .claude/rules/migrations.md).".format(applied[0] if rel == "."
                                                                                     else rel))
    if rel in PRESERVED_FILES or PRESERVED_PATTERN.match(rel):
        return "ask", ("{} is on CLAUDE.md's preserve-verbatim list - a change needs Anto's approval."
                       .format(rel))
    if rel in SETUP_FILES or rel.startswith(SETUP_PREFIXES):
        return "ask", ("{} is part of the gates themselves (.claude/README.md) - a change needs Anto's "
                       "approval.".format(rel))
    return None, ""


# Permission modes in which a hook's "ask" is put to the person at the keyboard. In every other mode -
# auto, bypassPermissions, dontAsk, one added later, or none reported - an "ask" may be settled without
# Anto ever seeing it (KAN-255: an edit to app/core/auth.py applied in an auto-mode session), so it is
# denied instead. Anto's ruling (KAN-255, option A): unattended sessions never touch these files.
ATTENDED_MODES = ("default", "acceptEdits", "plan")

# KAN-1019, ADR-281: what a session that is not attended does with work that needs Anto at the desk. One
# sentence, appended wherever a hook refuses such work, so the denial says where the ticket goes.
PARK_AT_DESK = ("With a ticket: finish what needs no desk, then park it - a callout at the top (what is left, why "
                "it needs Anto, the branch and head), the property «Attended Session» = Yes, Status Attended "
                "Session - and stop that ticket (/ticket, «Needs Anto at the desk»; ADR-281). Without a ticket: "
                "tell Anto in chat and stop.")


def mode_words(mode):
    """A permission mode as a hook prints it: its name, and whether Anto answers its prompts."""
    return "`{}` - {}".format(mode or "unknown", "attended" if mode in ATTENDED_MODES else
                              "not attended: preserved and setup edits are refused (KAN-255)")


def note_permission_mode(root, data):
    """KAN-1019: remember the permission mode a hook last saw in this checkout, so `scripts/dev/gate status`
    can print it - the CLI itself is told no mode. Written only when it changes."""
    mode, session = data.get("permission_mode"), data.get("session_id")
    if not root or not mode:
        return
    state = load_state(root)
    if not isinstance(state, dict):
        return  # a state file that is not an object: this note never breaks a command over it
    seen = state.get("permission_mode") if isinstance(state.get("permission_mode"), dict) else {}
    if seen.get("mode") == mode and seen.get("session") == session:
        return
    update_state(root, lambda state: state.__setitem__(
        "permission_mode", {"mode": mode, "session": session, "at": now()}))


def settle_ask(data, decision, why):
    """The decision a PreToolUse hook emits: an "ask" outside an attended mode becomes a "deny"."""
    if decision != "ask" or data.get("permission_mode") in ATTENDED_MODES:
        return decision, why
    return "deny", (why + " This session runs in permission mode `{}`, where the approval prompt may never "
                    "reach Anto, so the change is refused: the edit is left to an attended session (default, "
                    "acceptEdits or plan mode). ".format(data.get("permission_mode") or "unknown") + PARK_AT_DESK)


# KAN-648 (Anto, 2026-11-11: "one approval per session"): `scripts/dev/gate approve-setup "<why>"` asks Anto
# once; the post-tool hook binds it to the session id that ran it. While it stands, that session's writes
# to the setup files go through without a prompt - in an attended mode only, never another session's.
# Preserved app/core files keep asking on every write; `git push` keeps its own `ask` rule.
SETUP_APPROVALS_MAX = 20  # approvals remembered per checkout, newest last
SETUP_REQUEST_TTL = 120  # seconds between the CLI recording a request and the post-tool hook binding it


def setup_rel(root, abspath):
    """The checkout-relative path when `abspath` is one of the gate files (SETUP_FILES/_PREFIXES), else None."""
    if not root:
        return None
    rootn = os.path.normpath(root)
    if not abspath.startswith(rootn + os.sep):
        return None
    rel = os.path.relpath(abspath, rootn).replace(os.sep, "/")
    return rel if rel in SETUP_FILES or rel.startswith(SETUP_PREFIXES) else None


def setup_approval(state, session_id):
    """The standing approval Anto gave this session for setup edits, or None (KAN-648)."""
    approvals = state.get("setup_approvals") if isinstance(state, dict) else None
    if not session_id or not isinstance(approvals, list):
        return None
    return next((a for a in reversed(approvals) if isinstance(a, dict) and a.get("session") == session_id), None)


# The modes in which an approved session's setup writes go through without a prompt. Not `plan`: plan mode
# edits nothing without a prompt, and an approval must not make the setup the one exception.
SETUP_APPROVAL_MODES = ("default", "acceptEdits")


def write_decision(data, root, abspath, state=None):
    """classify_write, settled for this session and mode. An "ask" outside an attended mode is denied
    (KAN-255). A setup file is allowed without a prompt when Anto approved setup edits for this very
    session and the mode is default or acceptEdits (KAN-648). Everything else is classify_write's answer.
    The approval lookup never fails open: on any error the write is asked about (or denied) as before -
    the hook is the one place that decides, with no `ask` rule in settings.json behind it."""
    decision, why = classify_write(root, abspath)
    if decision == "ask" and data.get("permission_mode") in SETUP_APPROVAL_MODES:
        try:
            rel = setup_rel(root, abspath)
            approval = rel and setup_approval(state if state is not None else load_state(root),
                                              data.get("session_id"))
        except Exception:  # a broken state file must not turn into an unprompted write
            approval = None
        if approval:
            return "allow", ("{} - Anto approved setup edits for this session at {} (\"{}\"; KAN-648)."
                             .format(rel, approval.get("at"), approval.get("why")))
    return settle_ask(data, decision, why)


def start_setup_approvals(root, data):
    """SessionStart: a new session (source `startup`) drops every other session's setup approval - SessionEnd
    may not have run after a crash. Returns the state as it then stands (KAN-648)."""
    state = load_state(root)
    if data.get("source") == "startup" and isinstance(state, dict) and state.get("setup_approvals"):
        end_setup_approvals(root, keep_session=data.get("session_id"))
        state = load_state(root)
    return state if isinstance(state, dict) else {}


def approve_setup_reason(words):
    """The reason given to `scripts/dev/gate approve-setup "<why>"`, or None when `words` is not that call."""
    if gate_cli_command(words) != "approve-setup" or "approve-setup" not in words:
        return None
    return " ".join(words[words.index("approve-setup") + 1:]).strip()


def bind_setup_approval(root, session_id, why):
    """Bind the request the CLI just recorded to `session_id` (PostToolUse). True when bound: the request
    exists, is fresh, and carries the same reason as the command that was approved."""
    def bind(state):
        request = state.pop("setup_request", None)
        if not (isinstance(request, dict) and request.get("why") == why and session_id):
            return False
        try:
            age = (datetime.datetime.now(datetime.timezone.utc)
                   - datetime.datetime.fromisoformat(request.get("at"))).total_seconds()
        except (TypeError, ValueError):
            return False
        if not 0 <= age <= SETUP_REQUEST_TTL:
            return False
        approvals = [a for a in state.get("setup_approvals") or [] if isinstance(a, dict)
                     and a.get("session") != session_id]
        approvals.append({"session": session_id, "why": why, "at": request.get("at")})
        state["setup_approvals"] = approvals[-SETUP_APPROVALS_MAX:]
        return True
    return update_state(root, bind)


def end_setup_approvals(root, keep_session=None):
    """Drop every setup approval but `keep_session`'s (SessionEnd: none kept; a new session's start: its own)."""
    def drop(state):
        before = state.get("setup_approvals") or []
        kept = [a for a in before if isinstance(a, dict) and keep_session and a.get("session") == keep_session]
        if kept or "setup_approvals" in state:
            state["setup_approvals"] = kept
        return len(before) - len(kept)
    return update_state(root, drop)


INTERPRETERS = ("python", "python3", "node", "ruby", "perl")

# --------------------------------------------------------------------------
# The reviewer agent is read-only
# --------------------------------------------------------------------------

REVIEWER_GIT_READ = ("status", "diff", "log", "show", "blame", "grep", "ls-files", "ls-tree", "rev-parse",
                     "rev-list", "merge-base", "cat-file", "describe", "shortlog", "show-ref",
                     "for-each-ref", "name-rev", "fetch", "worktree",
                     "patch-id",  # KAN-704: reads a diff on stdin, so the reviewer can repeat the carry-over
                     "version", "help")  # KAN-896: read nothing of the checkout
# KAN-896: `git --version` / `git --help` name no verb; these are the only bare options the reviewer may run.
REVIEWER_GIT_BARE = ("--version", "--help", "-h")
# KAN-896: gate subcommands that change no gate state. `selftest` writes only temporary repositories.
REVIEWER_GATE_READ = ("status", "review-scope", "selftest")


def reviewer_problem(words, redirects, where, root):
    """Why the read-only reviewer may not run this simple command, or None.
    Scratch files outside the checkout (/tmp) are fine; nothing inside it may change."""
    rootn = os.path.normpath(root)
    inside = [t for t in write_targets(words, redirects, where) if t == rootn or t.startswith(rootn + os.sep)]
    if inside:
        return "it writes {}".format(os.path.relpath(inside[0], rootn))
    if not words:
        return None
    base, args = os.path.basename(words[0]), words[1:]
    if base == "git":
        verb, gargs = git_verb(words)
        if verb is None and args and all(a in REVIEWER_GIT_BARE for a in args):
            return None
        if verb == "worktree" and operands(gargs)[:1] not in (["list"], []):
            return "it changes worktrees"
        if verb == "branch" and any(a in ("-d", "-D", "-m", "-M", "-c", "-C", "--delete", "--move", "--copy",
                                           "-f", "--force", "-u", "--set-upstream-to") for a in gargs):
            return "it changes branches"
        if verb not in REVIEWER_GIT_READ + ("branch", "config", "remote", "tag", "stash"):
            return "`git {}` changes the repository".format(verb)
        if verb == "stash" and operands(gargs)[:1] not in (["list"], ["show"]):
            return "`git stash` changes the working copy"
        if verb == "tag" and operands(gargs):
            return "it creates a tag"
        if verb == "config" and not any(a in ("--get", "--get-all", "--list", "-l") for a in gargs):
            return "it changes git config"
        return None
    if base == "ruff" and (any(a.startswith(("--fix", "--unsafe-fixes", "--add-noqa")) for a in args)
                           or (operands(args)[:1] == ["format"] and not {"--check", "--diff"} & set(args))):
        return "it rewrites source files"
    if base in ("oxlint", "eslint", "prettier") and any(a.startswith(("--fix", "--write")) for a in args):
        return "it rewrites source files"
    if "vitest" in words[:3] and ("-u" in args or "--update" in args):
        return "it rewrites snapshots"
    if base == "alembic" and operands(args)[:1] in (["revision"], ["merge"], ["edit"]):
        return "it creates migration files"
    if base in ("npm", "pnpm", "yarn") and operands(args)[:1] in (["ci"], ["install"], ["i"], ["uninstall"],
                                                                   ["update"], ["pkg"]):
        return "it changes installed packages"
    if base in ("pip", "pip3", "uv") or (base.startswith("python") and "pip" in args[:2]):
        return "it changes installed packages"
    if any(t.endswith(("scripts/dev/check", "scripts/dev/bootstrap")) for t in words[:2]):
        return "it records evidence or rebuilds the environment - the builder runs it"
    gate_cmd = gate_cli_command(words)
    if gate_cmd is not None and gate_cmd not in REVIEWER_GATE_READ:
        return "only `scripts/dev/gate status`, `review-scope` and `selftest` change no gate state"
    if base == "find" and any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for a in args):
        return "`find` may modify files"
    if base in ("make", "docker", "chmod", "chown", "mkdir", "touch", "patch"):
        return "it changes files or services"
    return None


# --------------------------------------------------------------------------
# SessionStart
# --------------------------------------------------------------------------


def venv_status(root):
    """Return (ok, message). ok means: this checkout has its own .venv whose
    editable install of the project points at this checkout."""
    venv = os.path.join(root, ".venv")
    if not os.path.isdir(venv):
        return False, ("no .venv in this checkout yet - run `scripts/dev/bootstrap`; its tools are on this "
                       "session's PATH as soon as it finishes")
    site = glob.glob(os.path.join(venv, "lib", "python3*", "site-packages"))
    sources = []
    for sp in site:
        for finder in glob.glob(os.path.join(sp, "__editable__*finder.py")):
            try:
                with open(finder) as fh:
                    m = re.search(r"'app':\s*'([^']+)'", fh.read())
            except OSError:
                m = None
            if m:
                sources.append(os.path.dirname(m.group(1)))
        for pth in glob.glob(os.path.join(sp, "__editable__*.pth")) + glob.glob(os.path.join(sp, "_dms_platform*.pth")):
            try:
                with open(pth) as fh:
                    first = fh.read().strip().splitlines()[0]
            except (OSError, IndexError):
                continue
            if first and not first.startswith("import") and os.path.isdir(first):
                sources.append(first)
    if not sources:
        return False, "own .venv, but the project is not installed in it - run `scripts/dev/bootstrap`"
    if any(os.path.normpath(src) != os.path.normpath(root) for src in sources):
        return False, (".venv's editable install points at {} - imports would run THAT checkout's code; "
                       "run `scripts/dev/bootstrap`".format(sources[0]))
    return True, "own .venv, installed from this checkout, first on PATH"


# KAN-385: the security libraries pyproject.toml pins, shown by `gate status` beside the check result.
VENV_PINNED = ("cryptography", "webauthn", "argon2-cffi", "pyotp")
VENV_MARKER = os.path.join(".venv", ".nexotec-installed")  # scripts/dev/bootstrap touches it after each install


def pinned_versions(root):
    """{distribution: installed version or None} for VENV_PINNED, read from .venv's dist-info
    METADATA (no interpreter started)."""
    found = {name: None for name in VENV_PINNED}
    wanted = {re.sub(r"[-_.]+", "-", name).lower(): name for name in VENV_PINNED}
    for meta in glob.glob(os.path.join(root, ".venv", "lib", "python3*", "site-packages", "*.dist-info", "METADATA")):
        try:
            with open(meta, encoding="utf-8", errors="replace") as fh:
                head = fh.read(4096)
        except OSError:
            continue
        name = re.search(r"^Name:\s*(\S+)", head, re.M)
        version = re.search(r"^Version:\s*(\S+)", head, re.M)
        key = re.sub(r"[-_.]+", "-", name.group(1)).lower() if name else None
        if key in wanted and version:
            found[wanted[key]] = version.group(1)
    return found


def dependency_check(root):
    """(returncode, output) of `uv pip check` against .venv, else of its pip's `pip check`;
    (None, why) when neither can run - a uv-built .venv holds no pip."""
    py = os.path.join(root, ".venv", "bin", "python")
    if not os.access(py, os.X_OK):
        return None, ".venv/bin/python is missing"

    def merged(cmd):  # uv reports on stderr, pip on stdout
        try:
            proc = subprocess.run(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  universal_newlines=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return 127, ""
        lines = [l for l in proc.stdout.splitlines() if l.strip() and not l.startswith("warning:")]
        return proc.returncode, "\n".join(lines)
    if shutil.which("uv"):
        rc, out = merged(["uv", "pip", "check", "--python", py])
        if rc != 127:
            return rc, out
    if run([py, "-m", "pip", "--version"], cwd=root, timeout=30)[0] != 0:
        return None, "neither `uv` nor the .venv's pip is available"
    return merged([py, "-m", "pip", "check"])


def venv_drift(root, check_dependencies=True):
    """KAN-385: why this checkout's .venv may not be what pyproject.toml installs, as a list of
    sentences; [] when it is. The install marker must be at least as new as pyproject.toml (the
    rule bootstrap syncs by), and `uv pip check` (or `pip check`) must find no conflict with the
    pins - a hand-run `pip install` or a sync from another pyproject leaves a fresh marker."""
    problems = []
    marker, pyproject = os.path.join(root, VENV_MARKER), os.path.join(root, "pyproject.toml")
    if not os.path.isdir(os.path.join(root, ".venv")):
        return ["this checkout has no .venv"]
    if not os.path.exists(marker):
        problems.append("{} is missing, so nothing says the .venv was installed from this pyproject.toml"
                        .format(VENV_MARKER))
    elif os.path.exists(pyproject) and os.path.getmtime(pyproject) > os.path.getmtime(marker):
        problems.append("pyproject.toml is newer than the last install ({}), so the .venv may hold other "
                        "versions than its pins".format(VENV_MARKER))
    if check_dependencies:
        rc, out = dependency_check(root)
        if rc is None:
            problems.append("the installed packages could not be checked against the pins: " + out)
        elif rc != 0:
            lines = [l for l in out.splitlines() if not re.match(r"Checked \d+ packages?", l)][:6]
            # KAN-757 (3): a conflict is exit 1 with findings; uv's own failure (exit 2, an `error:` line,
            # nothing said) is not one - the check could not run, so it says so instead of «conflict»
            if rc == 1 and lines and not any(l.startswith("error:") for l in lines):
                problems.append("the installed packages conflict with the pins:\n    " + "\n    ".join(lines))
            else:
                problems.append("`uv pip check` (or `pip check`) failed{}: {}".format(
                    "" if lines else " without output", lines[0] if lines else "exit {}".format(rc)))
    return problems


DARWIN_LIBRARY_PATH = "/opt/homebrew/lib:/usr/local/lib:{}/lib:/usr/lib".format(os.path.expanduser("~"))


def pango_loads(root):
    """True when this checkout's .venv can import WeasyPrint (it needs the Pango library)."""
    py = os.path.join(root, ".venv", "bin", "python")
    if not os.path.exists(py):
        return True  # nothing to check yet; bootstrap checks it
    env = dict(os.environ)
    if sys.platform == "darwin":
        env["DYLD_FALLBACK_LIBRARY_PATH"] = DARWIN_LIBRARY_PATH
    rc, _ = run([py, "-c", "import weasyprint"], cwd=root, env=env, timeout=20)
    return rc == 0


def ensure_test_db(root):
    """Create this checkout's test database if Postgres is up. Uses the
    checkout's own .venv (psycopg is a project dependency)."""
    py = os.path.join(root, ".venv", "bin", "python")
    if not (os.path.exists(py) and postgres_reachable()):
        return False
    code = (
        "import sys, psycopg\n"
        "name = sys.argv[1]\n"
        "with psycopg.connect('postgresql://dms:dms@{h}:{p}/postgres', autocommit=True, connect_timeout=3) as c:\n"
        "    if not c.execute('SELECT 1 FROM pg_database WHERE datname = %s', (name,)).fetchone():\n"
        "        c.execute('CREATE DATABASE \"' + name + '\"')\n"
    ).format(h=PG_HOST, p=PG_PORT)
    rc, _ = run([py, "-c", code, test_db_name(root)], cwd=root, timeout=20)
    return rc == 0


def cmd_session_start(data):
    root = root_from(data)
    if not root:
        return
    lines = []
    wt = is_worktree(root)
    cloud = os.environ.get("CLAUDE_CODE_REMOTE") == "true"
    branch = current_branch(root) or "(detached HEAD)"
    no_main = main_missing(root)
    lines.append("Nexotec session status (from .claude/hooks - trust this over memory):")
    if wt:
        where = "worktree " + os.path.basename(root)
    elif cloud:
        where = "CLOUD SESSION (its own copy of the repository)"
    else:
        where = "MAIN CHECKOUT"
    rc, counts = git(root, "rev-list", "--left-right", "--count", "HEAD...origin/main")
    rel = ""
    if rc == 0 and counts:
        ahead, behind = counts.split()
        rel = " - {} ahead / {} behind origin/main".format(ahead, behind)
    lines.append("- Checkout: {} on branch `{}`{}".format(where, branch, rel))
    if cloud and not wt:
        lines.append(
            "  A cloud session works on its own fresh copy, as isolated as a worktree: ticket work "
            "runs here. Run `scripts/dev/bootstrap` first - it also starts this machine's Postgres. "
            "There is no desktop preview; screenshots come from a headless browser (/ticket says how)."
        )
    elif not wt:
        lines.append(
            "  The main checkout stays on `main` and clean; code work happens in a "
            "worktree session. Do not edit or commit here unless Anto asks for it."
        )
    ok, msg = venv_status(root)
    lines.append("- Python: " + msg)

    # Always the same three lines: the paths are fixed per checkout, so a .venv or a
    # database that bootstrap creates later in this session is picked up without a restart.
    venv = os.path.join(root, ".venv")
    env_lines = ['export VIRTUAL_ENV="{}"'.format(venv),
                 'export PATH="{}:$PATH"'.format(os.path.join(venv, "bin")),
                 'export DMS_TEST_DATABASE_URL="{}"'.format(test_db_url(root))]
    if sys.platform == "darwin":
        # WeasyPrint loads Pango by name; macOS does not search Homebrew's lib folders.
        env_lines.append('export DYLD_FALLBACK_LIBRARY_PATH="{}"'.format(DARWIN_LIBRARY_PATH))
    if ok and not pango_loads(root):
        lines.append("- PDF library: WeasyPrint cannot load Pango, so nothing that imports the app runs "
                     "(tests, migrations, the API) - install it (`brew install pango` on macOS), then "
                     "`scripts/dev/bootstrap`")
    name = test_db_name(root)
    if postgres_reachable():
        if ensure_test_db(root):
            lines.append("- Tests: `pytest` runs on Postgres, the lane of record (database `{}`, exported for "
                         "this session)".format(name))
        else:
            lines.append("- Tests: `pytest` is pointed at Postgres database `{}`, which `scripts/dev/bootstrap` "
                         "creates - run it before testing".format(name))
    else:
        start = ("run `scripts/dev/bootstrap`, which starts this machine's Postgres" if cloud else
                 "start Docker Desktop, then run `scripts/dev/bootstrap`")
        lines.append("- Tests: Postgres is not reachable on localhost:5432 - {}. Until then `pytest` fails (it is "
                     "pointed at `{}`); the SQLite fast lane (`scripts/dev/check --fast`) never counts as "
                     "verification (ADR-011)".format(start, name))
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if env_file:
        try:
            with open(env_file, "a") as fh:
                fh.write("\n".join(env_lines) + "\n")
        except OSError:
            pass
    lines.append("- GitHub CLI: " + ("available" if shutil.which("gh") else
                                     "`gh` NOT found - install it (`brew install gh`, `gh auth login`); "
                                     "the PR steps and the stop gate need it"))
    if data.get("permission_mode"):
        note_permission_mode(root, data)
        lines.append("- Permission mode: {} (as this session started; `scripts/dev/gate status` shows the "
                     "mode the Bash hook was last told)".format(mode_words(data.get("permission_mode"))))
    state = start_setup_approvals(root, data)
    approval = setup_approval(state, data.get("session_id"))
    if approval:
        lines.append("- Setup edits: approved by Anto for this session at {} (\"{}\") - KAN-648".format(
            approval.get("at"), approval.get("why")))
    ticket = state.get("ticket")
    if ticket:
        lines.append("- Active ticket: {} ({}), started {}".format(
            ticket.get("id"), ticket.get("url") or ticket.get("page_id"), ticket.get("started")))
        lines.append("  Gates: run `scripts/dev/gate status` to see what push and hand-over still need.")
    else:
        lines.append("- Active ticket: none (ticket work starts with `/ticket KAN-n`)")
    if no_main:
        lines.append("- {}, then `scripts/dev/gate status`. Until then a run on this branch cannot be seen.".format(no_main))
    try:  # KAN-1306: a run's record is read from the branch, so a new session sees what the last one finished
        record = run_record(root, state)
        if is_run(record):
            lines.append("- Run on this branch: {}".format(run_line(root, state, record)))
            if any(rec["strange"] for rec in record.values()):
                lines.append("  This checkout did not build all of it: `scripts/dev/gate rebuild` takes the run over.")
    except Exception:
        pass
    open_items = handover_open(state)
    if open_items:
        lines.append("- OPEN HAND-OVER since {}: {} still missing for the pushed code - finish these before "
                     "new work (`scripts/dev/gate status`).".format(
                         open_items.get("at"), ", ".join(open_items.get("items", []))))
    sys.stdout.write("\n".join(lines) + "\n")


def cmd_session_end(data):
    """KAN-648: Anto's setup approval ends with the session that got it."""
    root = root_from(data)
    if root and load_state(root).get("setup_approvals"):
        end_setup_approvals(root, keep_session=None)


def cmd_session_sync(data):
    """Async: keep the main checkout's `main` current so hooks and new
    worktrees start from the latest policy. Only fast-forwards a clean main."""
    root = root_from(data)
    if not root:
        return
    main = main_checkout(root)
    if not main or not os.path.isdir(main):
        return
    git(main, "fetch", "--quiet", "origin", "main", timeout=60)
    if current_branch(main) not in MAIN_BRANCHES:
        return
    rc, dirty = git(main, "status", "--porcelain", "--untracked-files=no")
    if rc == 0 and not dirty:
        git(main, "merge", "--ff-only", "--quiet", "origin/main", timeout=60)


# --------------------------------------------------------------------------
# PreToolUse: Bash
# --------------------------------------------------------------------------

VENV_TOOLS = ("python", "python3", "pytest", "alembic", "mypy", "lint-imports", "uvicorn")


def _line_count(value):
    """`200`, `+5`, `-5` -> (int, sign) for a head/tail count; None when it is no count."""
    m = re.match(r"^([+-]?)(\d+)$", value or "")
    return (int(m.group(2)), m.group(1)) if m else None


def _prints_too_much(verb, args):
    """Whether `verb args` prints more than WHOLE_READ_MAX_LINES lines of its file argument (KAN-618)."""
    if verb in ("cat", "less", "more", "bat", "batcat", "nl", "tac"):
        return True
    if verb in ("head", "tail"):
        count, i = (10, ""), 0
        while i < len(args):
            a = args[i]
            if a in ("-n", "--lines") and i + 1 < len(args):
                count, i = _line_count(args[i + 1]) or (WHOLE_READ_MAX_LINES + 1, ""), i + 2
                continue
            if a.startswith("--lines="):
                count = _line_count(a.split("=", 1)[1]) or (WHOLE_READ_MAX_LINES + 1, "")
            elif a.startswith("-n") and len(a) > 2:
                count = _line_count(a[2:]) or (WHOLE_READ_MAX_LINES + 1, "")
            elif re.match(r"^-\d+$", a):
                count = (int(a[1:]), "")
            elif a.startswith(("-c", "--bytes")):
                return True  # bytes, not lines: no line bound
            i += 1
        n, sign = count
        return (verb == "head" and sign == "-") or (verb == "tail" and sign == "+") or n > WHOLE_READ_MAX_LINES
    if verb == "sed":
        if any(a.startswith(("-i", "--in-place")) for a in args):
            return False  # a write, judged as one
        quiet = any(a in ("--quiet", "--silent") or re.match(r"^-[a-zA-Z]*n[a-zA-Z]*$", a) for a in args)
        if not quiet:
            return True  # without -n, sed prints every input line
        scripts = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-e", "--expression")]
        if not scripts:
            scripts = [a for a in args if not a.startswith("-")][:1]
        for script in scripts:
            for part in re.split(r"[;\n]", script):
                part = part.strip()
                if not part.endswith("p"):
                    continue
                address = part[:-1].strip()
                if not address or "~" in address or "!" in address:
                    return True  # a bare `p`, a step (`1~1p`) or a negation (`$!p`) has no line bound
                m = re.match(r"^(\d+)\s*,\s*(\d+|\$|\+\d+)$", address)
                if m:
                    start, end = int(m.group(1)), m.group(2)
                    if end == "$":
                        return True
                    span = int(end[1:]) + 1 if end.startswith("+") else int(end) - start + 1
                    if span > WHOLE_READ_MAX_LINES:
                        return True
                elif "," in address:
                    return True  # a range bounded by a pattern has no line bound
        return False
    return False


def whole_read_problem(words, redirects, where, root):
    """KAN-618: a shell command that would print a WHOLE_READ_GUARDED file whole."""
    if not (words and root):
        return None
    verb = os.path.basename(words[0])
    rootn = os.path.normpath(root)
    hits = []
    for tok in words[1:] + [t for op, t in redirects if op == "<"]:
        if tok.startswith("-"):
            continue
        rel = os.path.relpath(os.path.normpath(os.path.join(where, os.path.expanduser(tok))), rootn)
        if rel.replace(os.sep, "/") in WHOLE_READ_GUARDED:
            hits.append(rel.replace(os.sep, "/"))
    if not hits or not _prints_too_much(verb, words[1:]):
        return None
    return ("`{}` would print `{}` ({}) whole, or more than {} lines of it. Look a schema or operation up with "
            "`scripts/dev/api-type <SchemaName | /v1/path>`, or find the lines with `grep -n` and print at most "
            "{} of them (`sed -n 'A,Bp'`).".format(verb, hits[0], WHOLE_READ_GUARDED[hits[0]],
                                                   WHOLE_READ_MAX_LINES, WHOLE_READ_MAX_LINES))


def whole_read_tool_problem(root, tool_input):
    """KAN-618: the Read tool on a WHOLE_READ_GUARDED file needs a `limit` of at most
    WHOLE_READ_MAX_LINES. Not a `Read(...)` deny rule in settings.json: Claude Code applies such a
    rule to `grep` and Grep on the same path too, and searching the file must keep working."""
    path = (tool_input or {}).get("file_path") or ""
    if not (root and path):
        return None
    rel = os.path.relpath(os.path.normpath(path), os.path.normpath(root)).replace(os.sep, "/")
    if rel not in WHOLE_READ_GUARDED:
        return None
    limit = (tool_input or {}).get("limit")
    if isinstance(limit, int) and 0 < limit <= WHOLE_READ_MAX_LINES:
        return None
    return ("`{}` is {} - never read it whole. Look a schema or operation up with `scripts/dev/api-type "
            "<SchemaName | /v1/path>`, or find the lines with `grep -n` and Read them with an `offset` and a "
            "`limit` of at most {}.".format(rel, WHOLE_READ_GUARDED[rel], WHOLE_READ_MAX_LINES))


def cmd_pre_read(data):
    path = ((data.get("tool_input") or {}).get("file_path") or "")
    if not path.replace(os.sep, "/").endswith(tuple(WHOLE_READ_GUARDED)):
        return  # every other Read: no git call, nothing to say
    root = toplevel(os.path.dirname(path))
    problem = whole_read_tool_problem(root, data.get("tool_input"))
    if problem:
        pre_decision("deny", problem)


def cmd_pre_bash(data):
    start = data.get("cwd") or os.getcwd()
    session_root = toplevel(start)
    if not session_root:
        return
    command = (data.get("tool_input") or {}).get("command", "")
    reviewer = data.get("agent_type") == "reviewer"
    if not reviewer:
        note_permission_mode(session_root, data)  # before `scripts/dev/gate status` reads it (KAN-1019)
    denies, asks, notes = [], [], []
    moved = None  # the tree-changing git command seen earlier in this command line
    starting = None  # the ticket a `gate start` earlier in this command line makes active (KAN-1306)
    evidence_roots = []  # checkouts whose push may need an evidence commit first (KAN-647)
    preserved_asked = {}  # root -> preserved files this command asks Anto about (KAN-418)
    interpreters = []  # (where, root) of each interpreter command: here-documents are its program (KAN-700)

    def judge(target, root, how=""):
        decision, why = write_decision(data, root, target)  # "allow": approved setup edit (KAN-648)
        if decision == "deny":
            denies.append(why + how)
        elif decision == "ask":
            rel = os.path.relpath(target, os.path.normpath(root)).replace(os.sep, "/")
            if is_preserved(rel):
                preserved_asked.setdefault(root, []).append(rel)
                why += preserved_note(root, rel)
            asks.append(why + how)

    for words, redirects, where in located_commands(command, start):
        root = toplevel(where) or session_root
        for target in write_targets(words, redirects, where):
            judge(target, root)
        try:  # a parser slip may cost this rail, never the gates below (the content check still runs after)
            tool, _ops = fixer_operands(words)
            for target in fixer_targets(words, where, root):
                judge(target, root, " (`{}` rewrites it - KAN-642)".format(tool))
            for program in inline_programs(words, redirects):
                for target in program_write_targets(program, where):
                    judge(target, root, " (the `{}` program in this command writes it - KAN-700)"
                          .format(os.path.basename(words[0])))
                if "nexotec-gates" in program:
                    denies.append("The gate state is written only by the hooks and `scripts/dev/gate`; read it "
                                  "with `scripts/dev/gate status`.")
            if is_interpreter(words):
                interpreters.append((where, root))
        except Exception:
            pass
        if words and os.path.basename(words[0]).startswith(INTERPRETERS) and \
                any("nexotec-gates" in w for w in words[1:]):
            denies.append("The gate state is written only by the hooks and `scripts/dev/gate`; read it with "
                          "`scripts/dev/gate status`.")
        problem = whole_read_problem(words, redirects, where, root)
        if problem:
            denies.append(problem)
        if types_check_status(words):
            denies.append("The `{}` commit status is posted by the push hook from the recorded check result, "
                          "never by a command typed here (KAN-625). Run `scripts/dev/check`, then push."
                          .format(CHECK_STATUS_CONTEXT))
        if types_evidence_commit(words, where, redirects) or (
                any(m in command for m in HOOK_MADE) and git_verb(words)[0] in ("commit", "commit-tree")):  # `printf … | git commit-tree -F -`
            denies.append("A commit carrying `{}` or `{}` is made only by the gates, from what they recorded: the "
                          "first by the push hook after `scripts/dev/check` (KAN-647), the second by `scripts/dev/gate "
                          "seal` (KAN-1306).".format(*HOOK_MADE))
        if reviewer:
            problem = reviewer_problem(words, redirects, where, root)
            if problem:
                denies.append("The reviewer is read-only and this command is not: {} (`{}`). Report what you "
                              "would change as a finding instead.".format(problem, " ".join(words[:4])))
        if not words:
            continue
        verb, args = git_verb(words)
        if verb == "push":
            if moved:
                denies.append("`git push` follows `{}` in the same command, so it would push a commit the "
                              "gate never saw. Run `git push` as its own command once `scripts/dev/check` has "
                              "passed for what you are pushing.".format(moved))
            denies.extend(push_problems(root, args, notes))
            if push_mode(args) == "push" and "--tags" not in args and \
                    all(src == "HEAD" for src, _dst in push_pairs(args, current_branch(root))):
                evidence_roots.append(root)
        elif verb == "commit":
            if "--no-verify" in args or "n" in option_letters(args, takes_value="mFcCt", takes_attached="Su"):
                denies.append("`git commit --no-verify` is never allowed; fix what the hook reports instead.")
            if current_branch(root) in MAIN_BRANCHES:
                denies.append("Never commit on `main`. Create a branch first, e.g. "
                              "`git switch -c kan-<n>-<short-slug>`.")
            problem = next_ticket_problem(root, typed_ticket(args, command), starting, "--amend" in args)
            if problem:
                denies.append(problem)
        if verb in TREE_CHANGING_GIT:
            moved = "git " + verb
        gate_cmd = gate_cli_command(words)
        if gate_cmd == "start":
            starting = next((w for w in words if re.match(r"^KAN-\d+$", w)), None)
        elif gate_cmd == "seal":
            moved = "scripts/dev/gate seal"  # it makes a commit: the push's evidence commit goes on top of it
        if gate_cmd == "stamp-checks":
            denies.append("Only `scripts/dev/check` records a check result - run the check.")
        elif gate_cmd == "waive" and not any(t.endswith("scripts/dev/gate") for t in words[:3]):
            denies.append("Waivers go through `scripts/dev/gate waive <gate> \"<reason>\"`, which asks Anto.")
        elif gate_cmd == "approve-setup":
            # KAN-648: one prompt for the whole session - put to Anto only where he is at the keyboard.
            if reviewer or data.get("permission_mode") not in ATTENDED_MODES:
                denies.append("`scripts/dev/gate approve-setup` is asked only in an attended session (default, "
                              "acceptEdits or plan mode); this one runs in `{}`{}. Setup edits stay refused "
                              "here (KAN-255). ".format(
                                  data.get("permission_mode") or "unknown", " as the reviewer" if reviewer else "")
                              + PARK_AT_DESK)
            elif not approve_setup_reason(words):
                denies.append('usage: scripts/dev/gate approve-setup "<why this session changes the setup>"')
            else:
                asks.append("Anto: let this session edit the setup (.claude/hooks/, .claude/agents/, "
                            ".claude/settings.json, .claude/settings.local.json, scripts/dev/) without a prompt per edit, until it ends? "
                            "Reason given: \"{}\". Preserved app/core files and `git push` keep asking; other "
                            "sessions and unattended modes stay refused (KAN-648).".format(approve_setup_reason(words)))
        elif gate_cmd == "approve-preserved":
            # KAN-418: Anto approves a preserved file's content - asked every time, never unattended.
            files = operands(words[words.index("approve-preserved") + 1:]) if "approve-preserved" in words else []
            rels = [os.path.relpath(os.path.normpath(os.path.join(where, f)), os.path.normpath(root))
                    .replace(os.sep, "/") for f in files]
            if not any(t.endswith("scripts/dev/gate") for t in words[:3]):
                denies.append("Preserved files are approved through `scripts/dev/gate approve-preserved <file>`, "
                              "which asks Anto.")
            elif reviewer or data.get("permission_mode") not in ATTENDED_MODES:
                denies.append("`scripts/dev/gate approve-preserved` is asked only in an attended session (default, "
                              "acceptEdits or plan mode); this one runs in `{}` (KAN-255, KAN-418). Say in the ticket's "
                              "note which preserved file changed. ".format(data.get("permission_mode") or "unknown")
                              + PARK_AT_DESK)
            elif not rels or not all(is_preserved(r) for r in rels):
                denies.append("usage: scripts/dev/gate approve-preserved <file on CLAUDE.md's preserve-verbatim "
                              "list>... (got: {})".format(", ".join(rels) or "none"))
            else:
                diff = git(root, "diff", "-U1", "refs/remotes/origin/main", "--", *rels)[1].splitlines()
                asks.append("Anto: approve {} as it is now ({}) for {}? On CLAUDE.md's preserve-verbatim list; a "
                            "later change needs a new approval (KAN-418).\n{}".format(
                                ", ".join(rels), "; ".join(drift_stat(root, r) for r in rels),
                                (load_state(root).get("ticket") or {}).get("id") or "no active ticket",
                                "\n".join(diff[:30] + (["…"] if len(diff) > 30 else []))))
        # Another checkout's Python environment runs that checkout's code - and a bare
        # tool in another checkout runs THIS session's environment against it.
        here = root
        executed = words[:2] if words[0] in ("source", ".") else words[:1]
        for tok in executed:
            if ".venv/" in tok:
                path = os.path.normpath(os.path.join(where, os.path.expanduser(tok)))
                own = os.path.normpath(os.path.join(here, ".venv"))
                if not (path == own or path.startswith(own + os.sep)):
                    denies.append(
                        "`{}` belongs to another checkout's .venv, whose editable install imports THAT "
                        "checkout's `app` package - you would run the wrong code. In {} use its own "
                        "`.venv/bin/...` (run `scripts/dev/bootstrap` there once).".format(tok, here))
                    break
        if os.path.normpath(here) != os.path.normpath(session_root) and words[0] in VENV_TOOLS:
            denies.append(
                "`{}` runs in {}, but the bare command resolves to this session's .venv, which imports this "
                "session's `app` - the wrong code. Call that checkout's own `.venv/bin/{}` instead (run "
                "`scripts/dev/bootstrap` there once).".format(words[0], here, words[0]))
    # KAN-700: in a command line that runs an interpreter, a here-document is that program, not data
    try:
        for body in heredoc_bodies(command) if interpreters else []:
            for where, root in dict.fromkeys(interpreters):
                for target in program_write_targets(body, where):
                    judge(target, root, " (a here-document run by an interpreter in this command writes it - "
                                        "KAN-700)")
            if "nexotec-gates" in body:
                denies.append("The gate state is written only by the hooks and `scripts/dev/gate`; read it with "
                              "`scripts/dev/gate status`.")
    except Exception:
        pass
    if denies:
        pre_decision("deny", "Blocked by the Nexotec gates:\n- " + "\n- ".join(dict.fromkeys(denies)))
    elif asks:
        for root, rels in preserved_asked.items():
            note_preserved_ask(root, data, rels)  # a yes at this prompt approves what the command leaves
        pre_decision("ask", "\n".join(dict.fromkeys(asks)))
    else:
        # KAN-647: never for a push the gates stop or ask about. The harness's own permission prompt
        # (`git push*` is an `ask` rule) comes after this hook, and a push can still fail: the
        # PostToolUse hook drops the commit again when the push did not land; a declined prompt
        # runs no PostToolUse, and the commit then waits, unpushed, for the next push (never two).
        for root in dict.fromkeys(evidence_roots):
            add_evidence_commit(root)
        if notes:
            # Said, not decided: no permissionDecision, so the push's own permission prompt still asks.
            emit({"systemMessage": "\n".join(dict.fromkeys(notes))})


# --------------------------------------------------------------------------
# PreToolUse: Edit / Write / MultiEdit / NotebookEdit
# --------------------------------------------------------------------------


def cmd_pre_edit(data):
    ti = data.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path") or ""
    if not path:
        return
    if data.get("agent_type") == "reviewer":
        pre_decision("deny", "The reviewer is read-only - report the change as a finding instead.")
        return
    root = root_from(data)
    abspath = os.path.normpath(os.path.join(data.get("cwd") or root or os.getcwd(), os.path.expanduser(path)))
    decision, why = write_decision(data, root, abspath)
    if decision == "ask" and root:
        rel = os.path.relpath(abspath, os.path.normpath(root)).replace(os.sep, "/")
        if is_preserved(rel):
            why += preserved_note(root, rel)
            note_preserved_ask(root, data, [rel])  # a yes at this prompt approves the edit's result (KAN-418)
    if decision:
        pre_decision(decision, why)


# --------------------------------------------------------------------------
# PreToolUse: Notion connector tools
# --------------------------------------------------------------------------


def notion_tool(tool_name):
    """'mcp__claude_ai_Notion__notion-update-page' -> 'notion-update-page'."""
    if "notion" not in (tool_name or "").lower():
        return None
    return tool_name.split("__")[-1].lower()


# The names the Notion server appears under (KAN-640): the claude.ai connector on the Mac and in the
# desktop app, and the cloud session's. settings.json allows each, and the selftest holds it to that.
NOTION_SERVERS = ("mcp__claude_ai_Notion", "mcp__Notion")
NOTION_CREATED_MAX = 200  # pages a session created, kept for the replace_content rule (KAN-685)


def notion_decision(data, state=None):
    """(decision, reason) for a Notion tool call, or None for a read.

    Every Notion write is allowed without Anto's click (Anto, 2026-10-11:
    "you are free to update Notion, I don't need to allow it every time").
    The reviewer stays read-only. What a write to a page other than the
    active ticket changed is said in the reply and the PR, not in a prompt.

    One write shape is refused (KAN-685): `notion-update-page` with `replace_content` writes the
    whole page from what this session fetched, so on a page parallel sessions edit (the Gap
    Analysis, a PRD, the Target Architecture) it silently removes an edit made since. It stays
    allowed on the session's active ticket and on pages this session created."""
    tool = notion_tool(data.get("tool_name"))
    if not tool or tool.startswith(NOTION_READ_PREFIXES):
        return None
    if data.get("agent_type") == "reviewer":
        return "deny", "The reviewer is read-only - report the Notion change as a finding instead."
    ti = data.get("tool_input") or {}
    if tool == "notion-update-page" and str(ti.get("command", "")).lower() == "replace_content":
        state = state or {}
        page = notion_id(ti.get("page_id"))
        own = {c.get("page") for c in state.get("notion_created") or [] if c.get("session") == data.get("session_id")}
        if not page or (page != (state.get("ticket") or {}).get("page_id") and page not in own):
            return "deny", (
                "`replace_content` rewrites the whole page from what this session fetched, so an edit another "
                "session made since would silently disappear (KAN-685). Edit the page in place instead: "
                "`update_content` (search and replace) or `insert_content`. When an `old_str` no longer matches, "
                "fetch the page again and apply the edit to what is there - never replace the page. "
                "`replace_content` is allowed only on the active ticket (`scripts/dev/gate start`) and on pages "
                "this session created.")
    return "allow", "Notion write ({}) - Anto allows every Notion write (2026-10-11)".format(tool)


ANTO_REVIEW = "Anto Review"
ATTENDED_SESSION = "Attended Session"
# The two Statuses a ticket waits for Anto in: with a question (ADR-126), or for his desk (ADR-281).
PARKED_STATUSES = (ANTO_REVIEW, ATTENDED_SESSION)


def ticket_write_facts(tool_input):
    """What a write to the active ticket did that the Stop gate reads (KAN-639): the Status it
    set, if any, and whether it wrote a callout - where a business question for Anto goes."""
    ti = tool_input if isinstance(tool_input, dict) else {}
    facts = {}
    props = ti.get("properties")
    if isinstance(props, dict) and isinstance(props.get("Status"), str):
        facts["status"] = props["Status"]
    texts = [ti.get("content"), ti.get("new_str")] + [
        u.get("new_str") for u in ti.get("content_updates") or [] if isinstance(u, dict)]
    if any(isinstance(t, str) and "<callout" in t.lower() for t in texts):
        facts["callout"] = True
    return facts


def parked_for_anto(notion_events):
    """The ticket waits for Anto - with a business question (CLAUDE.md, ADR-126) or for his desk
    (ADR-281 (5), KAN-1019): among these writes, the latest Status set is Anto Review or Attended
    Session, and one of them wrote the callout that holds the question, or the note on what is left."""
    statuses = [e.get("status") for e in notion_events if e.get("status")]
    return bool(statuses) and statuses[-1] in PARKED_STATUSES and any(e.get("callout") for e in notion_events)


def cmd_pre_notion(data):
    root = root_from(data)
    decision = notion_decision(data, load_state(root) if root else {})
    if decision:
        pre_decision(*decision)


# --------------------------------------------------------------------------
# PreToolUse: Render's connector (KAN-686)
# --------------------------------------------------------------------------


def render_decision(tool_name):
    """(decision, reason) for a Render connector tool, or None. Sessions read staging; nothing a session
    does changes Render - a deploy is triggered by a merge (Anto, 2026-11-13). Reads are left to
    settings.json's allow list; every other tool is denied, whatever the server is called."""
    server, _, tool = (tool_name or "").rpartition("__")
    if "render" not in server.lower() or tool in RENDER_READ_TOOLS:
        return None
    return "deny", ("`{}` is not one of Render's read tools. Sessions read staging through the connector - "
                    "services, deploys, events, logs, metrics, Postgres and read-only SQL - and never change it: "
                    "a deploy is triggered by a merge, a data correction goes through the API as a platform_admin "
                    "(KAN-686, Anto 2026-11-13; `.claude/README.md`, «Staging»).".format(tool or tool_name))


def cmd_pre_render(data):
    decision = render_decision(data.get("tool_name"))
    if decision:
        pre_decision(*decision)


def created_page_ids(response):
    """The ids of the pages a `notion-create-pages` answer reports - `pages[].id` and `pages[].url` only,
    read from its JSON (the answer is a JSON object, or text blocks holding one). Anything else in the
    answer (a parent, an ancestor, a relation target) is not taken: an id taken wrongly would open a
    shared page to `replace_content`, so an answer that cannot be read records nothing (KAN-685)."""
    def objects(value):
        if isinstance(value, dict):
            if value.get("type") == "text" and isinstance(value.get("text"), str):
                yield from objects(value["text"])
            else:
                yield value
        elif isinstance(value, list):
            for item in value:
                yield from objects(item)
        elif isinstance(value, str):
            try:
                yield from objects(json.loads(value))
            except ValueError:
                return
    found = set()
    for obj in objects(response):
        pages = obj.get("pages")
        for page in pages if isinstance(pages, list) else []:
            if isinstance(page, dict):
                found.update(filter(None, (notion_id(page.get("id")), notion_id(page.get("url")))))
    return found


def record_created_pages(root, data):
    """After `notion-create-pages`: remember the pages it made, for this session (KAN-685)."""
    made = created_page_ids(data.get("tool_response")) - KANBAN_IDS
    if not made:
        return

    def remember(st):
        created = st.setdefault("notion_created", [])
        created.extend({"page": page, "session": data.get("session_id"), "at": now()} for page in sorted(made))
        del created[:-NOTION_CREATED_MAX]
    update_state(root, remember)


# --------------------------------------------------------------------------
# PostToolUse: record evidence
# --------------------------------------------------------------------------


def is_screenshot(tool_name, tool_input):
    """A screenshot of the running app: the desktop preview / built-in browser, or a
    Playwright capture of localhost. Anything else is registered with `gate evidence`."""
    name = (tool_name or "").lower()
    ti = tool_input if isinstance(tool_input, dict) else {}
    if any(p in name for p in PREVIEW_TOOLS):
        if "screenshot" in name:
            return True
        if name.endswith("computer") and str(ti.get("action", "")).lower() in ("screenshot", "zoom"):
            return True
        if name.endswith("browser_batch"):
            for item in ti.get("actions") or []:
                if isinstance(item, dict) and str(item.get("name", "")).lower().endswith("computer") and \
                        str((item.get("input") or {}).get("action", "")).lower() in ("screenshot", "zoom"):
                    return True
        return False
    if name == "bash":
        return bool(re.search(r"playwright\S*\s+screenshot\b.*https?://(localhost|127\.0\.0\.1)[:/]",
                              str(ti.get("command", ""))))
    return False


def cmd_post_tool(data):
    root = root_from(data)
    if not root:
        return
    name = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        # Evidence is keyed by tree hash; an edit's only bookkeeping is the preserved files' content (KAN-418)
        blocked = preserved_post(root, data)
        if blocked:
            emit({"decision": "block", "reason": blocked})
        return
    if is_screenshot(name, ti):
        append_event(root, "screenshot", tool=name, tree=fingerprint(root), ticket=active_ticket(load_state(root)))
        return
    tool = notion_tool(name)
    if tool == "notion-create-pages":
        record_created_pages(root, data)
        return
    if tool in NOTION_TICKET_WRITES or tool == "notion-fetch":
        # KAN-1306: a write to the page of any ticket of the run is that ticket's evidence; a page read back
        # tells a session that took the run over what the one before it wrote there
        state = load_state(root)
        ticket = known_pages(root, state).get(notion_id(ti.get("page_id") or ti.get("id")))
        facts = dict(page_read_facts(data.get("tool_response")), read=True) if tool == "notion-fetch" else ticket_write_facts(ti)
        if not ticket and facts.get("names") and built_elsewhere(state, facts["names"]):
            ticket = facts["names"]  # taken off before this session: no seal names its page, the page names the ticket
        if ticket:
            append_event(root, "notion", tool=tool, ticket=ticket, session=data.get("session_id"), **facts)
        return
    if name == "Bash":
        located = list(located_commands(ti.get("command", ""), data.get("cwd") or root))
        merged = [toplevel(where) or root for words, _r, where in located
                  if git_verb(words)[0] in ("merge", "pull", "commit")]
        # KAN-683: a merge of main (or the commit that concludes a conflicted one) - carry the evidence
        # when the ticket's change is unchanged, or say that the resolution needs review. Said together
        # with the push's notes below: a hook emits one answer.
        context = [carry_note(carry_merge_evidence(merged[-1])), commit_name_note(merged[-1])] if merged else []
        # KAN-648: the approve-setup prompt was answered yes and the CLI ran - bind it to this session
        for words, _redirects, where in located:
            why = approve_setup_reason(words)
            if why and data.get("permission_mode") in ATTENDED_MODES and data.get("agent_type") != "reviewer" \
                    and not (data.get("tool_response") or {}).get("interrupted") \
                    and bind_setup_approval(toplevel(where) or root, data.get("session_id"), why):
                context.append("Setup edits approved for this session (KAN-648): writes to .claude/hooks/, "
                               ".claude/agents/, .claude/settings(.local).json and scripts/dev/ no longer ask until the "
                               "session ends. Preserved app/core files and `git push` still ask.")
        for words, _redirects, where in located:
            verb, args = git_verb(words)
            if verb == "push" and push_mode(args) == "push":
                pushed = toplevel(where) or root
                if push_landed(pushed, args):
                    append_event(pushed, "push", session=data.get("session_id"), head=head_commit(pushed),
                                 tree=head_tree(pushed), branch=current_branch(pushed),
                                 ticket=active_ticket(load_state(pushed)), main=merge_base_main(pushed))
                    # KAN-625: the check result goes onto each pushed commit, from the recorded evidence.
                    context += [check_status_note(post_check_status(pushed, src), pushed)
                                for src, _dst in push_pairs(args, current_branch(pushed)) if src]
                else:
                    # KAN-647: no stray empty commit after a failed push - only for a push to a named remote,
                    # whose tracking ref says whether it landed (a push to a URL updates none).
                    remote = (push_positionals(args) or ["origin"])[0]
                    if git(pushed, "remote", "get-url", remote)[0] == 0 and "://" not in remote and ":" not in remote:
                        drop_unpushed_evidence_commit(pushed)
                break
        out = {}
        try:  # KAN-418: whatever this command wrote, the preserved files must still be main's or approved
            blocked = preserved_post(root, data)
        except Exception:
            blocked = None
        if blocked:
            out.update({"decision": "block", "reason": blocked})
        if any(context):
            out["hookSpecificOutput"] = {"hookEventName": "PostToolUse",
                                         "additionalContext": "\n".join(n for n in context if n)}
        if out:
            emit(out)


# --------------------------------------------------------------------------
# The check result as a commit status on the PR (KAN-625)
# --------------------------------------------------------------------------

# GitHub's two endpoints that write a check result onto a commit: `repos/<o>/<r>/statuses/<sha>`
# and `repos/<o>/<r>/check-runs`. Both only write; reading goes through `commits/<ref>/statuses`
# and `commits/<ref>/check-runs`, which this does not match.
STATUS_WRITE_PATH = re.compile(r"(?:^|/)repos/[^/]+/[^/]+/(?:statuses/[^/?]+|check-runs)/?(?:\?|$)")


def types_check_status(words):
    """True for a typed command that would write a check result onto a commit itself: a `gh`,
    `curl` or similar call to a commit-status or check-run write path - whatever the context,
    and however the fields are passed (`-f k=v`, `-fk=v`, `--input file`, a variable) - or an
    interpreter one-liner naming the `nexotec/check` context. Reading statuses, searching for the
    name and naming it in a PR body stay allowed. A path built in a variable or a script file
    is not seen: this is a rail against the plain mistake, not a boundary (ADR-129)."""
    if not words:
        return False
    base = os.path.basename(words[0])
    if base.startswith(INTERPRETERS):
        return any(CHECK_STATUS_CONTEXT in w for w in words[1:])
    return base in ("gh", "curl", "wget", "http", "https") and \
        any(STATUS_WRITE_PATH.search(w) for w in words[1:])


def selection_tag(selection):
    """The few words of a KAN-1075 selection that the `nexotec/check` status carries right after the
    scope, ahead of the counts, so the 140-character cut never takes them: «selected 92 test modules»
    or «whole backend suite». The full selection is in the record and the evidence trailer."""
    text = str(selection or "").strip()
    if not text or text == "none":
        return ""
    if text.startswith("whole suite"):
        return "whole backend suite"
    picked = re.match(r"selected (\d+) test modules", text)
    if picked:
        return "selected {} test modules".format(picked.group(1))
    return text[:40]


def check_status_payload(checks, tree):
    """The `nexotec/check` status for a commit whose tree is `tree`, built from the recorded check
    (`state["checks"]`) - or None when that record is not a pass for exactly this tree. A
    lane-limited pass says which lanes ran («frontend only»), so a reader sees what did not."""
    if not tree or not isinstance(checks, dict) or checks.get("result") != "pass" or checks.get("tree") != tree:
        return None
    lanes = [str(lane) for lane in checks.get("lanes") or []]
    if not lanes:
        scope = "no lane covers this change"
    elif "not_run" not in checks:
        scope = ", ".join(lanes)  # recorded by a check that did not say what it left out
    elif checks["not_run"]:
        scope = ", ".join(lanes) + " only"
    else:
        scope = "all lanes"
    tag = selection_tag(checks.get("selection"))  # KAN-1075: which backend tests ran, before the cut can reach it
    description = "{}{} · tree {} · {}".format(scope, " · " + tag if tag else "", tree[:12],
                                               checks.get("counts") or "no test counts recorded")
    if len(description) > CHECK_STATUS_MAX:
        description = description[:CHECK_STATUS_MAX - 1] + "…"
    return {"state": "success", "context": CHECK_STATUS_CONTEXT, "description": description}


def post_check_status(root, commit):
    """Post `nexotec/check` on `commit` from the recorded evidence and record what happened as a
    `check-status` event: posted, refused (GitHub's or the proxy's own words) or no-evidence. The
    tree is read from the commit here, never taken from a caller. There is no other way to post
    it: a refusal is recorded and reported, not worked around (KAN-625, criterion 4).

    A commit whose message carries the evidence marker is for pr-light's evidence step alone to judge
    (KAN-696): nothing is posted on it, so the two writers of the context never disagree on one commit;
    it is recorded as `skipped-evidence-commit`."""
    rc, sha = git(root, "rev-parse", "--verify", "--quiet", commit + "^{commit}")
    rc2, tree = git(root, "rev-parse", "--verify", "--quiet", commit + "^{tree}")
    if rc != 0 or rc2 != 0:
        return None
    rc3, message = git(root, "log", "-1", "--format=%B", sha)
    payload = check_status_payload(load_state(root).get("checks"), tree)
    if rc3 != 0:
        event = {"commit": sha, "tree": tree, "result": "no-evidence", "detail": "its message could not be read"}
    elif EVIDENCE_MARKER in message:
        event = {"commit": sha, "tree": tree, "result": "skipped-evidence-commit",
                 "detail": "its message carries {} - pr-light's evidence step judges it (KAN-647)".format(
                     EVIDENCE_MARKER)}
    elif payload is None:
        event = {"commit": sha, "tree": tree, "result": "no-evidence",
                 "detail": "no recorded pass for tree {}".format(tree[:12])}
    else:
        _data, problem = gh_api(root, "repos/{owner}/{repo}/statuses/" + sha, fields=payload)
        event = {"commit": sha, "tree": tree, "result": "refused" if problem else "posted",
                 "detail": problem or payload["description"]}
    append_event(root, "check-status", **event)
    return event


def check_status_note(event, root=None):
    """What the session is told when the status did not reach GitHub; '' when it did."""
    if not event or event.get("result") == "posted":
        return ""
    if event.get("result") == "skipped-evidence-commit":
        judged = evidence_verdict(root, event.get("commit") or "HEAD") if root else None
        if judged and judged.get("state") != "success":
            return ("{} carries the evidence trailer, but pr-light's evidence step will post `{}` = `{}` on it: "
                    "{} (KAN-647, KAN-696). Fix that before the hand-over.".format(
                        (event.get("commit") or "?")[:10], CHECK_STATUS_CONTEXT, judged.get("state"),
                        judged.get("description")))
        return ("{} is the evidence commit: pr-light's evidence step posts `{}` on it, the hook does not "
                "(KAN-647, KAN-696). Say so in the PR.".format((event.get("commit") or "?")[:10], CHECK_STATUS_CONTEXT))
    carried = evidence_verdict(root, event.get("commit") or "HEAD") if root and event.get("result") == "refused" else None
    if carried and carried.get("state") == "success":
        return ("The `{}` status could not be written from here ({}), so the push carried it as the evidence "
                "commit {}: pr-light's evidence step posts it on the PR (KAN-647). Say so in the PR."
                .format(CHECK_STATUS_CONTEXT, event.get("detail"), event["commit"][:10]))
    return ("The `{}` commit status was NOT posted on {} ({}): {} Say so in the PR and the hand-over; do not "
            "post it any other way (KAN-625).".format(CHECK_STATUS_CONTEXT, (event.get("commit") or "?")[:10],
                                                     event.get("result"), event.get("detail")))


def ensure_check_status(root, state, pushes):
    """At the hand-over: post the status for the last push when no attempt is on record or the
    last one failed for a reason that may pass (a timeout). A refusal with an HTTP status, or a
    push without evidence, is final and is not repeated at every stop."""
    head = (pushes[-1] if pushes else {}).get("head")
    if not head:
        return
    prior = latest(events(state, "check-status"), commit=head)
    if prior and (prior.get("result") != "refused" or "(HTTP " in (prior.get("detail") or "")):
        return
    post_check_status(root, head)


# --------------------------------------------------------------------------
# The check result as an evidence commit, where the status write is refused (KAN-647, ADR-129 (2))
# --------------------------------------------------------------------------

# The trailer that marks a hook-made evidence commit. Only the push hook writes one; a typed
# commit carrying it is refused (`types_evidence_commit`). The evidence step of
# `.github/workflows/pr.yml`'s pr-light job turns a verified one into the `nexotec/check` status
# (`evidence_verdict`; KAN-909 folded the former check-evidence workflow into it).
EVIDENCE_MARKER = "Nexotec-Check-Evidence:"
EVIDENCE_VERSION = "1"
EVIDENCE_FIELD = re.compile(
    r"^(Nexotec-Check-Evidence|Tree|Lanes|Not-Run|Counts|Selection|Recorded|Seconds|Load): ?(.*)$", re.MULTILINE)


def parse_lane_seconds(text):
    """{lane: seconds} from `backend:903,frontend:410,total:958`; what does not parse is left out
    (KAN-1118: a record, never a gate)."""
    found = {}
    for part in (text or "").split(","):
        name, _, value = part.strip().partition(":")
        if name and value.strip().isdigit():
            found[name.strip()] = int(value)
    return found


def lane_seconds_text(seconds):
    """`backend 903 s, frontend 410 s, total 958 s` for the trailer, or "not recorded"."""
    if not isinstance(seconds, dict) or not seconds:
        return "not recorded"
    return ", ".join("{} {} s".format(name, value) for name, value in seconds.items())


def evidence_message(checks, tree):
    """The message of the evidence commit for `tree`, from the recorded check - or None when that
    record is not a pass for exactly this tree (the same rule as `check_status_payload`)."""
    if check_status_payload(checks, tree) is None:
        return None
    not_run = checks.get("not_run")
    lines = [
        "nexotec/check evidence for tree {} (KAN-647)".format(tree[:12]),
        "",
        "Made by the push hook because this session cannot write the commit status.",
        "Empty on purpose: pr-light's evidence step posts nexotec/check from it.",
        "",
        "{} {}".format(EVIDENCE_MARKER, EVIDENCE_VERSION),
        "Tree: {}".format(tree),
        "Lanes: {}".format(", ".join(str(lane) for lane in checks.get("lanes") or []) or "none"),
        "Not-Run: {}".format("unknown" if not_run is None else (", ".join(str(n) for n in not_run) or "none")),
        "Counts: {}".format(checks.get("counts") or "none recorded"),
        # KAN-1075: the backend tests a selection ran, or the whole suite and why.
        "Selection: {}".format(checks.get("selection") or "none"),
        "Recorded: {}".format(checks.get("at") or "unknown"),
        # KAN-1118: what the run cost, read by the delivery yardstick; never part of the verdict.
        "Seconds: {}".format(lane_seconds_text(checks.get("seconds"))),
        "Load: {}".format(checks.get("load") or "not recorded"),
    ]
    return "\n".join(lines) + "\n"


HOOK_MADE = (EVIDENCE_MARKER, "Nexotec-Ticket-Seal:")  # trailers only the gates write (KAN-647, KAN-1306)


def parse_evidence(message):
    """The evidence fields of a commit message (lower-case keys), or None when it carries no marker."""
    if EVIDENCE_MARKER not in (message or ""):
        return None
    return {key.lower(): value.strip() for key, value in EVIDENCE_FIELD.findall(message)}


def commit_facts(root, commit):
    """(sha, tree, [parent trees], message) of `commit`, or None when it is not a commit here."""
    rc, sha = git(root, "rev-parse", "--verify", "--quiet", commit + "^{commit}")
    if rc != 0:
        return None
    rc, out = git(root, "show", "-s", "--format=%T%n%P", sha)
    if rc != 0:
        return None
    tree, _, parents = out.partition("\n")
    parent_trees = []
    for parent in parents.split():
        rc, ptree = git(root, "rev-parse", parent + "^{tree}")
        parent_trees.append(ptree if rc == 0 else None)
    rc, message = git(root, "show", "-s", "--format=%B", sha)
    return sha, tree, parent_trees, message if rc == 0 else ""


def evidence_verdict(root, commit):
    """What pr-light's evidence step posts for `commit`: None (no evidence marker: post nothing),
    or the status payload, `success` or `error` with the reason. Success only for one parent, the
    same tree as that parent (an empty commit) and the tree its message names."""
    facts = commit_facts(root, commit)
    if facts is None:
        return None
    _sha, tree, parent_trees, message = facts
    fields = parse_evidence(message)
    if fields is None:
        return None

    def error(why):
        return {"state": "error", "context": CHECK_STATUS_CONTEXT,
                "description": ("evidence commit refused: " + why)[:CHECK_STATUS_MAX]}
    if fields.get("nexotec-check-evidence") != EVIDENCE_VERSION:
        return error("unknown evidence version")
    if len(parent_trees) != 1:
        return error("it has {} parents, not one".format(len(parent_trees)))
    if parent_trees[0] != tree:
        return error("it changes files (not empty against its parent)")
    if fields.get("tree") != tree:
        return error("its tree is not the tree its message names")
    lanes, not_run = fields.get("lanes") or "none", fields.get("not-run")
    if lanes == "none":
        scope = "no lane covers this change"
    elif not_run == "unknown":
        scope = lanes
    elif not_run and not_run != "none":
        scope = lanes + " only"
    else:
        scope = "all lanes"
    # The provenance and the selection's tag come first: a long count line is what the 140-character cut takes.
    tag = selection_tag(fields.get("selection"))  # KAN-1075
    description = "evidence commit (status write refused) · {}{} · tree {} · {}".format(
        scope, " · " + tag if tag else "", tree[:12], fields.get("counts") or "no test counts recorded")
    if len(description) > CHECK_STATUS_MAX:
        description = description[:CHECK_STATUS_MAX - 1] + "…"
    return {"state": "success", "context": CHECK_STATUS_CONTEXT, "description": description}


def status_write_refused(state):
    """True where the status write is refused: a cloud session (every one today, ADR-129), or a
    checkout whose last status write GitHub refused with HTTP 403."""
    if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        return True
    # an evidence commit posts nothing (KAN-696): the last write that was tried says whether writes pass
    last = latest([e for e in events(state, "check-status") if e.get("result") != "skipped-evidence-commit"])
    return bool(last and last.get("result") == "refused" and "(HTTP 403" in (last.get("detail") or ""))


def add_evidence_commit(root):
    """Before a push from a checkout that cannot write the status: one empty commit on HEAD's tree
    carrying the recorded evidence, on the current branch. Returns its sha, or None when none is
    needed (the status can be written, no pass for HEAD's tree, or HEAD already is the evidence
    commit for that tree) or it could not be made. The tree does not change, so the push gate,
    the review and the screenshot, all bound to the tree, still hold."""
    state = load_state(root)
    branch = current_branch(root)
    if not branch or not status_write_refused(state):
        return None
    facts = commit_facts(root, "HEAD")
    if facts is None:
        return None
    head, tree, parent_trees, message = facts
    message_out = evidence_message(state.get("checks"), tree)
    if message_out is None:
        return None
    fields = parse_evidence(message)
    if fields is not None and fields.get("tree") == tree and parent_trees == [tree]:
        return None  # HEAD already carries it
    new = empty_commit(root, message_out, "nexotec: check evidence (KAN-647)")
    if not new:
        return None
    append_event(root, "evidence-commit", commit=new, parent=head, tree=tree, branch=branch)
    return new


def _option_value(args, i, short, long):
    """The value of `args[i]` when it is `short`/`long` (value in the next word, attached, or after
    `=`), else None."""
    a = args[i]
    if a in (short, long) and i + 1 < len(args):
        return args[i + 1]
    if a.startswith(long + "="):
        return a[len(long) + 1:]
    if a.startswith(short) and len(a) > len(short) and not a.startswith("--"):
        return a[len(short):]
    return None


def types_evidence_commit(words, where, redirects=()):
    """True for a typed command that would make a commit carrying a gate's trailer (`HOOK_MADE`): `git commit`
    or `git commit-tree` with the message inline, in a file (`-F`, a template, a `<` redirect) or
    reused from a commit that carries it (`--amend`, `-C`/`-c`), or an interpreter one-liner naming
    the marker. Only the push hook makes evidence commits (KAN-647), only `gate seal` seals (KAN-1306). A
    rail, not a boundary."""
    if not words:
        return False
    if os.path.basename(words[0]).startswith(INTERPRETERS):
        return any(m in w for w in words[1:] for m in HOOK_MADE)
    verb, args = git_verb(words)
    if verb not in ("commit", "commit-tree"):
        return False
    if any(m in a for a in args for m in HOOK_MADE):
        return True
    root = toplevel(where) or where
    files = [t for op, t in redirects if op == "<"]
    reused = ["HEAD"] if verb == "commit" and "--amend" in args else []
    for i in range(len(args)):
        for short, long in (("-F", "--file"), ("-t", "--template")):
            value = _option_value(args, i, short, long)
            if value and value != "-":
                files.append(value)
        if verb == "commit":
            for short, long in (("-C", "--reuse-message"), ("-c", "--reedit-message")):
                value = _option_value(args, i, short, long)
                if value:
                    reused.append(value)
    for path in files:
        try:
            with open(os.path.join(where, os.path.expanduser(path)), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
                if any(m in text for m in HOOK_MADE):
                    return True
        except OSError:
            pass
    for commit in reused:
        rc, message = git(root, "show", "-s", "--format=%B", commit)
        if rc == 0 and any(m in message for m in HOOK_MADE):
            return True
    return False


def drop_unpushed_evidence_commit(root):
    """After a push that did not land: when HEAD is still the evidence commit the hook made and no
    remote branch holds it, move the branch back to its parent (same tree, nothing lost), so no
    stray empty commit stays behind. Returns True when it did."""
    made = latest(events(load_state(root), "evidence-commit"))
    head, branch = head_commit(root), current_branch(root)
    if not made or not head or made.get("commit") != head or made.get("branch") != branch:
        return False
    rc, holders = git(root, "branch", "-r", "--contains", head)
    if rc != 0 or holders.strip():
        return False
    if git(root, "update-ref", "-m", "nexotec: push did not land, evidence commit dropped (KAN-647)",
           "refs/heads/" + branch, made["parent"], head)[0] != 0:
        return False
    append_event(root, "evidence-dropped", commit=head, parent=made["parent"], branch=branch)
    return True


# --------------------------------------------------------------------------
# Re-review after fixes (KAN-620)
# --------------------------------------------------------------------------


def rereview_full_reason(numstat):
    """Why a range must have a full review, from `git diff --numstat --no-renames` lines, or None
    when the narrow re-review is allowed: it touches no preserved file, no migration and no
    `public.py`, and changes at most REREVIEW_MAX_LINES lines (added plus deleted)."""
    changed = 0
    for line in numstat:
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        if path in PRESERVED_FILES or PRESERVED_PATTERN.match(path):
            return "it touches the preserved file {}".format(path)
        if path.startswith(MIGRATIONS_DIR):
            return "it touches the migration {}".format(path)
        if path.startswith("app/") and os.path.basename(path) == "public.py":
            return "it touches a context's public door, {}".format(path)
        if not (added.isdigit() and deleted.isdigit()):
            return "it changes the binary file {}".format(path)
        changed += int(added) + int(deleted)
    if changed > REREVIEW_MAX_LINES:
        return "it changes {} lines (more than {})".format(changed, REREVIEW_MAX_LINES)
    return None


def rereview_refusal(root, state, previous, commit, ticket=None):
    """Why a re-review of `previous`..`commit` cannot stand, or None. The previous commit must be
    an ancestor of the reviewed one and carry a recorded review of its own (so a chain of
    re-reviews always starts at a full review), and the range must be one the narrow review may
    cover (`rereview_full_reason`). It stands on a review of the same `ticket` (KAN-1306): another ticket's
    review never read this one's code, and none of a ticket's own saw the run together (`ticket` RUN)."""
    rc, prev = git(root, "rev-parse", "--verify", "--quiet", previous + "^{commit}")
    if rc != 0:
        return "the previous commit `{}` is not a commit in this checkout".format(previous)
    if git(root, "merge-base", "--is-ancestor", prev, commit)[0] != 0:
        return "the previous commit {} is not an ancestor of the reviewed commit {}".format(prev, commit)
    found = [r for r in events(state, "review") if r.get("commit") == prev and r.get("verdict") in ("PASS", "FINDINGS")]
    if not found:
        return "no review of the previous commit {} is on record in this checkout".format(prev)
    if ticket == RUN_SCOPE and not any(r.get("ticket") == RUN_SCOPE for r in found):
        return "the review of {} was a ticket's own, not the confirming review of the run".format(prev)
    if ticket and not any(r.get("ticket", ticket) == ticket for r in found):  # recorded before KAN-1306: no ticket noted
        return "the review of {} was not one of {}".format(prev, ticket)
    base, _merge = rereview_base(root, prev, commit)
    rc, out = git(root, "diff", "--numstat", "--no-renames", base, commit)
    if rc != 0:
        return "the range {}..{} cannot be read".format(prev, commit)
    reason = rereview_full_reason(out.splitlines())
    what = "the range {}..{}".format(prev, commit) if base == prev else \
        "the resolution of the merge {}".format(commit[:10])
    return "{} needs a full review: {}".format(what, reason) if reason else None


def review_scope(root, state, previous, commit, ticket=None):
    """`gate review-scope` (KAN-620): (exit code, message). The message names the previous commit by
    the full sha it resolves to, never the argument as typed: `<sha>^` is its parent, and a re-review
    briefed with the argument's own sha would be refused (KAN-973)."""
    refusal = rereview_refusal(root, state, previous, commit, ticket)
    if refusal:
        return 1, "FULL REVIEW: {}.".format(refusal)
    prev = git(root, "rev-parse", "--verify", "--quiet", previous + "^{commit}")[1]
    base, merge = rereview_base(root, prev, commit)
    if merge:
        # KAN-683: a merge of main - the re-review covers its resolution only
        return 0, ("RE-REVIEW allowed for the resolution of the merge {} of main: the previous commit {} is its "
                   "first parent and the resolution is small and touches no preserved file, migration or public.py. "
                   "Brief the range as the resolution - `git diff {} {}` (git's own merge result, conflict markers "
                   "included, against the merge) - not {}..HEAD, which holds every line main gained. Brief "
                   "`RE-REVIEW OF: {}`.".format(merge["merge"][:10], prev, base, merge["merge"], prev, prev))
    return 0, ("RE-REVIEW allowed for {}..HEAD: the previous commit is a reviewed ancestor and the range is small "
               "and touches no preserved file, migration or public.py. Brief `RE-REVIEW OF: {}`.".format(prev, prev))


def rereview_base(root, prev, commit):
    """What a re-review of `prev`..`commit` covers (KAN-683): (base, merge facts or None). For a merge of
    main whose first parent is the reviewed commit (or carries its tree), the base is git's own merge
    result - conflict markers included - so the review covers the resolution, not every line main
    gained; otherwise the base is `prev` itself."""
    facts = merge_facts(root, commit)
    rc, prev_tree = git(root, "rev-parse", prev + "^{tree}")
    if not (facts and rc == 0 and facts["result_tree"] and facts["first_tree"] == prev_tree):
        return prev, None
    # Only a merge OF MAIN: what the second parent brings was reviewed and checked where it landed. Any
    # other branch's lines are unreviewed, so they stay in the range (the resolution of a side merge is empty).
    if git(root, "merge-base", "--is-ancestor", facts["second"], "refs/remotes/origin/main")[0] != 0:
        return prev, None
    return facts["result_tree"], facts


# --------------------------------------------------------------------------
# Evidence across a merge of main (KAN-683)
# --------------------------------------------------------------------------


def merge_facts(root, commit="HEAD"):
    """The two-parent merge at `commit` - or, under the gates' own empty commits, below them - as a dict:
    `merge`, `first`, `second` (shas), `first_tree`, `to_tree`, `result_tree` (git's own merge result,
    conflict markers included; None when git cannot reproduce it) and `conflicted`. None for no merge."""
    rc, line = git(root, "rev-list", "--parents", "-n", "1", commit)
    shas = line.split() if rc == 0 else []
    while len(shas) == 2:
        facts = commit_facts(root, shas[0])
        if not (facts and any(m in facts[3] for m in HOOK_MADE) and facts[2] == [facts[1]]):
            break
        rc, line = git(root, "rev-list", "--parents", "-n", "1", shas[1])
        shas = line.split() if rc == 0 else []
    if len(shas) != 3:
        return None
    merge, first, second = shas
    rc_t, to_tree = git(root, "rev-parse", merge + "^{tree}")
    rc_f, first_tree = git(root, "rev-parse", first + "^{tree}")
    if rc_t != 0 or rc_f != 0:
        return None
    rc, out = git(root, "merge-tree", "--write-tree", first, second, timeout=60)
    result = out.splitlines()[0].strip() if rc in (0, 1) and out else None
    return {"merge": merge, "first": first, "second": second, "first_tree": first_tree, "to_tree": to_tree,
            "result_tree": result if result and re.match(r"^[0-9a-f]{40,64}$", result) else None,
            "conflicted": rc == 1}


def diff_patch_ids(root, diff):
    """{file header line: patch id} for the output of `git diff` (KAN-704), or None when it cannot be read.

    Each file's part is hashed by `git patch-id --verbatim`: hunk line numbers and the `index` line (blob
    ids) are ignored, every changed and context line is compared as it is, whitespace included - an
    indentation change is meaning in Python and YAML, so `--stable`'s whitespace folding is not used
    (ADR-154). A binary part, or one git gives no patch id (a mode change, a pure rename), is compared by
    its bytes without the `index` line."""
    ids = {}
    for part in re.split(r"(?m)^(?=diff --git )", diff):
        if not part.startswith("diff --git "):
            if part.strip():
                return None
            continue
        header = part.split("\n", 1)[0]
        if header in ids:
            return None
        if not re.search(r"(?m)^(GIT binary patch|Binary files )", part):
            rc, out = run(["git", "patch-id", "--verbatim"], cwd=root, stdin=part + "\n", timeout=60)
            if rc != 0:
                return None
            if out:
                ids[header] = "patch " + out.split()[0]
                continue
        kept = "\n".join(line for line in part.split("\n") if not line.startswith("index "))
        ids[header] = "bytes " + hashlib.sha256(kept.encode("utf-8", "surrogateescape")).hexdigest()
    return ids


def merge_carry_verdict(root, commit="HEAD"):
    """Whether the review and the screenshot of a merge commit's first parent carry over to it (KAN-683).
    Returns None when `commit` (or, under a hook-made evidence commit, its parent) is no two-parent merge,
    else a dict: `from`/`to` shas and trees, `carry` True/False, `same` ('bytes' or 'patch') when True and
    the `reason` when False.

    The ticket's own change must be unchanged: git reproduces the merge without conflict
    (`git merge-tree --write-tree`) and its tree is the merge commit's tree (nothing edited in the merge),
    and `git diff origin/main...<commit>` is the same patch as `git diff origin/main...<first parent>`:
    byte-identical, or (KAN-704) file by file the same `git patch-id --verbatim` - main's edit elsewhere in
    a file the ticket changes moves the blob ids and hunk offsets, not the change itself.
    The check is never carried: the tree is new, so it always runs again."""
    facts = merge_facts(root, commit)
    if facts is None:
        return None
    merge, first, second, to_tree = facts["merge"], facts["first"], facts["second"], facts["to_tree"]
    verdict = {"from": first, "to": merge, "from_tree": facts["first_tree"], "to_tree": to_tree, "carry": False}
    if facts["conflicted"]:
        return dict(verdict, reason="the merge had conflicts")
    if facts["result_tree"] is None:
        return dict(verdict, reason="git could not reproduce the merge (`git merge-tree --write-tree` needs git 2.38)")
    if facts["result_tree"] != to_tree:
        return dict(verdict, reason="the merge commit's tree is not git's own merge result (it was edited)")
    rc_m, _ = git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}")
    base = "refs/remotes/origin/main" if rc_m == 0 else second
    rc1, before = git(root, "diff", "--binary", "--no-ext-diff", "{}...{}".format(base, first), timeout=60)
    rc2, after = git(root, "diff", "--binary", "--no-ext-diff", "{}...{}".format(base, merge), timeout=60)
    if rc1 != 0 or rc2 != 0:
        return dict(verdict, reason="the three-dot diffs could not be read")
    if before == after:
        return dict(verdict, carry=True, same="bytes")
    ids_before, ids_after = diff_patch_ids(root, before), diff_patch_ids(root, after)
    if ids_before is None or ids_after is None:
        return dict(verdict, reason="`git diff origin/main...HEAD` is not the same as before the merge, and "
                                    "`git patch-id --verbatim` could not compare it")
    if ids_before != ids_after:
        changed = sorted(h.split(" b/", 1)[-1] for h in set(ids_before) ^ set(ids_after)
                         | {h for h in ids_before if ids_after.get(h, ids_before[h]) != ids_before[h]})
        return dict(verdict, reason="`git diff origin/main...HEAD` is not the same patch as before the merge "
                                    "(git patch-id): {}".format(", ".join(changed[:5])))
    return dict(verdict, carry=True, same="patch")


def carry_merge_evidence(root):
    """Record the carry-over for HEAD's merge once (KAN-683): on a clean merge with the change unchanged,
    the first parent's reviewer PASS and screenshot (or no-visual note) are recorded again for the merge
    commit's tree, and an `evidence-carried` event names both shas. Otherwise an `evidence-not-carried`
    event says why: the resolution needs a review under KAN-620's `review-scope` rules. Returns that event,
    or None (no merge at HEAD, or already recorded)."""
    verdict = merge_carry_verdict(root)
    if verdict is None or not verdict.get("to_tree"):
        return None
    state = load_state(root)
    if any(e.get("to") == verdict["to"] for e in state.get("events", [])
           if e.get("kind") in ("evidence-carried", "evidence-not-carried")):
        return None
    if not verdict["carry"]:
        event = {"kind": "evidence-not-carried", "at": now(), "from": verdict["from"], "to": verdict["to"],
                 "reason": verdict["reason"]}
        update_state(root, lambda st: st.setdefault("events", []).append(event))
        return event
    from_tree, to_tree = verdict["from_tree"], verdict["to_tree"]
    review = final_review(state, run_record(root, state), from_tree)
    shot = latest([e for e in events(state, "screenshot") + events(state, "novisual") if e.get("tree") == from_tree])
    event = {"kind": "evidence-carried", "at": now(), "from": verdict["from"], "to": verdict["to"],
             "from_tree": from_tree, "to_tree": to_tree, "same": verdict.get("same"),
             "review": bool(review and review.get("verdict") == "PASS"), "screenshot": bool(shot)}

    def record(st):
        new = st.setdefault("events", [])
        if event["review"]:
            new.append(dict({"kind": "review", "at": now(), "verdict": "PASS", "tree": to_tree, "commit": verdict["to"],
                             "mode": "carried", "carried_from": verdict["from"], "agent": review.get("agent"),
                             "session": review.get("session")}, **{k: review[k] for k in ("ticket",) if k in review}))
        if event["screenshot"]:
            new.append(dict(shot, at=now(), tree=to_tree, carried_from=verdict["from"]))
        new.append(event)
    update_state(root, record)
    return event


def carry_note(event):
    """What the session is told about a carry-over (KAN-683), or ''."""
    if not event:
        return ""
    if event["kind"] == "evidence-carried":
        carried = [name for name, ok in (("the reviewer's PASS", event["review"]),
                                         ("the screenshot", event["screenshot"])) if ok]
        return ("Merge {} of main: the ticket's change is unchanged{}, so {} for {} carried over (KAN-683). "
                "Run `scripts/dev/check` - the tree is new.".format(
                    event["to"][:10], " (the same patch, git patch-id)" if event.get("same") == "patch" else "",
                    " and ".join(carried) or "nothing (none was recorded)", event["from"][:10]))
    return ("Merge {} of main: {}, so no evidence carried over (KAN-683). The resolution needs a review: "
            "`scripts/dev/gate review-scope {}` says whether a re-review may cover it; run "
            "`scripts/dev/check` too.".format(event["to"][:10], event["reason"], event["from"][:10]))


def handback_report(path):
    """The report a subagent handed back through a tool call, read from its own transcript.
    Some harnesses (cloud sessions) deliver the report as the input of a `SubagentHandback`
    tool call and end the subagent with a short "Done", so `last_assistant_message` alone
    never shows the reviewer's `VERDICT:` line (KAN-134)."""
    report = ""
    try:
        with open(os.path.expanduser(path), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "tool_use" not in line:
                    continue
                try:
                    content = (json.loads(line).get("message") or {}).get("content")
                except (ValueError, AttributeError):
                    continue
                for block in content if isinstance(content, list) else []:
                    if not (isinstance(block, dict) and block.get("type") == "tool_use"
                            and "handback" in str(block.get("name", "")).lower()):
                        continue
                    given = block.get("input") or {}
                    text = given.get("message") if isinstance(given.get("message"), str) else \
                        "\n".join(v for v in given.values() if isinstance(v, str))
                    if text:
                        report = text
    except (OSError, TypeError):
        return ""
    return report


def subagent_report(data):
    """A subagent's final report: its last message, or - when that carries no verdict - the
    report it handed back through a tool call (handback_report)."""
    message = data.get("last_assistant_message") or ""
    if REVIEW_VERDICT.search(message):
        return message
    path = data.get("agent_transcript_path")
    if not path and data.get("transcript_path") and data.get("agent_id"):
        path = os.path.join(os.path.splitext(data["transcript_path"])[0], "subagents",
                            "agent-{}.jsonl".format(data["agent_id"]))
    report = handback_report(path) if path else ""
    return report if REVIEW_VERDICT.search(report) else message


def cmd_subagent_stop(data):
    root = root_from(data)
    if not root:
        return
    message = subagent_report(data)
    found = REVIEW_VERDICT.findall(message)
    verdict = found[-1].upper() if found else "NONE"
    commit = tree = None
    named = REVIEWED_COMMIT.findall(message)
    if named:
        rc, commit = git(root, "rev-parse", "--verify", "--quiet", named[-1] + "^{commit}")
        if rc == 0:
            rc, tree = git(root, "rev-parse", commit + "^{tree}")
        if rc != 0:
            commit = tree = None
    if not tree:
        head, fp = head_tree(root), fingerprint(root)
        if head and fp == head:
            tree, commit = head, head_commit(root)
        else:
            tree = fp
            if verdict == "PASS":
                verdict = "UNCOMMITTED"  # it may not have seen the uncommitted part
    # KAN-620: a re-review covers only the fix and the criteria left open, so its verdict stands
    # only on a reviewed ancestor and a range the narrow review may cover. A refused one is
    # recorded as such - never as a PASS, and never as a base for the next re-review.
    extra = {"mode": "full"}
    # KAN-1306: what it read - a ticket, a slice of it, or the run. Unsaid on a branch with one ticket: that one.
    state = load_state(root)
    live, scope, part = live_tickets(run_record(root, state)), REVIEW_TICKET.findall(message), REVIEW_SLICE.findall(message)
    ticket = scope[-1] if scope else live[0] if len(live) == 1 else None
    if part:
        rc, since = git(root, "rev-parse", "--verify", "--quiet", part[-1] + "^{commit}")
        extra["from"] = since if rc == 0 else part[-1]
    previous = REREVIEW_OF.findall(message)
    if previous and verdict in ("PASS", "FINDINGS"):
        rc, before = git(root, "rev-parse", "--verify", "--quiet", previous[-1] + "^{commit}")
        extra = {"mode": "re-review", "previous": before if rc == 0 else previous[-1]}
        refusal = rereview_refusal(root, state, previous[-1], commit, ticket) if commit else \
            "the reviewed commit is not named"
        if refusal:
            extra.update(reason=refusal, stated=verdict)
            verdict = "REREVIEW-REFUSED"
    append_event(root, "review", verdict=verdict, tree=tree, commit=commit,
                 agent=data.get("agent_type"), session=data.get("session_id"), ticket=ticket, **extra)


# --------------------------------------------------------------------------
# A run: several tickets on one branch, one PR (KAN-1306, ADR-403)
# --------------------------------------------------------------------------
#
# The record of a run is read from the branch, never from the state file alone, so a session that is cut
# off costs the ticket it was on and not the run. A commit belongs to the ticket whose number its subject
# starts with. When a ticket is built, reviewed and shown, `scripts/dev/gate seal KAN-n` proves both and
# makes one empty commit that says so: the ticket's seal. The hand-over of a run asks for a seal and a
# Notion update for every ticket and for one confirming review of the whole. A branch with one ticket is
# judged as it always was.

# `git revert` and its undo quote the subject they undo, so the ticket's number stays readable.
SUBJECT_TICKET = re.compile(r"^(?:(?:Revert|Reapply) \")*\W{0,2}(KAN-\d+)(?![0-9])")
REVERTED_COMMIT = re.compile(r"This reverts commit ([0-9a-f]{40})")
SEAL_MARKER = HOOK_MADE[1]
SEAL_VERSION = "1"
SEAL_FIELD = re.compile(r"^(Nexotec-Ticket-Seal|Ticket|Page|Tree|Commits|Review|Shown): ?(.*)$", re.MULTILINE)
# What a review read, on lines of its own as reviewer.md writes them: one ticket's commits, a slice of them,
# or the run as a whole (the confirming review).
RUN_SCOPE = "RUN"
REVIEW_TICKET = re.compile(r"^\W{0,4}TICKET:\W{0,4}(KAN-\d+|RUN)\b", re.MULTILINE)
REVIEW_SLICE = re.compile(r"^\W{0,4}SLICE FROM:\W{0,4}([0-9a-fA-F]{7,40})\b", re.MULTILINE)
# A session that stops with tickets of its run left says so with this marker.
RUN_GOES_ON = re.compile(r"^\W{0,6}run goes on\W{0,3}:", re.IGNORECASE | re.MULTILINE)
RUN_TICKETS_MAX = 60  # tickets registered per checkout, newest last
SEALS_MAX = 600  # seals known per checkout: a ticket that is opened again gets another one
ARRIVED = ("clone", "checkout", "pull", "initial pull", "merge", "reset", "fetch", "branch", "rebase")  # how a commit made elsewhere gets here
HANDED_OVER = ("In Review", "Done")
STRANGE_SEAL = ("Its seal was not made in this checkout: when another session built it, `scripts/dev/gate rebuild` "
                "takes the run over.")


def branch_chain(root, main=None, head="HEAD"):
    """The branch's own line of commits, oldest first: `head`'s first parents down to `main` (origin/main).
    Each is a dict with `sha`, `tree`, `parents`, `at`, `message`, `kind` (work, merge, seal or check) and,
    for work and seals, `ticket`. Work that names no ticket belongs to the ticket before it. Empty without
    an origin/main, and once the branch is merged into it."""
    rc, out = git(root, "log", "--first-parent", "--reverse", "--format=%H%x01%T%x01%P%x01%ct%x01%B%x02",
                  head, "^" + (main or "refs/remotes/origin/main"))
    chain = []
    for entry in out.split("\x02") if rc == 0 else []:
        parts = entry.lstrip("\n").split("\x01", 4)
        if len(parts) != 5:
            continue
        sha, tree, parents, stamp, message = parts
        at = datetime.datetime.fromtimestamp(int(stamp), datetime.timezone.utc).isoformat(timespec="seconds")
        commit = {"sha": sha, "tree": tree, "parents": parents.split(), "at": at, "message": message, "kind": "work"}
        before = chain[-1]["tree"] if chain else None
        if len(commit["parents"]) > 1:
            commit["kind"] = "merge"
        elif SEAL_MARKER in message:
            fields = {k.lower(): v.strip() for k, v in SEAL_FIELD.findall(message)}
            # only an empty commit that names its own tree is a seal; anything else is work to be reviewed
            if tree == before == fields.get("tree") and fields.get("nexotec-ticket-seal") == SEAL_VERSION:
                commit.update(kind="seal", ticket=fields.get("ticket"), fields=fields)
        elif EVIDENCE_MARKER in message and tree == before:
            commit["kind"] = "check"
        if commit["kind"] == "work":
            named = SUBJECT_TICKET.match(message)
            # taking back something main carries is this ticket's work, whatever number the undone subject has
            if named and message.startswith(("Revert", "Reapply")) and \
                    not any(c.get("ticket") == named.group(1) for c in chain):
                named = None
            commit["ticket"] = named.group(1) if named else next(
                (c["ticket"] for c in reversed(chain) if c["kind"] == "work"), None)
        chain.append(commit)
    first = next((c["ticket"] for c in chain if c["kind"] == "work" and c["ticket"]), None)
    for c in chain:
        if c["kind"] == "work" and not c["ticket"]:
            c["ticket"] = first
    return chain


def undoes(root, commit, undone):
    """True when `commit` is exactly the reverse of `undone`: the same patch, file by file."""
    diff = ("diff", "--binary", "--no-ext-diff", "--no-renames")
    rc1, back = git(root, *(diff + (commit + "^", commit)), timeout=60)
    rc2, there = git(root, *(diff + (undone, undone + "^")), timeout=60)
    ids = diff_patch_ids(root, back) if rc1 == 0 and rc2 == 0 else None
    return ids is not None and ids == diff_patch_ids(root, there)


def exact_reverts(root, chain):
    """{position in `chain`: position of the commit it takes back} for every exact revert."""
    place = {c["sha"]: i for i, c in enumerate(chain)}
    named = {i: REVERTED_COMMIT.search(c["message"]) for i, c in enumerate(chain) if c["kind"] == "work"}
    pairs = {i: place.get(found.group(1)) for i, found in named.items() if found}
    return {i: j for i, j in pairs.items() if j is not None and j < i and undoes(root, chain[i]["sha"], chain[j]["sha"])}


def standing_commits(chain, reverts, end):
    """The positions in `chain`, up to `end`, of the work that stands there: a commit and its exact revert cancel
    out, and taking back a revert brings its commit back."""
    on = set()

    def turn(i, up):
        if (i in on) != up:
            (on.add if up else on.discard)(i)
            if i in reverts:
                turn(reverts[i], not up)
    for i, c in enumerate(chain[:end]):
        if c["kind"] == "work":
            turn(i, True)
    return {i for i in on if i not in reverts}


def run_record(root, state, main=None, head="HEAD"):
    """The tickets the branch carries, in the order they began: {id: dict} with `chain`, `commits` (their
    positions in it), `off` (when its last commit was taken back: it left nothing on the branch; else None),
    `seal` (the seal that covers its last commit, or None) and `strange` (a seal that this checkout neither
    made nor took over with `gate rebuild`: it proves nothing here)."""
    chain = branch_chain(root, main, head)
    reverts = exact_reverts(root, chain)
    standing = standing_commits(chain, reverts, len(chain))

    def origin(i):
        while i in reverts:
            i = reverts[i]
        return i
    record = {}
    for i, c in enumerate(chain):
        if c["kind"] == "work" and c["ticket"]:
            record.setdefault(c["ticket"], {"id": c["ticket"], "chain": chain, "commits": [], "seal": None})[
                "commits"].append(i)
    for ticket, rec in record.items():
        rec["off"] = None if standing.intersection(rec["commits"]) else max(
            chain[i]["at"] for i in rec["commits"] + [i for i in reverts if origin(i) in rec["commits"]])
        # what came and went after the seal leaves the sealed code as it was
        sealed = max([i for i, c in enumerate(chain) if c["kind"] == "seal" and c["ticket"] == ticket and
                      c["sha"] in (state.get("seals") or {})] or [len(chain)])
        then = standing_commits(chain, reverts, sealed)
        rec["commits"] = [i for i in rec["commits"] if i < sealed or (origin(i) in standing) != (origin(i) in then)]
        seals = [c for c in chain[rec["commits"][-1]:] if c["kind"] == "seal" and c["ticket"] == ticket]
        known = [c for c in seals if c["sha"] in (state.get("seals") or {})]
        rec["seal"] = known[-1] if known and not unread_commits(root, state, rec) else None
        rec["strange"] = seals[-1] if seals and not known else None
    return record


def live_tickets(record):
    return [ticket for ticket, rec in record.items() if not rec["off"]]


def record_chain(record):
    return next(iter(record.values()))["chain"] if record else []


def pushed_record(root, state, push):
    """`run_record` for the hand-over: against origin/main, or - once the PR is merged and the branch lies in
    it - against the main the push was judged by."""
    return run_record(root, state) or (run_record(root, state, push["main"]) if push.get("main") else {})


def merge_base_main(root):
    rc, base = git(root, "merge-base", "HEAD", "refs/remotes/origin/main")
    return base if rc == 0 and base else None


def active_ticket(state):
    return (state.get("ticket") or {}).get("id")


def registered(state, ticket):
    """What `gate start` noted for `ticket` (id, page_id, url, started, head), or {}."""
    noted = [t for t in list(state.get("tickets") or []) + [state.get("ticket")] if isinstance(t, dict)]
    return latest(noted, id=ticket) or {}


def register_ticket(state, entry):
    kept = [t for t in state.get("tickets") or [] if isinstance(t, dict) and t.get("id") != entry["id"]]
    state["tickets"] = (kept + [entry])[-RUN_TICKETS_MAX:]


def know_seals(state, how, shas):
    """Note the seals this checkout may count: the ones it `made`, and the ones `gate rebuild` `took over`."""
    known = dict(state.get("seals") or {}, **{sha: how for sha in shas})
    state["seals"] = dict(list(known.items())[-SEALS_MAX:])


def known_pages(root, state):
    """{Notion page id: ticket} for every ticket sealed on this branch or started in this checkout: a write to
    any of them is that ticket's hand-over evidence."""
    pages = {notion_id(c["fields"].get("page")): c["ticket"] for c in branch_chain(root) if c["kind"] == "seal"}
    for t in list(state.get("tickets") or []) + [state.get("ticket")]:
        if isinstance(t, dict):
            pages[t.get("page_id")] = t.get("id")
    pages.pop(None, None)
    return pages


def page_read_facts(response):
    """What a ticket page read back says about its hand-over: its Status, when it was last edited, whether it
    has a callout, and the PRs its In Review (or Done) callout names. The hook cannot read Notion itself; a
    session that takes a run over reads each page, and this is what the gate keeps of the answer."""
    text = "\n".join(all_strings(response)).replace('\\"', '"')
    status = re.search(r'"Status":\s*"([^"]+)"', text)
    edited = re.search(r'"page_last_edited_at":\s*"([^"]+)"', text)
    callouts = re.findall(r"<callout.*?</callout>", text, re.DOTALL)
    named = [n for c in callouts if any(word in c for word in HANDED_OVER)
             for pair in re.findall(r"\bPR\W{1,4}(\d+)|/pull/(\d+)", c) for n in pair if n]
    number = re.search(r'"userDefined:ID":\s*"(KAN-\d+)"', text)
    return {"status": status.group(1) if status else None, "edited": edited.group(1) if edited else "",
            "callout": bool(callouts), "pr": sorted({int(n) for n in named}), "names": number.group(1) if number else None}


def review_reads(root, state, chain):
    """[(review event, positions in `chain` whose code it read)], oldest first. A ticket's review reads that
    ticket's commits up to the one it names, from `SLICE FROM` on when it read a slice. A re-review reads what
    the review before it read, plus the ticket's commits since; the run's own re-review reads every commit
    since that belongs to a ticket the run already had. The confirming review reads no ticket's code again."""
    place = {c["sha"]: i for i, c in enumerate(chain)}
    trees = {c["tree"]: i for i, c in enumerate(chain)}  # a reworded commit keeps its tree
    reads = []
    for e in events(state, "review"):
        to, ticket = place.get(e.get("commit"), trees.get(e.get("tree"))), e.get("ticket")
        if to is None or not ticket or e.get("verdict") not in ("PASS", "FINDINGS") or e.get("mode") == "carried":
            continue
        work = [i for i in range(to + 1) if chain[i]["kind"] == "work"]
        seen = set()
        if e.get("mode") == "re-review":
            before = place.get(e.get("previous"))
            if before is not None:
                seen = set().union(*(s for r, s in reads if r.get("commit") == e["previous"]
                                     and r.get("ticket") == ticket))
                begun = {chain[i]["ticket"] for i in work if i <= before} if ticket == RUN_SCOPE else {ticket}
                seen |= {i for i in work if i > before and chain[i]["ticket"] in begun}
        elif ticket != RUN_SCOPE:
            since = e.get("from")
            start = place.get(since, -1)
            if since and start == -1 and git(root, "merge-base", "--is-ancestor", since, chain[0]["sha"])[0] != 0:
                start = to  # a slice from a commit this branch does not hold: it proves nothing
            seen = {i for i in work if i > start and chain[i]["ticket"] == ticket}
        reads.append((e, seen))
    return reads


def unread_commits(root, state, rec):
    """The commits of a ticket whose latest review is no PASS: [(sha, 'FINDINGS' or None)]. A seal stands for
    the PASS it was made on, until a later review finds something."""
    chain, unread = rec["chain"], []
    reads = review_reads(root, state, chain)
    for i in rec["commits"]:
        # stamps have whole seconds: of two reviews in one second the later one counts, and a finding beats a seal
        said = sorted(((e.get("at", ""), e["verdict"]) for e, seen in reads if i in seen), key=lambda s: s[0])
        at, verdict = said[-1] if said else ("", None)
        if any(c["at"] > at for c in chain[i + 1:] if c["kind"] == "seal" and c["ticket"] == rec["id"]
               and c["sha"] in (state.get("seals") or {})):
            verdict = "PASS"
        if verdict != "PASS":
            unread.append((chain[i]["sha"], verdict))
    return unread


def confirming_needed(state, record):
    """True when the final PASS must be the confirming review of the whole (`TICKET: RUN`): the branch carries
    several tickets, or its one ticket was reviewed in slices."""
    shas = {c["sha"] for c in record_chain(record)}
    return len(live_tickets(record)) > 1 or any(
        e.get("from") and e.get("commit") in shas for e in events(state, "review"))


def final_review(state, record, tree):
    """The latest review that may stand for the final code `tree`: that of the one ticket on the branch or of the
    whole, the confirming review alone where one is needed. One recorded before KAN-1306 names no ticket."""
    found, live = [r for r in events(state, "review") if r.get("tree") == tree], live_tickets(record)
    if confirming_needed(state, record):
        found = [r for r in found if r.get("ticket") == RUN_SCOPE]
    elif live:
        found = [r for r in found if r.get("ticket", live[0]) in (live[0], RUN_SCOPE)]
    return latest(found)


def of_ticket(state, rec, kind, gate=None):
    """The latest event of `kind` recorded for this ticket on code that holds all of its commits, or None."""
    trees = {c["tree"] for c in rec["chain"][rec["commits"][-1]:]}
    return latest([e for e in events(state, kind) if e.get("ticket") == rec["id"] and e.get("tree") in trees
                   and (gate is None or e.get("gate") in (gate, "all"))])


def unread_problems(root, state, rec):
    unread = [] if of_ticket(state, rec, "waiver", "review") else unread_commits(root, state, rec)
    if not unread:
        return []
    ticket, found = rec["id"], any(verdict for _sha, verdict in unread)
    return [("review", "{}: {} {}. Delegate {} to the `reviewer` agent, which ends its report with `TICKET: {}`, "
                       "`REVIEWED: <sha>` and `VERDICT: PASS`.{}".format(
                           ticket, ", ".join(sha[:10] for sha, _v in unread[:5]),
                           "has open review FINDINGS" if found else "was read by no review of this ticket",
                           "the fixes" if found else "this ticket's commits", ticket,
                           " " + STRANGE_SEAL if rec["strange"] else ""))]


def seal_problems(root, state, rec):
    """What a ticket still misses before it can be sealed: [(gate, text)]."""
    problems, ticket = unread_problems(root, state, rec), rec["id"]
    if not (of_ticket(state, rec, "screenshot") or of_ticket(state, rec, "novisual")
            or of_ticket(state, rec, "waiver", "screenshot")):
        problems.append(("screenshot", "{0}: no screenshot of its finished code. With {0} active (`scripts/dev/gate "
                                       "start`), show the changed screen or the nearest visible artefact, or "
                                       "`scripts/dev/gate no-visual \"<why>\"`.".format(ticket)))
    return problems


def empty_commit(root, message, reason):
    """One empty commit on HEAD, on the current branch: its sha, or None when git could not make it. The tree
    does not change, so everything bound to the tree (check, review, screenshot) still holds."""
    branch, head, tree = current_branch(root), head_commit(root), head_tree(root)
    if not (branch and head and tree):
        return None
    try:
        proc = subprocess.run(["git", "commit-tree", tree, "-p", head, "-F", "-"], cwd=root, input=message,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    new = proc.stdout.strip()
    if proc.returncode != 0 or not new or \
            git(root, "update-ref", "-m", reason, "refs/heads/" + branch, new, head)[0] != 0:
        return None
    return new


def seal_ticket(root, state, ticket):
    """`gate seal` (exit code, message): one empty commit on HEAD that says what was proved for `ticket`."""
    rec = run_record(root, state).get(ticket)
    if rec is None:
        return 1, "No commit of this branch starts with {} (`git log origin/main..HEAD`): nothing to seal.".format(ticket)
    if rec["off"]:
        return 1, "Every commit of {} is reverted: it left the run, so it gets no seal.".format(ticket)
    if fingerprint(root) != head_tree(root):
        return 1, "The working copy differs from HEAD. Commit first: a seal covers committed code only."
    if rec["seal"]:
        return 0, "{} is sealed already ({}).".format(ticket, rec["seal"]["sha"][:10])
    problems = seal_problems(root, state, rec)
    if problems:
        return 1, "{} cannot be sealed yet:\n- ".format(ticket) + "\n- ".join(text for _gate, text in problems)
    page = registered(state, ticket).get("page_id")
    if not page:
        return 1, "The gate does not know the page of {0}: `scripts/dev/gate start {0} <ticket url>`.".format(ticket)
    chain, own, tree = rec["chain"], rec["commits"], head_tree(root)
    reviews = ["{} {}".format(e.get("mode"), e["commit"][:10]) for e, seen in review_reads(root, state, chain)
               if e["verdict"] == "PASS" and seen.intersection(own)]
    waiver = of_ticket(state, rec, "waiver", "review")
    shown = of_ticket(state, rec, "screenshot")
    unseen = of_ticket(state, rec, "novisual") or of_ticket(state, rec, "waiver", "screenshot") or {}
    lines = [
        "{}: sealed - reviewed and shown (KAN-1306)".format(ticket), "",
        "Made by `scripts/dev/gate seal` from the recorded review and screenshot. Empty on purpose:",
        "a later session of this run reads the ticket's record from here.", "",
        "{} {}".format(SEAL_MARKER, SEAL_VERSION), "Ticket: {}".format(ticket), "Page: {}".format(page),
        "Tree: {}".format(tree),
        "Commits: {} ({}..{})".format(len(own), chain[own[0]]["sha"][:10], chain[own[-1]]["sha"][:10]),
        "Review: {}".format("waived: " + one_line(waiver.get("reason")) if waiver else "PASS " + ", ".join(reviews)),
        "Shown: {}".format(one_line(shown.get("tool")) if shown else "nothing to show: " + one_line(unseen.get("reason")))]
    made = empty_commit(root, "\n".join(lines) + "\n", "nexotec: {} sealed (KAN-1306)".format(ticket))
    if not made:
        return 1, "git could not make the seal commit (a detached HEAD?)."
    update_state(root, lambda st: know_seals(st, "made", [made]))
    return 0, "Sealed {} as {}: reviewed and shown. The next ticket of the run may begin.".format(ticket, made[:10])


def one_line(text):
    return " ".join(str(text or "").split())


def sealed_in(messages, ticket):
    """True when the last of these commit messages (oldest first) that starts with `ticket` is its seal: a PR
    that carries the ticket, whatever its title names."""
    own = [m for m in messages if (SUBJECT_TICKET.match(m or "") or [None, None])[1] == ticket]
    return bool(own) and SEAL_MARKER in own[-1]


def typed_ticket(args, command):
    """The ticket the message of a typed `git commit` starts with (`-m`, `-qm`, `--message`, or a here-document,
    whose text the parser leaves out of `args` and only `command` still holds), or None."""
    text = None
    for i, a in enumerate(args):
        attached = re.match(r"^(?:--message=|-[a-zA-Z]*?m)(.+)$", a, re.DOTALL)
        if re.match(r"^(?:-[a-zA-Z]*m|--message)$", a) and i + 1 < len(args):
            text = args[i + 1]
        elif attached:
            text = attached.group(1)
        if text is not None:
            break
    if text is None or text.startswith("$("):
        written = re.search(r"\bcommit\b[^\n]*<<-?[ ]*\S+[^\n]*\n([^\n]*)", command)
        text = written.group(1) if written else ""
    named = SUBJECT_TICKET.match(text.lstrip())
    return named.group(1) if named else None


def next_ticket_problem(root, typed=None, starting=None, amend=False):
    """Why the ticket of a commit may not begin on this branch yet, or None: every ticket before it is
    reviewed, shown and sealed first (ADR-403 (2)). The ticket is the one the message is `typed` for, else the
    one of the commit an `amend` replaces, else the one `starting` in the same command, else the active one. An
    amend is judged without the commit it replaces. A merge being concluded is no ticket's commit."""
    state = load_state(root)
    replaced = (branch_chain(root) or [{}])[-1].get("ticket") if amend and not typed else None
    active = typed or replaced or starting or active_ticket(state)
    if not active or os.path.exists(os.path.join(git_dir(root) or "", "MERGE_HEAD")):
        return None
    record = run_record(root, state, head="HEAD^" if amend else "HEAD")
    waiting = [t for t in live_tickets(record) if not record[t]["seal"]]
    if not waiting or active in record:
        return None
    return ("{0} is on this branch and not sealed, so {1} cannot begin: each ticket of a run is reviewed and shown "
            "before the next one's first commit (ADR-403). `scripts/dev/gate seal {0}` says what is missing. A commit "
            "that belongs to {0} needs it active again: `scripts/dev/gate start {0} <ticket url>`. A ticket that parks "
            "half-way is taken off the branch first (`git revert`). If only the subject is wrong and the commit is "
            "{1}'s: `git commit --amend -m \"{1}: ...\"` when it is the last one, else `git revert` it and commit it "
            "again.{2}".format(waiting[0], active,
                                                     " " + STRANGE_SEAL if record[waiting[0]]["strange"] else ""))


def commit_name_note(root):
    """After a commit on a branch that carries another ticket too: say when its subject does not start with the
    active ticket's number, because the gate counts it for the other one. Else ''."""
    active = active_ticket(load_state(root))
    chain = branch_chain(root)
    if not active or not chain or chain[-1]["kind"] != "work" or \
            all(c["ticket"] in (active, None) for c in chain if c["kind"] == "work"):
        return ""
    named = SUBJECT_TICKET.match(chain[-1]["message"])
    if named and named.group(1) == active or len(chain) - 1 in exact_reverts(root, chain):
        return ""  # a commit taken back is not to be reworded
    return ("{0} does not start with {1}, the active ticket, so the gate counts it for {2}. If that is wrong, reword it "
            "before the push: `git commit --amend -m \"{1}: ...\"` (KAN-1306).".format(chain[-1]["sha"][:10], active, chain[-1]["ticket"]))


def built_elsewhere(state, ticket):
    """True for a ticket of a run this checkout took over (`gate rebuild`) and did not start itself. Only for
    such a ticket does its page, read back, stand for the write the session before made."""
    return "took over" in (state.get("seals") or {}).values() and \
        registered(state, ticket).get("rebuilt", not registered(state, ticket))


def notion_since(state, ticket, since):
    """The Notion events of `ticket` from `since` on: writes of this checkout and, for a ticket built
    elsewhere, its page as read back when it was last edited since then."""
    elsewhere = built_elsewhere(state, ticket)
    return [e for e in events(state, "notion") if e.get("ticket") == ticket and
            (elsewhere and e.get("edited", "") >= since if e.get("read") else e.get("at", "") >= since)]


def notion_update(state, ticket, since, number=None, run=False):
    """The latest proof that `ticket`'s page was updated at or after `since`: a write, or a page read back
    (`notion_since`) that says In Review or Done with PR `number`. In a `run` the write is one that sets that
    Status, the last one set: a ticket pushed while others are still built gets notes and pictures too, and they
    hand nothing over."""
    found = notion_since(state, ticket, since)
    if run and last_status(found) not in HANDED_OVER:
        return None
    return latest([e for e in found if (e.get("status") in HANDED_OVER or not (run or e.get("read"))) and
                   (not e.get("read") or (bool(e.get("pr")) and (number is None or number in e["pr"])))])


def last_status(found):
    return next((e["status"] for e in reversed(found) if e.get("status")), None)


def says_why(state, ticket, since):
    """True when the page of a ticket that is not in the PR got a callout since then and does not (still) say
    that the ticket is handed over."""
    found = notion_since(state, ticket, since)
    return any(e.get("callout") for e in found) and last_status(notion_since(state, ticket, "")) not in HANDED_OVER


def first_push_with(root, state, sha):
    """When `sha` was first pushed from this checkout, or None."""
    return next((p.get("at", "") for p in events(state, "push") if p.get("head") and
                 git(root, "merge-base", "--is-ancestor", sha, p["head"])[0] == 0), None)


def waived_for(state, tree, ticket, gate):
    """A waiver of `gate` on this code for `ticket` (RUN: the confirming review); `all` is one for everything.
    One recorded before KAN-1306 names no ticket."""
    return any(w.get("tree") == tree and (w.get("gate") == "all" or
                                          (w.get("gate") == gate and w.get("ticket", ticket) == ticket))
               for w in events(state, "waiver"))


def on_another_branch(root, ticket, chain):
    """True for a ticket whose commits lie on another branch: this checkout is used for it too. Commits that were
    set aside from this branch (they grew on its first commit, or its log shows that it held them since it was
    created and main does not), or that lie on a `kan-<n>-parked` branch, are a parked ticket's."""
    held = git(root, "log", "--walk-reflogs", "--format=%H", current_branch(root) or "HEAD")[1].split()
    aside = git(root, "rev-list", *(held + ["--not", "refs/remotes/origin/main"] + held[-1:]))[1].split() if held else []
    found = git(root, "log", "--exclude=refs/*-parked", "--all", "--format=%H%x01%s", "-E", "--grep=^{}([^0-9]|$)".format(ticket))[1]
    return any((SUBJECT_TICKET.match(subject) or [None, None])[1] == ticket and sha not in aside and
               git(root, "merge-base", "--is-ancestor", chain[0]["sha"], sha)[0] != 0
               for sha, _sep, subject in (line.partition("\x01") for line in found.splitlines()))


def left_tickets(root, state, record):
    """[(ticket, since when)] of the tickets that left the branch, or were started on it and have no commit that
    starts with their number: each owes its page the reason. A wrong number that was taken back owes nothing (no
    session started that ticket or sealed it), nor does a ticket that was only registered (its page was never
    written to) or that is built on another branch."""
    chain = record_chain(record)
    here = {c["sha"] for c in chain} | set(chain[0]["parents"] if chain else ())
    return [(t, rec["off"]) for t, rec in record.items() if rec["off"] and (
        registered(state, t) or any(c["kind"] == "seal" and c["ticket"] == t for c in chain))] + [
        (t["id"], t.get("started", "")) for t in state.get("tickets") or [] if t.get("head") in here and
        t["id"] not in record and any(not e.get("read") for e in notion_since(state, t["id"], "")) and
        not on_another_branch(root, t["id"], chain)]


def run_problems(root, state, record, push, number=None):
    """What the tickets of a run still miss for the hand-over: [(gate, text)]. A ticket's Notion update counts
    from the push that first carried its last commit: a later push of another ticket changes nothing in it."""
    problems, tree, live = [], head_tree(root), live_tickets(record)
    if len(live) == 1 and confirming_needed(state, record):
        problems += unread_problems(root, state, record[live[0]])
    for ticket in live if len(live) > 1 else []:
        rec = record[ticket]
        if not rec["seal"]:
            problems += seal_problems(root, state, rec) or [
                ("review", "{0}: reviewed and shown, not sealed - `scripts/dev/gate seal {0}`.".format(ticket))]
        since = first_push_with(root, state, rec["chain"][rec["commits"][-1]]["sha"]) or push.get("at", "")
        if rec["seal"] and state["seals"][rec["seal"]["sha"]] == "took over":
            since = min(since, rec["seal"]["at"])  # when it was first pushed is not known here
        waits = last_status(notion_since(state, ticket, "")) in PARKED_STATUSES
        if waits and not waived_for(state, tree, ticket, "notion"):
            problems.append(("notion", "{} is parked and its code is on this branch: the PR never waits (ADR-403). Take it "
                                       "off (`git revert` each of its commits), or set it In Review when nothing is open.".format(ticket)))
        elif not (notion_update(state, ticket, since, number, run=True) or waived_for(state, tree, ticket, "notion")):
            problems.append(("notion", "{}: its Notion ticket was not set In Review after its code was pushed (a note or a picture alone hands nothing over). Set it and "
                                       "write what shipped: PR link, each exit criterion met / NOT met, verification, "
                                       "screenshot.".format(ticket)))
    for ticket, since in left_tickets(root, state, record):
        if not (says_why(state, ticket, since) or waived_for(state, tree, ticket, "notion")):
            problems.append(("notion", "{0} was started on this branch and nothing of it is in the PR. Write why in a callout "
                                       "on its ticket (parked, or what it waits for); its Status is neither In Review nor Done. If it was built after all, its commits "
                                       "do not start with {0}.{1}".format(ticket, "" if registered(state, ticket).get("url") else
                                                                    " This checkout did not know its page: read it (notion-fetch) once the callout is "
                                                                    "there. Only a wrong number: `scripts/dev/gate start {0} <ticket "
                                                                    "url>`, then `scripts/dev/gate waive notion \"<why>\"`.".format(ticket))))
    return problems


def run_goes_on(root, state, push, message):
    """True for a stop in the middle of a run: the reply says `RUN GOES ON:`, every ticket on the branch but
    the active one is sealed, and the active one was started after the last push and is not sealed."""
    active = state.get("ticket") or {}
    if not RUN_GOES_ON.search(message or "") or active.get("started", "") < push.get("at", ""):
        return False
    record = run_record(root, state)
    others = [t for t in live_tickets(record) if t != active.get("id")]
    return bool(others) and all(record[t]["seal"] for t in others) and \
        not (record.get(active.get("id")) or {}).get("seal")


def run_line(root, state, record):
    """The tickets of the branch in a few words, for `gate status` and the session start."""
    said = []
    for ticket, rec in record.items():
        if rec["off"]:
            said.append(ticket + " taken off")
        elif rec["seal"]:
            said.append("{} sealed ({})".format(ticket, rec["seal"]["sha"][:10]))
        elif rec["strange"]:
            said.append("{} has a seal this checkout did not make".format(ticket))
        else:
            missing = sorted({gate for gate, _text in seal_problems(root, state, rec)})
            said.append("{} not sealed ({})".format(ticket, "misses " + ", ".join(missing) if missing else "ready to seal"))
    return " · ".join(said)


def is_run(record):
    return len(record) > 1 or any(rec["seal"] or rec["strange"] for rec in record.values())


def made_here(root, sha):
    """True when the checkout's own log of HEAD shows that `sha` was committed in it, not that it arrived by a
    clone, a checkout or a pull. A new worktree's first entry gives no reason."""
    rc, out = git(root, "log", "--walk-reflogs", "--format=%H%x01%gs", "HEAD")
    log = [line.partition("\x01") for line in out.splitlines()] if rc == 0 else []
    return any(entry == sha and not why.startswith(ARRIVED) and (why or i < len(log) - 1)
               for i, (entry, _sep, why) in enumerate(log))


def rebuild_run(root):
    """`gate rebuild` (exit code, message): in a checkout that did not build the run, trust the seals it finds
    on the branch, register their tickets and the push that carried them, and say what is lost: the ticket
    that was not sealed. A seal that was committed here came from no other session: the gate would know it."""
    no_main = main_missing(root, timeout=60)
    if no_main:
        return 1, no_main + ", then again."
    state = load_state(root)
    record = run_record(root, state)
    strange = {t: rec["strange"] for t, rec in record.items() if rec["strange"]}
    own = [t for t, seal in strange.items() if made_here(root, seal["sha"])]
    seals = {t: seal for t, seal in strange.items() if t not in own}
    refused = "{} carries a seal that was made in this checkout, not by the gate: it counts for nothing. Review, show " \
              "and seal it (`scripts/dev/gate seal`).".format(", ".join(own))
    if own and not seals:
        return 1, refused
    if not seals and not any(rec["seal"] for rec in record.values()):
        return 1, "No sealed ticket on this branch: there is no run to rebuild."
    branch = current_branch(root)
    if not branch:  # a cloud session may start so: its push would stay unknown, and the hand-over that is due unasked
        there = git(root, "for-each-ref", "--format=%(refname:lstrip=3)", "--points-at", "HEAD", "refs/remotes/origin")[1]
        return 1, "This copy stands on no branch (detached HEAD), so what is pushed cannot be told: `git switch {}`, " \
                  "then again.".format(next((name for name in there.split() if name != "HEAD"), "<the run's branch>"))
    pushed = git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/{}".format(branch))[1]
    at_remote = next((c for c in record_chain(record) if c["sha"] == pushed), None)

    def rebuild(st):
        for ticket, seal in seals.items():
            page = notion_id(seal["fields"].get("page"))
            if page:
                register_ticket(st, {"id": ticket, "page_id": page, "started": seal["at"], "head": seal["sha"],
                                     "url": "https://app.notion.com/p/" + page, "rebuilt": True})
        if active_ticket(st) in seals:
            st["ticket"]["rebuilt"] = True
        for ticket, rec in record.items() if seals else []:
            if rec["off"] and not registered(st, ticket):  # it left the run in the session before: it owes its page why
                register_ticket(st, {"id": ticket, "page_id": None, "url": None, "started": rec["off"],
                                     "head": rec["chain"][-1]["sha"], "rebuilt": True})
        know_seals(st, "took over", [seal["sha"] for seal in seals.values()])
        if at_remote and not any(p.get("head") == pushed for p in events(st, "push")):
            st.setdefault("events", []).extend([
                {"kind": "push", "at": at_remote["at"], "head": pushed, "tree": at_remote["tree"], "branch": branch,
                 "ticket": list(record)[-1], "main": merge_base_main(root), "rebuilt": True},
                {"kind": "handover-open", "at": now(), "items": ["the run's hand-over"]}])
    update_state(root, rebuild)
    state = load_state(root)
    record = run_record(root, state)
    lines = ["Run on `{}`: {}".format(branch, run_line(root, state, record))]
    lines += ["  {} - {} - taken over as its seal says: {}; shown: {}".format(
        t, registered(state, t).get("url") or "its page is not known", seal["fields"].get("review"),
        seal["fields"].get("shown")) for t, seal in seals.items()] + ([refused] if own else [])
    lost = [t for t in live_tickets(record) if not record[t]["seal"] and built_elsewhere(state, t)]
    if lost:
        lines.append("Not sealed, so its evidence is lost: {}. `scripts/dev/gate start` it, then review and show it "
                     "again.".format(", ".join(lost)))
    lines.append("The run's confirming review is not in the seals: it is made (again) on the final code.")
    lines.append("Pushed: {}".format(
        pushed[:10] + ". Read the page of each ticket taken over (notion-fetch): a callout that says In Review with this "
        "branch's PR counts as its Notion update." if at_remote else
        "nothing of it. The hand-over comes after the push."))
    return 0, "\n".join(lines)


# --------------------------------------------------------------------------
# Stop: the hand-over gate
# --------------------------------------------------------------------------


def waived(state, tree, gate):
    for w in reversed(events(state, "waiver")):
        if w.get("tree") == tree and w.get("gate") in (gate, "all"):
            return w
    return None


def gh_api(root, path, timeout=40, missing_ok=False, fields=None):
    """`gh api <path>` over GitHub's REST API - GraphQL (`gh pr view`, `gh pr checks`) is refused
    from Claude Code cloud sessions (KAN-154/155), REST works there and on the Mac alike.
    `{owner}/{repo}` in `path` are filled in by `gh` from the checkout's remote.
    Returns (data or None, problem or None); a refusal is reported in GitHub's own words.
    `missing_ok`: an HTTP 404 means "there is none" (e.g. an unprotected branch), not a problem.
    `fields`: a dict sent as a POST body (the one write the gates make: the check status, KAN-625)."""
    cmd = ["gh", "api", path]
    if fields:
        cmd += ["-X", "POST"] + [arg for key in sorted(fields) for arg in ("-f", "{}={}".format(key, fields[key]))]
    try:
        proc = subprocess.run(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, "GitHub could not be reached through `gh api` ({}).".format(exc.__class__.__name__)
    if proc.returncode != 0:
        if missing_ok and "(HTTP 404)" in (proc.stderr or ""):
            return None, None
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return None, "GitHub refused `gh api {}`: {}".format(path.split("?")[0], detail[0] if detail else
                                                            "exit {}".format(proc.returncode))
    try:
        return json.loads(proc.stdout or "null"), None
    except ValueError:
        return None, "Could not read the `gh api {}` response.".format(path.split("?")[0])


def gh_api_pages(root, path, key=None, per_page=100, max_pages=10):
    """Every page of a list endpoint: a plain JSON array, or the array under `key` (check-runs).
    Pages explicitly with `page=`: `gh api --paginate` follows next-page links that use numeric
    `repositories/<id>/...` paths, which the cloud proxy refuses."""
    items = []
    sep = "&" if "?" in path else "?"
    for page in range(1, max_pages + 1):
        data, problem = gh_api(root, "{}{}per_page={}&page={}".format(path, sep, per_page, page))
        if problem:
            return None, problem
        batch = (data or {}).get(key) or [] if key else (data or [])
        items.extend(batch)
        if len(batch) < per_page:
            return items, None
    # Never a silently shortened list: a missing failed run would read as green.
    return None, "`gh api {}` has more than {} entries - the gate does not read further.".format(
        path.split("?")[0], per_page * max_pages)


def pick_pull(pulls):
    """The PR `gh pr view <branch>` would show: the open one, else the most recent."""
    if not pulls:
        return None
    open_ones = [p for p in pulls if p.get("state") == "open"]
    return max(open_ones or pulls, key=lambda p: p.get("number") or 0)


def pr_from_rest(pull, check_runs, statuses, required=()):
    """The REST answers shaped as `ci_problem` reads them (formerly `gh pr view --json`).
    A required check (base-branch protection) that has not reported at all counts as pending -
    as GraphQL's EXPECTED did - so a job that never starts cannot let the gate through."""
    state = "MERGED" if pull.get("merged_at") else (pull.get("state") or "").upper()
    rollup = [{"name": c.get("name"), "status": (c.get("status") or "").upper(),
               "conclusion": (c.get("conclusion") or "").upper()} for c in check_runs]
    rollup += [{"__typename": "StatusContext", "context": st.get("context"), "state": (st.get("state") or "").upper()}
               for st in statuses]
    reported = {c.get("name") for c in check_runs} | {st.get("context") for st in statuses}
    rollup += [{"__typename": "StatusContext", "context": name, "state": "EXPECTED"}
               for name in required if name not in reported]
    return {"number": pull.get("number"), "url": pull.get("html_url"), "state": state,
            "headRefOid": (pull.get("head") or {}).get("sha"), "statusCheckRollup": rollup,
            "mergeCommit": pull.get("merge_commit_sha") if state == "MERGED" else None}


def branch_pull(root, branch):
    """(pull or None, problem or None) for `branch` in this checkout's GitHub repository."""
    pulls, problem = gh_api(root, "repos/{{owner}}/{{repo}}/pulls?state=all&per_page=100&head={{owner}}:{}".format(
        urllib.parse.quote(branch, safe="")))
    if problem:
        return None, problem
    return pick_pull(pulls or []), None


def pr_status(root, branch):
    """Return (problem or None, pr dict or None)."""
    if not shutil.which("gh"):
        return "The GitHub CLI `gh` is not installed, so the PR and CI cannot be verified " \
               "(`brew install gh`, `gh auth login`).", None
    pull, problem = branch_pull(root, branch)
    if problem:
        return problem + " - so the PR and CI cannot be verified.", None
    if pull is None:
        return "No pull request found for `{}`. Open it (`gh api -X POST repos/{{owner}}/{{repo}}/pulls`, or the " \
               "GitHub tools; title: what changed; body: exit criteria met / not met, verification, " \
               "screenshots).".format(branch), None
    sha = (pull.get("head") or {}).get("sha")
    check_runs, problem = gh_api_pages(root, "repos/{{owner}}/{{repo}}/commits/{}/check-runs".format(sha),
                                       key="check_runs")
    if problem:
        return problem + " - so CI cannot be verified.", None
    statuses, problem = gh_api_pages(root, "repos/{{owner}}/{{repo}}/commits/{}/statuses".format(sha))
    if problem:
        return problem + " - so CI cannot be verified.", None
    required, problem = required_checks(root, (pull.get("base") or {}).get("ref") or "main")
    if problem:
        return problem + " - so the required checks cannot be read.", None
    return None, pr_from_rest(pull, check_runs, latest_statuses(statuses), required)


def required_checks(root, base):
    """(names, problem): the status checks `base`'s branch protection requires (KAN-626). An unprotected
    branch (404) requires none. Both of GitHub's lists are read: `contexts` and the newer `checks`."""
    protection, problem = gh_api(root, "repos/{{owner}}/{{repo}}/branches/{}/protection/required_status_checks".format(
        urllib.parse.quote(base, safe="")), missing_ok=True)
    if problem:
        return [], problem
    names = list((protection or {}).get("contexts") or [])
    names += [c.get("context") for c in (protection or {}).get("checks") or [] if c.get("context")]
    return list(dict.fromkeys(names)), None


def override_notes(check_runs, statuses, required):
    """KAN-626: for each required check that was not green on the merged PR's head, the line `close` puts
    on the ticket - «merged by admin override, <check> was <state>». Anto may merge on red (his ruling,
    2026-11-10); the override is visible, never silent. `check_runs` and `statuses` are newest first."""
    runs, latest = {}, {}
    for c in check_runs:
        runs.setdefault(c.get("name"), c)
    for st in statuses:
        latest.setdefault(st.get("context"), st)
    notes = []
    for name in required:
        if name in latest:
            state = (latest[name].get("state") or "unknown").lower()
            green = state == "success"
        elif name in runs:
            state = (runs[name].get("conclusion") or runs[name].get("status") or "unknown").lower()
            green = state in ("success", "neutral", "skipped")
        else:
            state, green = "not reported", False
        if not green:
            notes.append("merged by admin override, {} was {}".format(name, state))
    return notes


def latest_statuses(statuses):
    """`commits/{sha}/statuses` lists every status ever posted, newest first; keep the newest per
    context (what the combined status reports)."""
    seen, latest = set(), []
    for st in statuses:
        if st.get("context") not in seen:
            seen.add(st.get("context"))
            latest.append(st)
    return latest


def ci_state(pr):
    """(pending, failed) check names of a PR, from `pr_from_rest`'s rollup."""
    pending, failed = [], []
    for c in pr.get("statusCheckRollup") or []:
        name = c.get("name") or c.get("context") or "?"
        if c.get("__typename") == "StatusContext":
            state = (c.get("state") or "").upper()
            if state in ("PENDING", "EXPECTED"):
                pending.append(name)
            elif state not in ("SUCCESS",):
                failed.append(name)
        else:
            if (c.get("status") or "").upper() != "COMPLETED":
                pending.append(name)
            elif (c.get("conclusion") or "").upper() not in ("SUCCESS", "NEUTRAL", "SKIPPED"):
                failed.append(name)
    return pending, failed


def only_main_came_in(commits, pr_head, head, on_main, clean_merge):
    """KAN-116: True when the PR's head `pr_head` leads back to `head` by first parents and every commit on
    that path above `head` is a two-parent merge whose second parent is on main (`on_main(sha)`) and whose
    tree is git's own merge result (`clean_merge(sha, first, second)`: no conflict, nothing edited in the
    merge) - GitHub's «Update branch» merges, nothing else. `commits` is REST `pulls/{n}/commits` (each has
    `sha` and `parents`); the walk starts at `pr_head`, whatever order the list is in."""
    parents_of = {c.get("sha"): [p.get("sha") for p in c.get("parents") or []] for c in commits or []}
    sha, hops = pr_head, 0
    while sha and sha != head and hops <= len(parents_of):
        parents = parents_of.get(sha) or []
        if len(parents) != 2 or not on_main(parents[1]) or not clean_merge(sha, parents[0], parents[1]):
            return False
        sha, hops = parents[0], hops + 1
    return bool(head) and sha == head and hops > 0


def merge_is_gits_own(root, sha, first, second):
    """KAN-116: True when merge commit `sha` of `first` and `second` has git's own merge result as its tree -
    no conflict, nothing edited in the merge (`git merge-tree --write-tree`, as KAN-683's carry-over)."""
    rc, out = git(root, "merge-tree", "--write-tree", first, second, timeout=60)
    rc_t, tree = git(root, "rev-parse", "--verify", "--quiet", sha + "^{tree}")
    return rc == 0 and rc_t == 0 and bool(out) and out.splitlines()[0].strip() == tree


def ci_problem(pr, head, commits=None, on_main=None, clean_merge=None):
    """The hand-over happens when the PR opens (KAN-619; Anto, 2026-11-10): it needs the PR open for
    the local HEAD and no check that has already FAILED. A check still running, or none reported yet
    (the first seconds after a push), does not hold it - green CI is a condition of merging, which
    `scripts/dev/gate close` reads (`close_ci_problem`).

    KAN-116: a MERGED PR whose head is GitHub's «Update branch» merge on top of the local HEAD passes
    when only main came in between (`only_main_came_in` over the PR's `commits`) and CI on the PR's head
    was green - nothing pending, nothing failed. Pushing is impossible then (the branch is gone)."""
    if pr.get("state") not in ("OPEN", "MERGED"):
        return "The pull request #{} is {} - open one for this branch.".format(
            pr.get("number"), (pr.get("state") or "unknown").lower())
    if pr.get("headRefOid") and head and pr["headRefOid"] != head:
        if pr.get("state") == "MERGED":
            if on_main and clean_merge and only_main_came_in(commits, pr["headRefOid"], head, on_main, clean_merge):
                pending, failed = ci_state(pr)
                if not pending and not failed:
                    return None
                return ("PR #{} was merged with only main merged in above your HEAD ({}), but CI on its head {} "
                        "was not green: {}.".format(pr.get("number"), head[:10], pr["headRefOid"][:10],
                                                    ", ".join(failed + pending)))
            return ("PR #{} was merged at head {}, not your local HEAD {}, and what lies between is not only "
                    "clean merges of main (KAN-116) - or it could not be read: `git fetch origin main "
                    "refs/pull/{}/head` and stop again. If code other than main came in after your push, it "
                    "was not reviewed here: say so, and waive `ci` with the reason only if Anto agrees."
                    .format(pr.get("number"), pr["headRefOid"][:10], head[:10], pr.get("number")))
        return "The PR's head ({}) is not your local HEAD ({}) - push the latest commit.".format(
            pr["headRefOid"][:10], head[:10])
    _pending, failed = ci_state(pr)
    if failed:
        return "CI failed: {}. Fix it, re-run `scripts/dev/check`, and push again.".format(", ".join(failed))
    return None


NIGHTLY_RED = ("failure", "timed_out", "startup_failure")


def nightly_predates(nightly_run, merged_at):
    """True when the nightly run started before the merge, so it says nothing about the merged code."""
    return bool(merged_at and nightly_run and (nightly_run.get("created_at") or "") < merged_at)


def close_ci_problem(merged_pr, nightly_run, merged_at=None):
    """KAN-619: `close` sets nothing Done on red CI. `merged_pr` is `pr_from_rest` of the merged PR
    (its head's and its merge commit's checks); `nightly_run` the latest completed nightly run of
    test.yml on main (a workflow-run dict, or None). A cancelled run is no verdict, and neither is one
    that started before the merge at `merged_at` (KAN-886: `close_ci_note` says so instead). Returns
    the refusal, or None."""
    failed = ci_state(merged_pr)[1]
    if nightly_run and (nightly_run.get("conclusion") or "") in NIGHTLY_RED \
            and not nightly_predates(nightly_run, merged_at):
        failed.append("the nightly run of {} on main ({}: {})".format(
            (nightly_run.get("head_sha") or "?")[:10], nightly_run.get("conclusion"), nightly_run.get("html_url")))
    if not failed:
        return None
    return ("CI is red for the merged work: {}. The ticket is not Done: file a Bug ticket on the Kanban board "
            "naming the failing job, and tell Anto.".format("; ".join(failed)))


def handover_pushes(state, session_id):
    """The pushes whose hand-over this session must complete: its own, or - while a
    hand-over is open - the latest push of any session."""
    pushes = [p for p in events(state, "push") if p.get("session") == session_id]
    if not pushes and handover_open(state):
        pushes = events(state, "push")[-1:]
    return pushes


def handover_check(root, state, pushes):
    """Everything the hand-over still misses for the latest of `pushes`: [(gate, text)]."""
    problems, number = [], None
    branch = current_branch(root) or "HEAD"
    head, tree = head_commit(root), head_tree(root)
    last_push = pushes[-1]
    record = pushed_record(root, state, last_push)
    live = live_tickets(record)
    # the ticket whose code was pushed, not one that was started since
    ticket = live[0] if live and registered(state, live[0]) else last_push.get("ticket") or active_ticket(state)
    fp = fingerprint(root)
    if fp and tree and fp != tree:
        problems.append(("code", "There are changes after the last commit. Commit, re-run "
                                 "`scripts/dev/check`, and push them (or discard them)."))
    rc, upstream = git(root, "rev-parse", "@{upstream}")
    if rc == 0 and upstream and head and upstream != head:
        problems.append(("push", "HEAD {} is not pushed (upstream is {}).".format(head[:10], upstream[:10])))
    if not waived(state, tree, "ci"):
        problem, pr = pr_status(root, branch)
        if problem:
            problems.append(("ci", problem))
        else:
            number = pr.get("number")
            commits = on_main = clean_merge = None
            if pr.get("state") == "MERGED" and pr.get("headRefOid") not in (None, head) and pr.get("mergeCommit"):
                # KAN-116: «Update branch» then merge - read what came in above HEAD. The merge commit and the
                # PR's head are fetched first (the session's last fetch is usually older than the merge).
                # "On main" is judged against main just before the merge, so the PR's own commits never
                # count as main's; each merge's tree must be git's own result (nothing edited in it).
                git(root, "fetch", "-q", "origin", "main", "refs/pull/{}/head".format(pr.get("number")), timeout=60)
                commits, _problem = gh_api_pages(root, "repos/{{owner}}/{{repo}}/pulls/{}/commits".format(
                    pr.get("number")))
                before = pr["mergeCommit"] + "^1"

                def on_main(sha):
                    return git(root, "merge-base", "--is-ancestor", sha, before)[0] == 0

                def clean_merge(sha, first, second):
                    return merge_is_gits_own(root, sha, first, second)
            problem = ci_problem(pr, head, commits, on_main, clean_merge)
            if problem:
                problems.append(("ci", problem))
    review = final_review(state, record, tree)
    if not waived_for(state, tree, RUN_SCOPE if len(live) > 1 else ticket, "review") and not (review and review.get("verdict") == "PASS"):
        verdict = (review or {}).get("verdict")
        if verdict == "FINDINGS":
            problems.append(("review", "The reviewer's verdict on this exact code is FINDINGS - address the "
                                       "findings, commit, then run the reviewer again."))
        elif verdict == "REREVIEW-REFUSED":
            problems.append(("review", "The re-review's verdict was refused: {}. Run the reviewer again as a "
                                       "full review (range `origin/main..HEAD`{}).".format(
                                           review.get("reason"), ", `TICKET: RUN`" if review.get("ticket") == RUN_SCOPE
                                           else "")))
        elif verdict == "UNCOMMITTED":
            problems.append(("review", "The reviewer ran while there were uncommitted changes and did not name "
                                       "the commit it reviewed. Commit, then run the reviewer again; its reply "
                                       "ends with `REVIEWED: <sha>` and `VERDICT: PASS`."))
        elif verdict:
            problems.append(("review", "The reviewer's reply for this code had no VERDICT line - run it again."))
        elif confirming_needed(state, record):
            problems.append(("review", "No confirming review of the run for this exact code. The reviews per ticket did "
                                       "not see the whole: delegate `origin/main..HEAD` to the `reviewer` agent as the "
                                       "run's confirming review (it ends with `TICKET: RUN`, `REVIEWED: <sha>` and "
                                       "`VERDICT: PASS`)."))
        else:
            problems.append(("review", "No reviewer PASS{} for this exact code. Delegate the final diff to the "
                                       "`reviewer` agent (it ends with {}`REVIEWED: <sha>` and `VERDICT: PASS`).".format(
                                           *(" of " + live[0], "`TICKET: {}`, ".format(live[0])) if live else ("", ""))))
    shot = latest([e for e in events(state, "screenshot") if e.get("tree") == tree])
    novisual = latest([e for e in events(state, "novisual") if e.get("tree") == tree])
    # a run is shown ticket by ticket, each on its own finished code (`run_problems`)
    if len(live) <= 1 and not (shot or novisual or waived_for(state, tree, ticket, "screenshot")):
        problems.append(("screenshot", "No screenshot of this exact code. Show the changed screen in the desktop "
                                       "preview - for work without a screen, the nearest visible artefact (the "
                                       "migrated record in the running app, say). Register any other capture "
                                       "with `scripts/dev/gate evidence screenshot <file under .claude/evidence/>`; "
                                       "only if nothing at all can be shown: `scripts/dev/gate no-visual "
                                       "\"<why>\"`, and say so in your reply."))
    if len(live) <= 1 and not (notion_update(state, ticket, last_push.get("at", ""), number)
                               or waived_for(state, tree, ticket, "notion")):
        if ticket:
            problems.append(("notion", "The Notion ticket {} was not updated after the push. Set In Review and "
                                       "write what shipped: PR link, each exit criterion met / NOT met, "
                                       "verification, screenshot.".format(ticket)))
        else:
            problems.append(("notion", "No active ticket, so no Notion update can be recorded. Register it with "
                                       "`scripts/dev/gate start KAN-<n> <ticket url>`, then set it In Review and "
                                       "write what shipped. A push without a ticket (a spike Anto asked for) is "
                                       "waived instead: `scripts/dev/gate waive notion \"<why>\"`."))
    return problems + run_problems(root, state, record, last_push, number)


def handover_problems(root, state, session_id):
    pushes = handover_pushes(state, session_id)
    if not pushes:
        return None  # no hand-over is due in this session
    return handover_check(root, state, pushes)


def stop_verdict(notion_after_push, stop_hook_active, message):
    """With a hand-over due and items missing: "open" for a legitimate stop that keeps the
    hand-over open - the ticket parked in Anto Review with its question callout (KAN-639) or in
    Attended Session with its note (ADR-281 (5)), or the second stop after a `DECISION NEEDED:` line - otherwise "block"."""
    if parked_for_anto(notion_after_push):
        return "open"
    if stop_hook_active and DECISION_NEEDED.search(message or ""):
        return "open"
    return "block"


def cmd_stop(data):
    root = root_from(data)
    if not root:
        return
    carry_merge_evidence(root)  # KAN-683: a merge the post-tool hook did not see (made outside Bash)
    state = load_state(root)
    session = data.get("session_id")
    ensure_check_status(root, state, handover_pushes(state, session))
    problems = handover_problems(root, state, session)
    if problems == []:
        tree = head_tree(root)
        done = latest(events(state, "handover-complete"))
        if handover_open(state) or not done or done.get("tree") != tree:
            append_event(root, "handover-complete", tree=tree, session=session)
        return
    message = data.get("last_assistant_message") or ""
    if problems:
        pushes = handover_pushes(state, session)
        last = pushes[-1] if pushes else {}
        # Only this session's writes since its last push, to the ticket it pushed: a parked ticket lets
        # the parking run stop, never a later session in this worktree nor another ticket's hand-over
        # - nor the other tickets of a run, whether they are on the branch or left it: a parked ticket is off the
        # branch, the rest is handed over
        record = pushed_record(root, state, last)
        run = any(t != last.get("ticket") for t in live_tickets(record) + [t for t, _since in left_tickets(root, state, record)])
        notion = [n for n in events(state, "notion") if n.get("at", "") >= last.get("at", "") and not n.get("read")
                  and n.get("session") == session and n.get("ticket") == last.get("ticket") and not run]
        if run_goes_on(root, state, last, message) or stop_verdict(notion, data.get("stop_hook_active"), message) == "open":
            # Waiting for Anto - the ticket is in Anto Review with its question or in Attended
            # Session with its note, or the reply asks him to decide - or a run was pushed between two
            # tickets and goes on: let it through and keep the hand-over open for the next session.
            append_event(root, "handover-open", items=[g for g, _ in problems], session=session)
            return
    if problems:
        reason = ("Hand-over gate: code was pushed, so the lifecycle must be complete before you stop. "
                  "Missing:\n" +
                  "\n".join("{}. {}".format(i + 1, p) for i, (_gate, p) in enumerate(problems)) +
                  "\nIf one of these truly cannot be met (Notion is down, say), run "
                  "`scripts/dev/gate waive <gate> \"<reason>\"` - Anto approves it - and state the reason in "
                  "your reply. If you need Anto's decision before you can go on, end your reply with a line "
                  "that starts `DECISION NEEDED:` followed by the question, and stop again. Anto in the conversation "
                  "(his desk, a project thread) is asked there, as a choice; a business question nobody reads "
                  "(a scheduled run, an unwatched cloud session) or one that stays unanswered goes in a callout "
                  "at the top of the ticket, Status Anto Review (CLAUDE.md, ADR-126); work that needs him at the desk and holds no question is parked with a "
                  "note in a callout there, Status Attended Session (ADR-281). " +
                  ("This is a run: a parked ticket leaves the branch, it does not end the run; between two tickets, "
                   "with the finished ones sealed and the next one started, end the reply with `RUN GOES ON: <what is "
                   "next>` (ADR-403). " if run else "") + "Gates: " +
                  ", ".join(sorted({g for g, _ in problems})))
        emit({"decision": "block", "reason": reason})
        return
    if not data.get("stop_hook_active") and COMPLETION_CLAIM.search(message):
        rc, dirty = git(root, "diff", "--name-only", "HEAD")
        if rc == 0 and dirty:
            files = dirty.splitlines()[:10]
            emit({"decision": "block", "reason": (
                "Your reply reads like a hand-over, but these tracked files have uncommitted changes: "
                + ", ".join(files) + ". If the work is finished, complete the lifecycle (commit, "
                "`scripts/dev/check`, reviewer, push, PR, Notion). If you are pausing for Anto's input, "
                "say so plainly and stop again.")})


# --------------------------------------------------------------------------
# CLI: scripts/dev/gate
# --------------------------------------------------------------------------

GATES = ("ci", "review", "screenshot", "notion", "all")


def names_ticket(pull, ticket):
    """True when the PR's title or head branch names `ticket` (KAN-46 is not KAN-461; `kan-1044-x` names KAN-1044)."""
    pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(ticket) + r"(?![0-9])", re.IGNORECASE)
    return any(pattern.search(text or "") for text in (pull.get("title"), (pull.get("head") or {}).get("ref")))


def pick_ticket_pull(ticket, own, pulls, number=None, carries=lambda pull: False):
    """(pull, refusal) for `close` (KAN-1052): the PR of the active ticket, never merely the checkout's
    branch - a session that closes a batch closes from one branch. `own` is the branch's PR (or None),
    `pulls` the repository's recent PRs, `number` the PR Anto named (`gate close --pr <n>`). Picked: the
    named PR if it names the ticket; else the branch's PR if it names it; else the one PR that does.
    None and a refusal when it cannot tell: no PR names it, or several do. A run's title cannot name every
    ticket, so for the named PR and the branch's own, `carries(pull)` - the ticket's seal is among its
    commits - counts as naming it (KAN-1306)."""
    known = {}
    for pull in ([own] if own else []) + list(pulls or []):
        known.setdefault(pull.get("number"), pull)
    if number is not None:
        pull = known.get(number)
        if pull is None:
            return None, "PR #{} does not exist in this repository.".format(number)
        if not (names_ticket(pull, ticket) or carries(pull)):
            return None, "PR #{} («{}») does not name {} in its title or branch, nor carry its seal.".format(
                number, pull.get("title") or "", ticket)
        return pull, None
    if own and (names_ticket(own, ticket) or carries(own)):
        return own, None
    named = [pull for pull in known.values() if names_ticket(pull, ticket)]
    if len(named) == 1:
        return named[0], None
    if not named:
        return None, ("No pull request names {} in its title or branch{}, so `close` cannot tell which PR is "
                      "its own. Name it: `scripts/dev/gate close --pr <n>`.".format(
                          ticket, " (this branch's is #{}, «{}»)".format(own.get("number"), own.get("title") or "")
                          if own else ""))
    listed = ", ".join("#{} ({})".format(p.get("number"), "merged" if p.get("merged_at") else p.get("state"))
                       for p in sorted(named, key=lambda p: p.get("number") or 0, reverse=True))
    return None, ("Several pull requests name {}: {}. Name the one that merged: `scripts/dev/gate close --pr <n>`."
                  .format(ticket, listed))


def ticket_pull(root, ticket, branch, number=None):
    """(pull, refusal) - `pick_ticket_pull` over GitHub's answers. Without an active ticket, the branch's PR."""
    if not shutil.which("gh"):
        return None, "The GitHub CLI `gh` is not installed, so the merged PR cannot be read."
    own, problem = branch_pull(root, branch) if branch else (None, None)
    if problem:
        return None, problem
    if not ticket:
        return (own, None) if own else (None, "No pull request for `{}`.".format(branch))
    pulls, problem = gh_api(root, "repos/{owner}/{repo}/pulls?state=all&sort=updated&direction=desc&per_page=100")
    if problem:
        return None, problem
    pulls = list(pulls or [])
    if number is not None and not any(p.get("number") == number for p in pulls + ([own] if own else [])):
        named, problem = gh_api(root, "repos/{{owner}}/{{repo}}/pulls/{}".format(number))  # older than the last 100
        if problem:
            return None, "PR #{} cannot be read: {}".format(number, problem)
        if isinstance(named, dict):
            pulls.append(named)

    def carries(pull):
        commits, _problem = gh_api_pages(root, "repos/{{owner}}/{{repo}}/pulls/{}/commits".format(pull.get("number")))
        return sealed_in([(c.get("commit") or {}).get("message") for c in commits or []], ticket)
    return pick_ticket_pull(ticket, own, pulls, number, carries)


def merged_ci(root, pull):
    """(refusal or None, note) for `close` (KAN-619): the merged PR's checks - on its head and on the
    merge commit - and the latest completed nightly run on main. A check that cannot be read is a
    refusal too: Done needs the answer. `pull` is the ticket's PR (`ticket_pull`, KAN-1052)."""
    runs, statuses, head_checks = [], [], None
    head_sha = (pull.get("head") or {}).get("sha")
    for sha in dict.fromkeys(filter(None, [head_sha, pull.get("merge_commit_sha")])):
        found_runs, problem = gh_api_pages(root, "repos/{{owner}}/{{repo}}/commits/{}/check-runs".format(sha),
                                           key="check_runs")
        if problem:
            return problem + " - CI cannot be confirmed.", ""
        runs += found_runs
        found, problem = gh_api_pages(root, "repos/{{owner}}/{{repo}}/commits/{}/statuses".format(sha))
        if problem:
            return problem + " - CI cannot be confirmed.", ""
        statuses += latest_statuses(found)
        if sha == head_sha:
            head_checks = (found_runs, found)
    nightly, problem = gh_api(root, "repos/{owner}/{repo}/actions/workflows/test.yml/runs"
                                    "?branch=main&status=completed&per_page=1")
    if problem:
        return problem + " - the nightly run cannot be read.", ""
    latest = ((nightly or {}).get("workflow_runs") or [None])[0]
    merged = pr_from_rest(pull, runs, latest_statuses(statuses))
    note = close_ci_note(merged, latest, pull.get("merged_at"))
    # KAN-626: what the required checks said on the head that merged - an admin override is put on the ticket
    required, problem = required_checks(root, (pull.get("base") or {}).get("ref") or "main")
    if problem:
        note = (note + " " if note else "") + problem + " - whether the merge overrode a required check is unknown."
    elif head_checks:
        overrides = override_notes(head_checks[0], head_checks[1], required)
        if overrides:
            note = (note + " " if note else "") + "On the ticket: «{}».".format("»; «".join(overrides))
    return close_ci_problem(merged, latest, pull.get("merged_at")), note


def close_ci_note(merged_pr, nightly_run, merged_at):
    """What `close` prints beside its verdict: checks still running, a cancelled nightly, and a
    nightly run that started before the merge - it then says nothing about the merged code yet."""
    notes = []
    pending = ci_state(merged_pr)[0]
    if pending:
        notes.append("Still running on the merged work: {}.".format(", ".join(pending)))
    if nightly_run is None:
        notes.append("No nightly run on main has completed yet - the merged code has had no full run.")
    else:
        if (nightly_run.get("conclusion") or "") == "cancelled":
            notes.append("The latest nightly run was cancelled - no verdict.")
        if nightly_predates(nightly_run, merged_at):
            notes.append("The latest nightly run ({}) started before the merge ({}): it does not cover the merged "
                         "code yet - say so in the Done callout.".format(nightly_run.get("created_at"), merged_at))
    return " ".join(notes)


def cli(argv):
    root = toplevel(os.getcwd())
    if not root:
        print("Not inside a git checkout.", file=sys.stderr)
        return 2
    cmd = argv[0] if argv else "status"
    rest = argv[1:]
    state = load_state(root)
    if cmd == "start":
        if len(rest) < 2 or not re.match(r"^KAN-\d+$", rest[0]):
            print("usage: scripts/dev/gate start KAN-<n> <notion url or page id>", file=sys.stderr)
            return 2
        page = notion_id(rest[1])
        if not page:
            print("Could not find a Notion page id in: " + rest[1], file=sys.stderr)
            return 2

        def start(st):
            # KAN-1306: the tickets started before stay registered, and so does what was recorded for them
            if st.get("ticket") and not registered({"tickets": st.get("tickets")}, active_ticket(st)):
                register_ticket(st, st["ticket"])
            st["ticket"] = {"id": rest[0], "page_id": page, "url": rest[1], "started": now(), "head": head_commit(root)}
            register_ticket(st, dict(st["ticket"]))
        update_state(root, start)
        print("Active ticket: {} (Notion page {}). Writes to this page count as its hand-over evidence."
              .format(rest[0], page))
        problem = next_ticket_problem(root)
        if problem:
            print("Not yet: " + problem)
        return 0
    if cmd == "seal":
        if len(rest) != 1 or not re.match(r"^KAN-\d+$", rest[0]):
            print("usage: scripts/dev/gate seal KAN-<n>", file=sys.stderr)
            return 2
        rc, text = seal_ticket(root, state, rest[0])
        print(text)
        return rc
    if cmd == "rebuild":
        rc, text = rebuild_run(root)
        print(text)
        return rc
    if cmd == "close":
        abandon = "--abandon" in rest
        number = None
        if "--pr" in rest:
            given = rest[rest.index("--pr") + 1] if rest.index("--pr") + 1 < len(rest) else ""
            if not given.lstrip("#").isdigit():
                print("usage: scripts/dev/gate close [--pr <n>] [--abandon]", file=sys.stderr)
                return 2
            number = int(given.lstrip("#"))
        branch = current_branch(root)
        ticket = (state.get("ticket") or {}).get("id")
        pending = state.get("ticket") or handover_open(state)
        if pending and not abandon:
            # KAN-1052: the active ticket's PR, not the branch's - closing KAN-917 from KAN-1044's branch read #514.
            pull, refusal = ticket_pull(root, ticket, branch, number)
            if refusal:
                print("{} The ticket stays open.".format(refusal), file=sys.stderr)
                return 2
            if not pull.get("merged_at"):
                print("PR #{} for {} is not merged, so the ticket stays open. `close` is for after Anto merged it; to "
                      "drop the ticket without a merge, Anto runs `scripts/dev/gate close --abandon`.".format(
                          pull.get("number"), ticket or "`{}`".format(branch)), file=sys.stderr)
                return 2
            print("Closing {} against PR #{} («{}»).".format(ticket or "the hand-over", pull.get("number"),
                                                            pull.get("title") or ""))
            refusal, note = merged_ci(root, pull)
            if note:
                print(note)
            if refusal:
                print(refusal, file=sys.stderr)
                return 3

        last_push = latest(events(state, "push")) or {}
        others = [t for t in live_tickets(pushed_record(root, state, last_push)) if t != ticket and registered(state, t)]

        def close(st):
            ticket = st.pop("ticket", None)
            st["tickets"] = [t for t in st.get("tickets") or [] if t.get("id") != (ticket or {}).get("id")]
            if handover_open(st) and not others:  # a run's hand-over stays open until its last ticket is closed
                st.setdefault("events", []).append({"kind": "handover-complete", "at": now(),
                                                    "tree": head_tree(root),
                                                    "reason": "ticket abandoned" if abandon else "ticket closed"})
            return ticket
        ticket = update_state(root, close)
        print("Closed {}.{}".format((ticket or {}).get("id", "no active ticket"),
                                    " Left of the run: {}.".format(", ".join(others)) if others else ""))
        return 0
    if cmd == "waive":
        if len(rest) < 2 or rest[0] not in GATES or not " ".join(rest[1:]).strip():
            print('usage: scripts/dev/gate waive <{}> "<reason>"'.format("|".join(GATES)), file=sys.stderr)
            return 2
        tree = fingerprint(root)
        ticket, record = active_ticket(state), run_record(root, state)
        if rest[0] == "review" and len(live_tickets(record)) > 1 and record.get(ticket, {}).get("seal"):
            ticket = RUN_SCOPE  # its own review is proved: what is left to waive is the confirming one
        append_event(root, "waiver", gate=rest[0], reason=" ".join(rest[1:]), tree=tree, ticket=ticket)
        print("Waived `{}` of {} for tree {}: {}. State this in your reply.".format(
            rest[0], "the run (its confirming review)" if ticket == RUN_SCOPE else ticket or "no ticket", (tree or "?")[:12],
            " ".join(rest[1:])))
        return 0
    if cmd == "approve-preserved":
        # KAN-418: reached through the hook's prompt to Anto (asked in an attended mode, denied otherwise), or
        # typed by Anto in his own terminal. Records the files' current content for the active ticket.
        rels = [os.path.relpath(os.path.normpath(os.path.join(os.getcwd(), f)), root).replace(os.sep, "/")
                for f in rest]
        if not rels or not all(is_preserved(r) for r in rels):
            print("usage: scripts/dev/gate approve-preserved <file on CLAUDE.md's preserve-verbatim list>...",
                  file=sys.stderr)
            return 2
        drifting = {d["path"] for d in preserved_drift(root)}
        unchanged = [r for r in rels if r not in drifting]
        if unchanged:
            print("Nothing to approve for {}: it matches main or an approval already given.".format(
                ", ".join(unchanged)), file=sys.stderr)
            return 2
        stats = {r: drift_stat(root, r) for r in rels}
        record_preserved_approval(root, rels, by="approve-preserved")
        print("Approved for {}: {} as it is now. A later change needs a new approval (KAN-418).".format(
            (state.get("ticket") or {}).get("id") or "no active ticket",
            ", ".join("{} ({} against main)".format(r, stats[r]) for r in rels)))
        return 0
    if cmd == "approve-setup":
        # KAN-648: reached only through the hook's prompt to Anto (pre-bash: asked in an attended mode, denied
        # in every other). This records the request; the post-tool hook binds it to the session that ran it.
        why = " ".join(rest).strip()
        if not why:
            print('usage: scripts/dev/gate approve-setup "<why this session changes the setup>"', file=sys.stderr)
            return 2
        update_state(root, lambda st: st.__setitem__("setup_request", {"why": why, "at": now()}))
        print("Setup approval requested: {}. The hook binds it to this session once the command ran through "
              "Anto's prompt in an attended mode, and says so; until then every setup edit still asks. Preserved "
              "app/core files and `git push` always ask; the approval ends with the session (KAN-648).".format(why))
        return 0
    if cmd == "no-visual":
        if not rest or not " ".join(rest).strip():
            print('usage: scripts/dev/gate no-visual "<why this change has no screen>"', file=sys.stderr)
            return 2
        append_event(root, "novisual", reason=" ".join(rest), tree=fingerprint(root), ticket=active_ticket(state))
        print("Recorded: no visible artefact for this code ({}). Say so in your reply.".format(" ".join(rest)))
        return 0
    if cmd == "evidence":
        if len(rest) != 2 or rest[0] != "screenshot" or not os.path.isfile(rest[1]):
            print("usage: scripts/dev/gate evidence screenshot <existing image file>", file=sys.stderr)
            return 2
        path = os.path.abspath(rest[1])
        inside = path.startswith(os.path.normpath(root) + os.sep)
        if inside and git(root, "check-ignore", "-q", path)[0] != 0:
            print("{} is inside the checkout and not ignored, so it would change the code tree it is evidence "
                  "for. Save captures under .claude/evidence/ and register that file.".format(rest[1]),
                  file=sys.stderr)
            return 2
        append_event(root, "screenshot", tool="file:" + rest[1], tree=fingerprint(root), ticket=active_ticket(state))
        print("Recorded screenshot " + rest[1])
        return 0
    if cmd == "fingerprint":
        print(fingerprint(root) or "")
        return 0
    if cmd == "venv-drift":
        # KAN-385: scripts/dev/check refuses to record a pass on a .venv pyproject.toml cannot produce.
        problems = venv_drift(root)
        print("\n".join("- " + p for p in problems))
        return 1 if problems else 0
    if cmd == "stamp-checks":
        if len(rest) < 2 or rest[1] not in ("pass", "fail"):
            print("usage: stamp-checks <tree> pass|fail [lanes...] [not-run=<lanes,>] [counts=<text>] "
                  "[selection=<text>] [seconds=<lane:s,>] [load=<text>]", file=sys.stderr)
            return 2
        # KAN-625: what the commit status says beside the lanes - the lanes left out and the test
        # counts. A lane name never holds `=`.
        extras = dict(a.split("=", 1) for a in rest[2:] if "=" in a)
        record = {"tree": rest[0], "result": rest[1], "lanes": [a for a in rest[2:] if "=" not in a], "at": now()}
        if "not-run" in extras:
            record["not_run"] = [lane for lane in extras["not-run"].split(",") if lane]
        if extras.get("counts"):
            record["counts"] = extras["counts"]
        # KAN-1118: each lane's seconds (`backend:903,...,total:958`) and the load average at the end.
        seconds = parse_lane_seconds(extras.get("seconds") or "")
        if seconds:
            record["seconds"] = seconds
        if extras.get("load"):
            record["load"] = extras["load"]
        # KAN-1075: the backend lane's tests - a selection by the coverage map, or the whole suite and why.
        if extras.get("selection"):
            record["selection"] = extras["selection"]
        update_state(root, lambda st: st.__setitem__("checks", record))
        return 0
    if cmd == "review-scope":
        # KAN-620: may the next review be a re-review of <previous sha>..HEAD? Read-only.
        if len(rest) not in (1, 2) or rest[1:] not in ([], [RUN_SCOPE]):
            print("usage: scripts/dev/gate review-scope <previously reviewed sha> [RUN]", file=sys.stderr)
            return 2
        rc, text = review_scope(root, state, rest[0], head_commit(root) or "HEAD", rest[1] if rest[1:] else active_ticket(state))
        print(text)
        return rc
    if cmd == "status":
        tree, fp = head_tree(root), fingerprint(root)
        checks = state.get("checks") or {}
        ticket = state.get("ticket")
        print("Checkout : {}  branch {}".format(root, current_branch(root)))
        print("HEAD tree: {}   working copy: {}".format((tree or "?")[:12],
                                                         "= HEAD" if fp == tree else (fp or "?")[:12] + " (uncommitted changes)"))
        print("Ticket   : {}".format("{} ({})".format(ticket.get("id"), ticket.get("url")) if ticket else
                                     "none - `scripts/dev/gate start KAN-<n> <url>` registers one"))
        record = run_record(root, state)
        if is_run(record):
            print("Run      : {}".format(run_line(root, state, record)))
        seen = state.get("permission_mode") if isinstance(state.get("permission_mode"), dict) else {}
        print("Mode     : {}".format("{} (session {}…, seen {})".format(
            mode_words(seen.get("mode")), (seen.get("session") or "?")[:8], seen.get("at")) if seen.get("mode") else
            "not seen yet - a hook records it at this checkout's next Bash command"))
        print("Check    : {} for tree {} ({}){}".format(
            checks.get("result", "never run"), (checks.get("tree") or "-")[:12], checks.get("at", "-"),
            " - " + checks["selection"] if checks.get("selection") else ""))
        # KAN-385: what the check runs on - the pinned security libraries, and whether the install
        # marker is current (the marker only: `uv pip check` is left to scripts/dev/check).
        versions = pinned_versions(root)
        drift = venv_drift(root, check_dependencies=False)
        print("Venv     : {} - {}".format(
            " · ".join("{} {}".format(name, versions[name] or "not installed") for name in VENV_PINNED),
            "STALE: " + drift[0] + "; run `scripts/dev/bootstrap`" if drift else
            "install marker current (pins checked by scripts/dev/check)"))
        review = final_review(state, record, fp)
        print("Review   : {}".format(
            "{} for this code{}".format(review.get("verdict"), " ({}: {})".format(review.get("mode"), review["reason"])
                                        if review.get("reason") else
                                        " (carried over the merge from {})".format(review["carried_from"][:10])
                                        if review.get("carried_from") else "") if review else
            "no confirming review of the run for this code" if confirming_needed(state, record) else "none for this code"))
        posted = latest(events(state, "check-status"))
        if posted:
            print("PR status: {} {} on {}: {}".format(CHECK_STATUS_CONTEXT, (posted.get("result") or "?").upper(),
                                                      (posted.get("commit") or "?")[:10], posted.get("detail")))
        shots = [e for e in events(state, "screenshot") if e.get("tree") == fp]
        novisual = latest([e for e in events(state, "novisual") if e.get("tree") == fp])
        print("Screens  : {} for this code{}".format(len(shots), " (no-visual noted)" if novisual else ""))
        drift = preserved_drift(root, state)
        ticket_id = (ticket or {}).get("id")
        standing = [a for a in state.get("preserved_approvals") or [] if isinstance(a, dict)
                    and a.get("ticket") in {ticket_id} | set(record)]
        print("Preserved: {}{}".format(
            "; ".join("{} {} WITHOUT approval".format(d["path"], d["kind"]) for d in drift) or "match main or approved",
            " (approved for {}: {})".format(", ".join(sorted({a["ticket"] or "no ticket" for a in standing})),
                                            ", ".join(sorted({a["path"] for a in standing})))
            if standing else ""))
        approvals = state.get("setup_approvals") or []
        print("Setup    : {}".format("; ".join(
            "approved for session {}… at {} (\"{}\")".format((a.get("session") or "?")[:8], a.get("at"), a.get("why"))
            for a in approvals if isinstance(a, dict)) or
            "every edit asks Anto (`scripts/dev/gate approve-setup \"<why>\"` asks once per session, KAN-648)"))
        push = push_problems(root, [], fetch=False)  # read-only: judged by the last fetched origin/main
        print("Push gate: " + ("would pass" if not push else "would BLOCK:\n  - " + "\n  - ".join(push)))
        pushes = events(state, "push")
        if pushes:
            problems = handover_check(root, state, pushes[-1:])
            opened = handover_open(state)
            print("Hand-over: {}{}".format(
                "OPEN since {} - ".format(opened.get("at")) if opened else "",
                "complete for the last push" if not problems else
                "would BLOCK:\n  - " + "\n  - ".join("{}: {}".format(g, p) for g, p in problems)))
        else:
            print("Hand-over: nothing pushed from this checkout yet")
        return 0
    if cmd == "evidence-verdict":
        # Read-only: what pr-light's evidence step (.github/workflows/pr.yml) posts for a commit
        # (KAN-647, KAN-909).
        if len(rest) != 1:
            print("usage: nexotec_hooks.py cli evidence-verdict <commit>", file=sys.stderr)
            return 2
        print(json.dumps(evidence_verdict(root, rest[0]) or {}))
        return 0
    if cmd == "selftest":
        return selftest()
    print("unknown command: " + cmd, file=sys.stderr)
    return 2


def selftest_guarded_writes():
    """KAN-642/KAN-700 (an interpreter's program or a fixer writing a guarded file is seen before the command)
    and KAN-418 (a preserved file is judged by its content after the command and at the push, whatever wrote
    it). Written against the hook's entry points only, so it runs - and fails - on the hook before the change."""
    cwd = os.getcwd()
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-guarded-")
    try:
        def sh(command):
            proc = subprocess.run(["bash", "-c", command], cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True)
            assert proc.returncode == 0, (command, proc.stderr)

        def put(rel, text):
            os.makedirs(os.path.dirname(os.path.join(repo, rel)), exist_ok=True)
            with open(os.path.join(repo, rel), "w") as fh:
                fh.write(text)
        sh("git init -q -b main")
        commit = "git -c user.name=t -c user.email=t@t commit -qam"
        for rel in ("app/core/auth.py", "app/core/tenancy.py", "app/core/outbox.py", "app/main.py",
                    "alembic/versions/platform/0001_x.py", "scripts/dev/check", ".claude/hooks/nexotec_hooks.py",
                    ".claude/agents/reviewer.md", "frontend/apps/dms/src/api/schema.d.ts"):
            put(rel, "x = 'old'\n")
        sh("git add -A && " + commit + " one")
        put("app/core/auth.py", "x = 'a'\n")
        sh(commit + " two && git update-ref refs/remotes/origin/main HEAD && git switch -qc kan-1-x")
        repo = toplevel(repo)
        update_state(repo, lambda st: st.__setitem__("ticket", {"id": "KAN-1", "page_id": "p", "url": "u"}))

        def says(fn, data):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                fn(dict({"cwd": repo, "session_id": "s1", "permission_mode": "acceptEdits"}, **data))
            return json.loads(out.getvalue() or "{}")

        def bash(command, mode="acceptEdits", **extra):
            said = says(cmd_pre_bash, dict({"tool_name": "Bash", "tool_input": {"command": command},
                                            "permission_mode": mode}, **extra))
            return (said.get("hookSpecificOutput") or {}).get("permissionDecision")

        def both(command):
            return bash(command), bash(command, mode="auto")

        # --- KAN-642 / KAN-700: an interpreter's program or a fixer names a guarded path it writes
        hook = ".claude/hooks/nexotec_hooks.py"
        heredoc = "python3 - <<'EOF'\nfrom pathlib import Path\nPath('{}').write_text('x')\nEOF".format(hook)
        assert both(heredoc) == ("ask", "deny"), both(heredoc)
        assert both("python3 -c \"open('app/core/auth.py','w').write('x')\"") == ("ask", "deny")
        assert both("cd app/core && python -c \"open('auth.py', 'a')\"") == ("ask", "deny")
        assert both("node -e \"require('fs').writeFileSync('app/core/auth.py', '')\"") == ("ask", "deny")
        assert both("perl -e 'open(my $f, \">\", \"app/core/auth.py\")'") == ("ask", "deny")
        assert both("ruby -e 'File.write(\"scripts/dev/check\", \"\")'") == ("ask", "deny")
        assert both("python3 <<< \"import os; os.remove('app/core/auth.py')\"") == ("ask", "deny")
        assert both("cat > /tmp/x.py <<'EOF'\nopen('app/core/auth.py','w')\nEOF\npython3 /tmp/x.py") == ("ask", "deny")
        assert both("bash -c \"python3 -c \\\"open('app/core/auth.py','w')\\\"\"") == ("ask", "deny")
        bound = "python3 - <<'EOF'\np = 'scripts/dev/check'\ntext = open(p).read()\nwith open(p, 'w') as f:\n    f.write(text)\nEOF"
        assert both(bound) == ("ask", "deny"), both(bound)
        multiline = "python3 - <<'EOF'\nimport shutil\nshutil.copy(\n    '/tmp/a',\n    'app/core/auth.py',\n)\nEOF"
        assert both(multiline) == ("ask", "deny"), both(multiline)
        # applied migrations, generated files and the gate state: denied in every mode
        assert both("python3 -c \"open('frontend/apps/dms/src/api/schema.d.ts','w')\"") == ("deny", "deny")
        assert both("python3 - <<'EOF'\nopen('alembic/versions/platform/0001_x.py', 'a').write('#')\nEOF") == \
            ("deny", "deny")
        assert both("python3 -c \"import os, shutil; "
                    "shutil.copy('/tmp/x', os.path.abspath('alembic/versions/platform/0001_x.py'))\"") == ("deny", "deny")
        assert both("python3 -c \"import shutil; "
                    "shutil.copy('/tmp/x', d := 'frontend/apps/dms/src/api/schema.d.ts')\"") == ("deny", "deny")
        assert both("python3 - <<'EOF'\nimport json\nprint(json.load(open('.git/nexotec-gates/state.json')))\nEOF") == \
            ("deny", "deny")
        # reading stays allowed; a here-document with no interpreter is data (a commit message)
        assert both("python3 -c \"print(open('{}').read()[:80])\"".format(hook)) == (None, None)
        assert both("python3 - <<'EOF'\nsrc = open('app/core/auth.py').read()\nopen('/tmp/out.txt', 'w').write(src)\nEOF") \
            == (None, None)
        assert both("git commit -F - <<'EOF'\nopen('app/core/auth.py','w')\nEOF") == (None, None)
        # ...and reads that look like writes on a careless reading stay allowed: a mode-like literal outside
        # open()'s own arguments, a `>` in a string, a copy's source (a copy writes its destination only)
        for read in ("python3 -c \"print(open('scripts/dev/check').read().replace('foo', 'bar'))\"",
                     "python3 -c \"import ast; ast.parse(open('app/core/auth.py').read(), 'auth.py')\"",
                     "python3 -c \"print(open('app/core/auth.py').read().count('>'))\"",
                     "python3 -c \"import shutil; shutil.copy('scripts/dev/check', '/tmp/check.bak')\"",
                     "node -e \"require('fs').copyFileSync('scripts/dev/check', '/tmp/c')\"",
                     "python3 -c 'import sys; print(sys.stdin.read())' <<< \"open('app/core/auth.py','w')\"",
                     "python3 -c \"import shutil, tempfile; shutil.copy('app/core/auth.py', tempfile.mkdtemp())\"",
                     "python3 -c \"import os, shutil; shutil.copy('app/core/auth.py', os.environ['TMPDIR'])\"",
                     "python3 -c \"import shutil; shutil.copy('scripts/dev/check', backup_name('scripts/dev/check'))\"",
                     "python3 -c \"import shutil; shutil.copy('app/core/auth.py', f'/tmp/{n}/auth.py')\"",
                     "python3 -c \"import shutil; shutil.copy('app/core/auth.py', '/tmp/bak/' + 'app/core/auth.py')\"",
                     "node -e \"const fs = require('fs'), path = require('path'); "
                     "fs.copyFileSync('scripts/dev/check', path.resolve('/tmp/bak', 'scripts/dev/check'))\"",
                     "python3 - <<'EOF'\nimport shutil\np = '/tmp/bak/' + 'app/core/auth.py'\n"
                     "shutil.copy('app/core/auth.py', p)\nEOF",
                     "python3 - <<'EOF'\nimport shutil, tempfile\ntmp = tempfile.mkdtemp()\n"
                     "shutil.copy('scripts/dev/check', tmp)\nEOF"):
            assert both(read) == (None, None), (read, both(read))
        for write in ("python3 -c \"import shutil; shutil.copy('/tmp/x', 'app/core/auth.py')\"",
                      "python3 -c \"open('scripts/dev/check', encoding='utf-8', mode='w').write('x')\"",
                      "python3 -c \"open('scripts/dev/check', newline='', mode='a')\"",
                      "ruby -e \"File.open('scripts/dev/check', mode: 'w')\"",
                      "python3 -c \"import shutil; shutil.copy('/tmp/x', dst='app/core/auth.py')\"",
                      "python3 -c \"import shutil; shutil.copy2('/tmp/x', 'app/core/auth.py', follow_symlinks=False)\"",
                      "node -e \"require('fs').copyFile('/tmp/x', 'scripts/dev/check', (e) => {})\"",
                      "node -e \"const fs = require('fs'); fs.copyFileSync('/tmp/x', 'scripts/dev/check', "
                      "fs.constants.COPYFILE_FICLONE)\"",
                      "ruby -e \"FileUtils.cp('/tmp/x', 'scripts/dev/check', verbose: true)\"",
                      "node -e \"const fs = require('fs'); fs.copyFileSync('/tmp/x', 'scripts/dev/check', flags)\"",
                      "python3 -c \"import shutil; shutil.copy('/tmp/x', r'app/core/auth.py')\"",
                      "python3 -c \"import shutil; shutil.copy('/tmp/x', f'scripts/dev/check')\"",
                      "node -e \"const fs = require('fs'); "
                      "fs.copyFileSync(fs.readdirSync('/tmp').map(f => '/tmp/' + f)[0], 'scripts/dev/check')\"",
                      "ruby -e \"FileUtils.cp({'a' => '/tmp/x'}['a'], 'scripts/dev/check')\"",
                      "python3 -c \"import os, shutil; shutil.copy('/tmp/x', os.path.abspath('app/core/auth.py'))\"",
                      "python3 -c \"import shutil; from pathlib import Path; "
                      "shutil.copy('/tmp/x', Path('app/core/auth.py').resolve())\"",
                      "node -e \"const fs = require('fs'), path = require('path'); "
                      "fs.copyFileSync('/tmp/x', path.resolve('scripts/dev/check'))\"",
                      "python3 -c \"import shutil; shutil.copy(s := '/tmp/x', 'app/core/auth.py')\"",
                      "python3 -c \"import shutil; shutil.copy('/tmp/x', (d := 'app/core/auth.py'))\"",
                      "ruby -e \"FileUtils.cp '/tmp/x', 'scripts/dev/check' if true\"",
                      "python3 - <<'EOF'\nimport shutil\nfrom pathlib import Path\np = Path('app/core/auth.py')\n"
                      "shutil.copy('/tmp/x', str(p))\nEOF",
                      "python3 - <<'EOF'\nimport shutil\np = 'scripts/dev/check'\nshutil.copy('/tmp/x', p)\nEOF",
                      "python3 -c \"import os, shutil; shutil.copyfile('/tmp/x', os.path.join('app/core', 'auth.py'))\"",
                      "python3 -c \"import shutil; shutil.move('app/core/auth.py', '/tmp/x')\"",  # removes it
                      "python3 - <<'EOF'\nfrom pathlib import Path\np = Path('app/core') / 'auth.py'\np.write_text('x')\nEOF",
                      "python3 -c \"import os; open(os.path.join('scripts/dev', 'check'), 'w')\"",
                      "uv run python3 -c \"open('app/core/auth.py','w')\"",
                      "perl -e 'open FH, \">app/core/auth.py\"'",
                      "ruff --config pyproject.toml format app/core/auth.py"):
            assert both(write) == ("ask", "deny"), (write, both(write))
        # fixers: their operands, a directory meaning the guarded files below it that the tool handles
        for fix in ("ruff format app/core/auth.py", "ruff check --fix app/core/auth.py",
                    "python3 -m ruff format app/core/auth.py", ".venv/bin/ruff check --fix app/core",
                    "black app/core/auth.py", "uv run isort app/core/auth.py"):
            assert both(fix) == ("ask", "deny"), (fix, both(fix))
        for fix in ("npx prettier --write .claude/agents/reviewer.md", "eslint --fix scripts/dev/check"):
            assert both(fix) == ("ask", "deny"), (fix, both(fix))
        for harmless in ("ruff format --check app/core/auth.py", "ruff check app/core/auth.py", "black --check app",
                         "npx prettier --check .claude/agents/reviewer.md", "ruff format app/main.py"):
            assert both(harmless) == (None, None), harmless
        assert both("ruff format alembic") == ("deny", "deny") and both("ruff format .") == ("deny", "deny")
        # KAN-882: an -i inside a single-dash option cluster is an in-place edit; a letter that takes an
        # argument ends the cluster (perl -Mstrict, sed -es/x/i/ name no -i)
        for in_place in ("perl -pi -e 's/a/b/' app/core/auth.py", "perl -pi.bak -e 's/a/b/' scripts/dev/check",
                         "perl -0pi -e 's/a/b/' app/core/auth.py", "perl -0777pi -e 's/a/b/' app/core/auth.py",
                         "perl -lpi -e 's/a/b/' scripts/dev/check", "perl -n0i -e 'print' app/core/auth.py",
                         "sed -ni 's/a/b/p' scripts/dev/check", "sed -Ei 's/a/b/' app/core/auth.py"):
            assert both(in_place) == ("ask", "deny"), (in_place, both(in_place))
        # KAN-897: perl reads -0x1Fpi as -0 then -x (a hex record separator would be -0x1F only with
        # hex digits in PERL_DIGIT_OPTIONS, which KAN-882 removed): nothing is edited in place
        for not_in_place in ("perl -Mstrict -ne 'print' app/core/auth.py", "sed -es/x/i/ app/core/auth.py",
                             "sed -n 's/i/x/p' scripts/dev/check", "perl -0x1Fpi -e 's/a/b/' app/core/auth.py",
                             "perl -0xpi -e 's/a/b/' app/core/auth.py"):
            assert both(not_in_place) == (None, None), (not_in_place, both(not_in_place))
        # KAN-883: a bare walrus destination keeps its closing bracket, and is stripped before str()/Path()
        assert both("python3 -c \"import os, shutil; shutil.copy('/tmp/x', d := os.path.join("
                    "'alembic/versions/platform', '0001_x.py'))\"") == ("deny", "deny")
        assert both("python3 -c \"import shutil; shutil.copy('/tmp/x', d := str('app/core/auth.py'))\"") == \
            ("ask", "deny")
        assert both("python3 -c \"import shutil; shutil.copy('/tmp/x', (d := str('scripts/dev/check')))\"") == \
            ("ask", "deny")

        # KAN-881: .claude/settings.local.json can carry hooks and allow rules - a setup file
        def edit(rel, mode):
            said = says(cmd_pre_edit, {"tool_name": "Edit", "permission_mode": mode, "tool_input": {
                "file_path": os.path.join(repo, rel), "old_string": "a", "new_string": "b"}})
            return (said.get("hookSpecificOutput") or {}).get("permissionDecision")
        assert (edit(".claude/settings.local.json", "acceptEdits"), edit(".claude/settings.local.json", "auto")) \
            == ("ask", "deny")
        assert both("echo '{}' > .claude/settings.local.json") == ("ask", "deny")
        assert both("echo '{}' > .claude/settings.local.json.bak") == (None, None)
        # an approved session (KAN-648) writes the setup unprompted this way too; a preserved file still asks
        update_state(repo, lambda st: st.__setitem__("setup_approvals", [{"session": "s1", "why": "w", "at": "t"}]))
        assert both(heredoc) == (None, "deny")
        assert both("python3 -c \"open('app/core/auth.py','w')\"") == ("ask", "deny")
        update_state(repo, lambda st: st.pop("setup_approvals"))

        # --- KAN-418: a preserved file is judged by its content after the command and at the push
        def post(command, mode="acceptEdits", **extra):
            return says(cmd_post_tool, dict({"tool_name": "Bash", "tool_input": {"command": command},
                                             "permission_mode": mode}, **extra))

        def drift_refusals():
            return [p for p in push_problems(repo, [], fetch=False) if "preserve-verbatim" in p]

        def revert():
            sh("git checkout -q HEAD -- app/core && git clean -qfd app/core")
            assert not post("git status").get("decision")
        assert not post("git status").get("decision") and not drift_refusals()
        ruff = os.path.join(cwd, ".venv", "bin", "ruff")
        ruff = ruff if os.path.exists(ruff) else shutil.which("ruff")
        if not ruff:
            print("selftest: no ruff on this machine - the `ruff format` case writes ruff's output by hand",
                  file=sys.stderr)
        writes = [
            "{} -c \"open('app/core/auth.py', 'a').write('y = 1\\n')\"".format(sys.executable),
            "{} - <<'EOF'\nopen('app/core/auth.py', 'a').write('z = 2\\n')\nEOF".format(sys.executable),
            # ruff turns 'a' into "a"; without ruff on this machine its output is written by hand
            "{} format -q app/core/auth.py".format(ruff) if ruff else "printf 'x = \"a\"\\n' > app/core/auth.py",
            "git show main~1:app/core/auth.py > app/core/auth.py",
        ]
        for write in writes:
            sh(write)
            said = post(write, mode="auto")
            assert said.get("decision") == "block" and "app/core/auth.py" in said.get("reason", "") \
                and "auto" in said["reason"], (write, said)
            assert not post("git status").get("decision")  # said once per content, then the push gate holds it
            sh(commit + " drift")
            assert drift_refusals() and "app/core/auth.py" in drift_refusals()[0], write
            sh("git reset -q --hard HEAD~1")
            revert()
            assert not drift_refusals()
        # Anto approves a content with `gate approve-preserved` - that content only, for this ticket only
        sh("echo 'y = 1' >> app/core/auth.py")
        assert "approve-preserved app/core/auth.py" in post("true").get("reason", "")
        os.chdir(repo)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert cli(["approve-preserved", "app/core/auth.py"]) == 0
            assert cli(["approve-preserved", "app/core/tenancy.py"]) == 2  # nothing to approve
            assert cli(["approve-preserved", "app/main.py"]) == 2  # not a preserved file
        os.chdir(cwd)
        assert not post("true").get("decision")
        sh(commit + " approved")
        assert not drift_refusals()
        sh("echo 'y = 2' >> app/core/auth.py")
        assert post("true").get("decision") == "block"  # a later change needs a new approval
        sh("git checkout -q HEAD -- app/core/auth.py")
        os.chdir(repo)
        with contextlib.redirect_stdout(io.StringIO()):
            cli(["start", "KAN-2", "https://app.notion.com/p/4013e79334dd81ea9cc1dcec65f5d621"])
        os.chdir(cwd)
        assert drift_refusals()  # the approval was KAN-1's
        sh("git reset -q --hard HEAD~1")
        update_state(repo, lambda st: st.__setitem__("ticket", {"id": "KAN-1", "page_id": "p", "url": "u"}))
        revert()
        # a yes at the hook's own prompt for that very write approves its result; no prompt, no approval
        edit_auth = {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(repo, "app/core/auth.py")}}
        said = says(cmd_pre_edit, dict(edit_auth, tool_use_id="t1"))
        assert (said.get("hookSpecificOutput") or {}).get("permissionDecision") == "ask"
        sh("echo 'w = 1' >> app/core/auth.py")
        assert not says(cmd_post_tool, dict(edit_auth, tool_use_id="t1")).get("decision")
        revert()
        assert says(cmd_pre_edit, dict(edit_auth, tool_use_id="t2", permission_mode="auto"))[
            "hookSpecificOutput"]["permissionDecision"] == "deny"
        sh("echo 'w = 2' >> app/core/auth.py")
        assert says(cmd_post_tool, dict(edit_auth, tool_use_id="t2", permission_mode="auto")).get("decision") == "block"
        revert()
        assert bash("sed -i s/a/b/ app/core/auth.py", tool_use_id="t3") == "ask"
        sh("sed -i s/a/b/ app/core/auth.py")
        assert not post("sed -i s/a/b/ app/core/auth.py", tool_use_id="t3").get("decision")
        revert()
        sh("sed -i s/a/c/ app/core/auth.py")  # a write no hook asked about (one that failed open, say)
        assert post("sed -i s/a/c/ app/core/auth.py", tool_use_id="t4").get("decision") == "block"
        revert()
        # an ask Anto declined (no post-tool call) approves no later write; nor does a yes reported unattended
        says(cmd_pre_edit, dict(edit_auth, tool_use_id="t5"))
        sh("echo 'u = 1' >> app/core/auth.py")
        assert says(cmd_post_tool, dict(edit_auth, tool_use_id="t9")).get("decision") == "block"
        revert()
        says(cmd_pre_edit, dict(edit_auth, tool_use_id="t6"))
        sh("echo 'u = 2' >> app/core/auth.py")
        assert says(cmd_post_tool, dict(edit_auth, tool_use_id="t6", permission_mode="auto")).get("decision") == "block"
        revert()
        update_state(repo, lambda st: st.pop("preserved_asks", None))
        before = os.path.getmtime(state_path(repo))
        post("true")  # nothing pending, nothing changed: the gate state is not rewritten
        assert os.path.getmtime(state_path(repo)) == before
        # an added or a deleted preserved file is a change too
        put("app/core/outbox_new.py", "x = 1\n")
        assert "added" in post("true").get("reason", "")
        revert()
        sh("rm app/core/tenancy.py")
        assert "deleted" in post("true").get("reason", "")
        revert()
        # main moving on is not a change on the branch, before or after it is merged in
        sh("git switch -q main && printf 'x = \"new\"\\n' > app/core/tenancy.py && {} main-moves && "
           "git update-ref refs/remotes/origin/main HEAD && git switch -q kan-1-x".format(commit))
        assert not post("true").get("decision") and not drift_refusals()
        sh("git -c user.name=t -c user.email=t@t merge -q --no-edit refs/remotes/origin/main")
        assert not post("true").get("decision") and not drift_refusals()
        # approve-preserved goes through Anto's prompt: asked attended, refused otherwise
        sh("echo 'v = 1' >> app/core/auth.py")
        assert bash("scripts/dev/gate approve-preserved app/core/auth.py") == "ask"
        for mode in ("auto", "bypassPermissions", "dontAsk", None):
            assert bash("scripts/dev/gate approve-preserved app/core/auth.py", mode=mode) == "deny", mode
        assert bash("scripts/dev/gate approve-preserved app/core/auth.py", agent_type="reviewer") == "deny"
        assert bash("python3 .claude/hooks/nexotec_hooks.py cli approve-preserved app/core/auth.py") == "deny"
        assert bash("scripts/dev/gate approve-preserved app/main.py") == "deny"
        revert()
    finally:
        os.chdir(cwd)
        shutil.rmtree(repo, ignore_errors=True)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings.json")) as fh:
        configured = json.load(fh)
    assert "Bash(scripts/dev/gate approve-preserved*)" in configured["permissions"]["ask"]
    matchers = [entry.get("matcher", "") for entry in configured["hooks"]["PostToolUse"]]
    assert any(re.fullmatch(m, tool) for m in matchers for tool in ("Edit",)) and \
        all(any(re.fullmatch(m, tool) for m in matchers) for tool in ("Bash", "Edit", "Write", "MultiEdit"))


def selftest_run():
    """KAN-1306, ADR-403: a run of several tickets on one branch - each ticket's review, screenshot and Notion
    update is asked for by the gate, and a new checkout rebuilds the record from the branch."""
    base = tempfile.mkdtemp(prefix="nexotec-selftest-run-")
    cwd, real_status = os.getcwd(), globals()["pr_status"]
    saved_remote = os.environ.pop("CLAUDE_CODE_REMOTE", None)
    pages = {"KAN-{}".format(n): "4143e79334dd810ca2d5d2b67bb2518{}".format(n) for n in range(1, 9)}
    pull = {"number": 7, "state": "OPEN", "statusCheckRollup": []}
    globals()["pr_status"] = lambda root, branch: (None, dict(pull, headRefOid=head_commit(root)))
    here = {"work": os.path.join(base, "w")}  # the checkout the helpers act on
    try:
        def said_by(fn, *args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = fn(*args)
            return rc, out.getvalue()

        def gate(*args):
            os.chdir(here["work"])
            try:
                return said_by(cli, list(args))
            finally:
                os.chdir(cwd)

        def hook(fn, **data):
            text = said_by(fn, dict({"cwd": here["work"], "session_id": "s1", "permission_mode": "default"}, **data))[1]
            return json.loads(text or "{}")

        def bash(command):
            return hook(cmd_pre_bash, tool_name="Bash", tool_input={"command": command}).get(
                "hookSpecificOutput", {}).get("permissionDecisionReason", "")

        def commit(subject, **files):
            for name, text in files.items():
                with open(os.path.join(here["work"], name + ".py"), "w") as fh:
                    fh.write(text)
            git(here["work"], "add", "-A")
            assert git(here["work"], "commit", "-q", "-m", subject)[0] == 0, subject
            return head_commit(here["work"])

        def review(verdict, *lines, **extra):
            sha = extra.get("sha") or head_commit(here["work"])
            hook(cmd_subagent_stop, agent_type="reviewer", last_assistant_message="\n".join(
                lines + ("REVIEWED: " + sha, "VERDICT: " + verdict)))
            return latest(events(load_state(here["work"]), "review"))

        def notion(ticket, status=None, callout=True):
            text = {"command": "insert_content", "content": "<callout>In Review - PR #7</callout>" if callout else "x"}
            hook(cmd_post_tool, tool_name="mcp__Notion__notion-update-page", tool_input=dict(text, page_id=pages[ticket]))
            if status:
                hook(cmd_post_tool, tool_name="mcp__Notion__notion-update-page", tool_input={
                    "command": "update_properties", "properties": {"Status": status}, "page_id": pages[ticket]})

        def push():
            assert git(here["work"], "push", "-q", "-u", "origin", "HEAD")[0] == 0
            hook(cmd_post_tool, tool_name="Bash", tool_input={"command": "git push -u origin HEAD"})

        def missing():
            """{ticket or 'run': gates} the hand-over still asks for."""
            state, found = load_state(here["work"]), {}
            for kind, text in handover_check(here["work"], state, events(state, "push")[-1:]):
                named = re.match(r"^(KAN-\d+)", text)
                found.setdefault(named.group(1) if named else "run", set()).add(kind)
            return found

        def stop(message="Done.", active=False):
            return hook(cmd_stop, stop_hook_active=active, last_assistant_message=message).get("decision")

        def read(ticket, status, pr, edited="2999-01-01T00:00:00.000Z"):
            page = {"text": "<properties>\n{\"Status\":\"" + status + "\",\"userDefined:ID\":\"" + ticket + "\"}\n"
                            "</properties><callout icon=\"x\">\nIn Review — [PR #" + str(pr) + "](u)\n</callout>",
                    "page_last_edited_at": edited}
            hook(cmd_post_tool, tool_name="mcp__Notion__notion-fetch", tool_input={"id": "https://app.notion.com/p/" + pages[ticket]},
                 tool_response=[{"type": "text", "text": json.dumps(page)}])

        def seconds_pass():
            """Everything recorded so far happened long ago: stamps have whole seconds, the test is faster."""
            def age(st):
                for e in st.get("events", []) + st.get("tickets", []) + [st.get("ticket") or {}]:
                    for key in ("at", "started"):
                        if e.get(key):
                            e[key] = (datetime.datetime.fromisoformat(e[key]) - datetime.timedelta(minutes=1)).isoformat()
            update_state(here["work"], age)
        git(base, "init", "-q", "--bare", os.path.join(base, "origin.git"))
        git(base, "init", "-q", "-b", "main", here["work"])
        here["work"] = work = toplevel(here["work"])
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
            git(work, "config", key, value)
        git(work, "remote", "add", "origin", os.path.join(base, "origin.git"))
        commit("start", base="b\n" * 20)
        git(work, "push", "-q", "origin", "main")
        git(work, "switch", "-q", "-c", "run-x")

        # --- the first ticket: sealed only once it is reviewed and shown
        gate("start", "KAN-1", pages["KAN-1"])
        assert "nothing to seal" in gate("seal", "KAN-1")[1]
        one = commit("KAN-1: a", a="a\n")
        rc, said = gate("seal", "KAN-1")
        assert rc == 1 and "was read by no review" in said and "no screenshot" in said, said
        assert "Not yet: KAN-1 is on this branch" in gate("start", "KAN-2", pages["KAN-2"])[1]
        assert "KAN-2 cannot begin" in bash("git commit -m 'KAN-2: b'"), "the second ticket began before the first's seal"
        gate("start", "KAN-1", pages["KAN-1"])
        assert bash("git commit -m 'KAN-1: more'") == ""
        more = commit("KAN-1: more", a="a1\n")
        assert "KAN-2 cannot begin" in bash("git commit --amend -m 'KAN-2: b'"), "the ticket before still has an unsealed commit"
        assert bash("scripts/dev/gate start KAN-2 u && git commit --amend --no-edit") == "", "an amend that keeps its message is KAN-1's"
        assert git(work, "reset", "-q", "--hard", more + "^")[0] == 0
        assert "KAN-2 cannot begin" in bash("scripts/dev/gate start KAN-2 u && git commit -F message.txt")
        assert "KAN-2 cannot begin" in bash("git commit -m 'KAN-2: b'"), "its subject says it is the second ticket"
        with open(os.path.join(work, ".git", "MERGE_HEAD"), "w") as fh:
            fh.write(one + "\n")
        assert bash("scripts/dev/gate start KAN-2 u && git commit --no-edit") == "", "a merge being concluded is no ticket's commit"
        os.remove(os.path.join(work, ".git", "MERGE_HEAD"))
        # a seal made round the gate stands for no review and no screenshot
        assert empty_commit(work, "KAN-1: sealed\n\n{} 1\nTicket: KAN-1\nPage: {}\nTree: {}\nCommits: 1\nReview: PASS\n"
                                  "Shown: yes\n".format(SEAL_MARKER, pages["KAN-1"], head_tree(work)), "forged")
        rc, said = gate("seal", "KAN-1")
        assert rc == 1 and "was read by no review" in said and "no screenshot" in said, said
        git(work, "reset", "-q", "--hard", one)
        assert review("FINDINGS")["ticket"] == "KAN-1", "a branch with one ticket: its review names none"
        gate("no-visual", "a gate has no screen")
        assert "open review FINDINGS" in gate("seal", "KAN-1")[1]
        one = commit("KAN-1: the finding", a="a2\n")
        assert review("PASS", "RE-REVIEW OF: " + git(work, "rev-parse", "HEAD^")[1][:12])["mode"] == "re-review"
        assert "no screenshot" in gate("seal", "KAN-1")[1], "the screenshot of the code before the fix counted"
        gate("no-visual", "a gate has no screen")
        tree = head_tree(work)
        update_state(work, lambda st: (st.pop("ticket"), st.pop("tickets")))
        assert "does not know the page" in gate("seal", "KAN-1")[1]
        gate("start", "KAN-1", pages["KAN-1"])
        rc, said = gate("seal", "KAN-1")
        assert rc == 0 and head_tree(work) == tree and head_commit(work) != one, said
        message = git(work, "log", "-1", "--format=%B")[1]
        assert message.startswith("KAN-1: sealed") and "nothing to show: a gate has no screen" in message, message
        assert "sealed already" in gate("seal", "KAN-1")[1]
        with open(os.path.join(work, "a.py"), "a") as fh:
            fh.write("uncommitted\n")
        assert "working copy differs" in gate("seal", "KAN-1")[1]
        git(work, "checkout", "-q", "--", "a.py")
        # only the gate seals: a typed commit with its trailer is refused, one that is not empty is work to review
        assert "made only by the gates" in bash("git commit --allow-empty -m 'Nexotec-Ticket-Seal: 1'")
        assert "made only by the gates" in bash("git commit --amend -m x")
        commit(message, z="z\n")
        assert run_record(work, load_state(work))["KAN-1"]["seal"] is None, "a seal that changes a file counted"
        git(work, "reset", "-q", "--hard", "HEAD^")
        # nor does a seal made round the gate prove anything: this checkout knows the ones it made
        update_state(work, lambda st: st.__setitem__("seals", {}))
        assert run_record(work, load_state(work))["KAN-1"]["seal"] is None and "did not make" in gate("status")[1]
        rc, said = gate("rebuild")
        assert rc == 1 and "made in this checkout, not by the gate" in said, said
        update_state(work, lambda st: know_seals(st, "made", [head_commit(work)]))
        assert run_record(work, load_state(work))["KAN-1"]["seal"]
        # a seal and a push in one line: the check's evidence commit would end up below the seal
        assert "follows `scripts/dev/gate seal`" in bash("scripts/dev/gate seal KAN-1 && git push")

        # --- the second: what is recorded belongs to the ticket that was active, or that the review names
        gate("start", "KAN-2", pages["KAN-2"])
        assert bash("git commit -m 'KAN-2: b'") == ""
        # a first commit without the number counts for the ticket before it; the reword the gate asks for is allowed
        slip = commit("b", b="b\n")
        assert "KAN-2: ..." in commit_name_note(work) and "cannot begin" in bash("git commit -m 'KAN-2: b'")
        assert bash("git commit --amend -m 'KAN-2: b'") == "", "the gate refused the reword it asks for"
        # several of them are reverted, as the gate says too: what came and went after a seal does not open it
        commit("c", c="c\n")
        assert "cannot begin" in bash("git commit --amend -m 'KAN-2: c'"), "one amend forgave two stray commits"
        git(work, "revert", "--no-edit", "HEAD")
        assert commit_name_note(work) == "", "it asked to reword a revert"
        assert "cannot begin" in bash("git commit -m 'KAN-2: b'"), "one of two was taken back"
        git(work, "revert", "--no-edit", slip)
        assert bash("git commit -m 'KAN-2: b'") == "", "the way out the gate names is refused"
        git(work, "revert", "--no-edit", "HEAD")
        assert "cannot begin" in bash("git commit -m 'KAN-2: b'"), "a commit that was brought back counted as gone"
        git(work, "revert", "--no-edit", "HEAD")
        assert bash("git commit -m 'KAN-2: b'") == "", "taken back once more, it is gone again"
        git(work, "reset", "-q", "--hard", slip + "^")
        # taking back what the seal covers opens it, until that is undone too
        git(work, "revert", "--no-edit", one)
        assert not run_record(work, load_state(work))["KAN-1"]["seal"], "sealed code was taken back under its seal"
        git(work, "revert", "--no-edit", "HEAD")
        assert run_record(work, load_state(work))["KAN-1"]["seal"], "back to the sealed code"
        git(work, "reset", "-q", "--hard", slip)
        # and a wrong number that is taken back is no ticket that left the run
        git(work, "commit", "-q", "--amend", "-m", "KAN-12: b")
        git(work, "revert", "--no-edit", "HEAD")
        assert run_record(work, load_state(work))["KAN-12"]["off"] and bash("git commit -m 'KAN-2: b'") == ""
        assert "KAN-12" not in str(run_problems(work, load_state(work), run_record(work, load_state(work)), {})), \
            "a wrong number that was taken back owes a callout on a page the gate does not know"
        assert git(work, "reset", "-q", "--hard", slip + "^")[0] == 0
        two = commit("KAN-2: b", b="b\n")
        commit("a note without a number", c="c\n")
        assert "gate counts it for KAN-2" in commit_name_note(work)
        # taking back a commit of main is this ticket's work, whatever number main's subject has
        commit("Revert \"KAN-900: on main\"\n\nThis reverts commit {}.".format("9" * 40), c="c2\n")
        gate("start", "KAN-1", pages["KAN-1"])
        gate("no-visual", "of the first ticket")
        gate("start", "KAN-2", pages["KAN-2"])
        assert "no screenshot" in gate("seal", "KAN-2")[1], "what another ticket showed counted"
        gate("no-visual", "none")
        assert review("PASS")["ticket"] is None, "a review that names no ticket was given one on a run"
        assert set(run_record(work, load_state(work))) == {"KAN-1", "KAN-2"}
        push()
        want = {"run": {"review"}, "KAN-1": {"notion"}, "KAN-2": {"review", "notion"}}
        assert missing() == want, missing()
        gate("start", "KAN-1", pages["KAN-1"])
        gate("waive", "all", "for KAN-1")
        assert missing() == {"KAN-2": {"review"}}, "`all` covered another ticket's review, or not every ticket's page"
        update_state(work, lambda st: st.__setitem__("events", [e for e in st["events"] if e["kind"] != "waiver"]))
        gate("start", "KAN-2", pages["KAN-2"])
        review("PASS", "TICKET: KAN-1")  # another ticket's review reads none of KAN-2's commits
        review("PASS", "TICKET: KAN-2", "SLICE FROM: " + two)  # nor does a slice that starts after its first commit
        for elsewhere in ("f" * 40, git(work, "commit-tree", head_tree(work), "-m", "of no branch")[1]):
            review("PASS", "TICKET: KAN-2", "SLICE FROM: " + elsewhere)
        # asked of the seal: an unsealed ticket always misses «review» in the hand-over
        assert "was read by no review" in gate("seal", "KAN-2")[1], "a slice that does not reach a commit read it"
        # nor a re-review that stands on the review of the ticket before
        assert review("PASS", "TICKET: KAN-2", "RE-REVIEW OF: " + one)["verdict"] == "REREVIEW-REFUSED"
        assert "was not one of KAN-2" in gate("review-scope", one)[1] and "was read by no review" in gate("seal", "KAN-2")[1]
        review("PASS", "TICKET: KAN-2", sha=two)
        assert gate("seal", "KAN-2")[0] == 0, "two slices that cover the ticket did not count"
        push()
        assert missing() == {"run": {"review"}, "KAN-1": {"notion"}, "KAN-2": {"notion"}}, missing()
        # a waiver of one ticket's review is none of the confirming one, which is waived once the ticket is sealed
        update_state(work, lambda st: st["events"].append({"kind": "waiver", "gate": "review", "ticket": "KAN-2", "at": now(),
                                                           "tree": head_tree(work)}))
        assert "run" in missing(), "waiving one ticket's review waived the run's"
        assert "confirming review" in gate("waive", "review", "no reviewer")[1] and "run" not in missing()
        update_state(work, lambda st: st.__setitem__("events", [e for e in st["events"] if e["kind"] != "waiver"]))
        # the last ticket's PASS names the final code, and still is no confirming review of the run
        last = head_commit(work)
        review("PASS", "TICKET: KAN-2")
        assert "run" in missing(), "a ticket's own review passed for the confirming one"
        review("FINDINGS", "TICKET: KAN-2")
        assert "review" in missing()["KAN-2"], "a finding on a sealed ticket left its seal standing"
        review("PASS", "TICKET: KAN-2")
        assert review("PASS", "TICKET: RUN", "RE-REVIEW OF: " + last)["verdict"] == "REREVIEW-REFUSED"
        assert "ticket's own" in gate("review-scope", last, "RUN")[1] and "allowed" in gate("review-scope", last)[1]
        assert review("FINDINGS", "TICKET: RUN")["ticket"] == "RUN"
        assert run_record(work, load_state(work))["KAN-1"]["seal"], "a finding on the run undid a seal by itself"

        # --- a finding on the run reopens that one ticket: its fix is read, shown and sealed again
        gate("start", "KAN-1", pages["KAN-1"])
        commit("KAN-1: found by the confirming review", a="a3\n")
        assert missing()["KAN-1"] == {"review", "screenshot", "notion"} and "review" not in missing()["KAN-2"], missing()
        review("PASS", "TICKET: RUN", "RE-REVIEW OF: " + last)
        assert missing()["KAN-1"] == {"screenshot", "notion"}, missing()
        gate("no-visual", "none")
        assert gate("seal", "KAN-1")[0] == 0
        # every ticket needs its own Notion update, made after its code was pushed
        notion("KAN-1", "In Review")
        seconds_pass()
        push()
        assert missing() == {"KAN-1": {"notion"}, "KAN-2": {"notion"}}, missing()
        assert "RUN GOES ON:" in hook(cmd_stop, last_assistant_message="Done.")["reason"]
        gate("start", "KAN-1", pages["KAN-1"])
        assert stop("RUN GOES ON: hardly") == "block", "every ticket is sealed: what is left is the hand-over"
        assert stop() == "block"
        gate("waive", "all", "Notion is down")
        assert missing() == {}, missing()
        update_state(work, lambda st: st.__setitem__("events", [e for e in st["events"] if e["kind"] != "waiver"]))
        gate("waive", "notion", "KAN-1's page is locked")
        assert missing() == {"KAN-2": {"notion"}}, "a waiver for one ticket covered the other"
        update_state(work, lambda st: st.__setitem__("events", [e for e in st["events"] if e["kind"] != "waiver"]))
        read("KAN-1", "In Review", 7)
        assert "KAN-1" in missing(), "the page read back stood for the write in the checkout that built the ticket"
        # KAN-1820 in the first run: a picture put on the page of a ticket that was pushed in the middle of it
        notion("KAN-2")
        notion("KAN-2", "In Progress")
        assert missing() == {"KAN-1": {"notion"}, "KAN-2": {"notion"}}, "a write that hands nothing over counted"
        notion("KAN-2", "In Review")
        assert missing() == {"KAN-1": {"notion"}}, missing()
        notion("KAN-2", "In Progress")
        assert missing() == {"KAN-1": {"notion"}, "KAN-2": {"notion"}}, "a ticket taken up again still counted"
        notion("KAN-1", "Anto Review")
        assert missing() == {"KAN-1": {"notion"}, "KAN-2": {"notion"}} and stop() == "block", \
            "a parked ticket let the run stop, or its code stay in the PR"
        assert "KAN-1 is parked and its code is on this branch" in hook(cmd_stop, last_assistant_message="Done.")["reason"]
        notion("KAN-1", "In Review")
        assert missing() == {"KAN-2": {"notion"}}, missing()
        notion("KAN-2", "In Review")
        assert missing() == {} and stop() is None and "complete for the last push" in gate("status")[1]
        assert "Run      : KAN-1 sealed" in gate("status")[1]

        # --- a clean merge of main keeps the seals and carries the confirming PASS; no ticket is updated again
        git(work, "switch", "-q", "main")
        commit("main moves", m="m\n")
        git(work, "push", "-q", "origin", "main")
        git(work, "switch", "-q", "run-x")
        git(work, "merge", "-q", "--no-edit", "origin/main")
        assert "the reviewer's PASS" in str(hook(cmd_post_tool, tool_name="Bash", tool_input={"command": "git merge origin/main"}))
        seconds_pass()
        push()
        assert missing() == {}, missing()

        # --- the run goes on after a push: a stop between two tickets keeps the hand-over open
        assert stop("RUN GOES ON: KAN-3 is next") is None  # handed over, nothing open
        gate("start", "KAN-3", pages["KAN-3"])
        three = commit("KAN-3: c", d="d\n")
        assert missing() == {"run": {"review", "push"}, "KAN-3": {"review", "screenshot", "notion"}}, missing()
        # the commit's own subject counts, not only the active ticket
        for typed in ("-m 'KAN-4: d'", "-qm 'KAN-4: d'", "--message='KAN-4: d'", "-F - <<'EOF'\nKAN-4: d\nEOF", "-m \"$(cat <<'EOF'\nKAN-4: d\nEOF\n)\""):
            assert "KAN-4 cannot begin" in bash("git commit " + typed), typed
        assert bash("git commit -m 'KAN-3: d'") == "" == bash("git commit -m 'KAN-1: d'")
        assert stop() == "block" and stop("RUN GOES ON: KAN-3 is half built") is None and handover_open(load_state(work))
        # neither the run's re-review nor another ticket's stands for the review of a ticket that began since
        reviewed = latest(events(load_state(work), "review"), ticket="RUN")["commit"]
        assert review("PASS", "TICKET: RUN", "RE-REVIEW OF: " + reviewed)["verdict"] == "PASS"
        assert missing()["KAN-3"] == {"review", "screenshot", "notion"}, missing()
        assert review("PASS", "TICKET: KAN-2", "RE-REVIEW OF: " + last)["verdict"] == "PASS"
        assert missing()["KAN-3"] == {"review", "screenshot", "notion"}, missing()
        # it goes on only with a ticket started since the push, and with every ticket before it sealed
        seconds_pass()
        push()
        assert stop("RUN GOES ON: KAN-3") == "block", "the pushed ticket's own hand-over was put off"
        gate("start", "KAN-4", pages["KAN-4"])
        assert stop("RUN GOES ON: KAN-4") == "block", "a run went on over an unsealed ticket"
        gate("start", "KAN-3", pages["KAN-3"])
        update_state(work, lambda st: st.__setitem__("tickets", [t for t in st["tickets"] if t["id"] != "KAN-4"]))
        # a ticket that parks half-way leaves nothing: exact reverts take it off, and its page says why
        four = commit("KAN-3: more of it", d="d2\n")
        git(work, "revert", "--no-edit", four)
        assert not run_record(work, load_state(work))["KAN-3"]["off"], "half of a ticket passed for none of it"
        git(work, "revert", "--no-commit", three)
        commit("Revert \"KAN-3: c\"\n\nThis reverts commit {}.".format(three), e="slipped in\n")
        assert not run_record(work, load_state(work))["KAN-3"]["off"], "a revert that changes something else too"
        git(work, "reset", "-q", "--hard", "HEAD^")
        git(work, "revert", "--no-edit", three)
        assert run_record(work, load_state(work))["KAN-3"]["off"]
        assert "left the run" in gate("seal", "KAN-3")[1]
        assert missing()["KAN-3"] == {"notion"}, missing()
        notion("KAN-3", callout=False)
        assert "KAN-3" in missing()
        notion("KAN-3", "In Review")
        assert "KAN-3" in missing(), "a ticket that left the branch passed on a page that says it is handed over"
        notion("KAN-3", "Anto Review")
        assert "KAN-3" not in missing(), missing()
        # taken back, it stands again
        git(work, "revert", "--no-edit", "HEAD")
        assert not run_record(work, load_state(work))["KAN-3"]["off"]
        git(work, "reset", "-q", "--hard", "HEAD^")

        # --- Anto's approval of a preserved file holds for its ticket, whichever ticket of the run is active
        update_state(work, lambda st: st.__setitem__("preserved_approvals", [
            {"path": "app/core/auth.py", "blob": "x", "ticket": "KAN-1"}]))
        os.makedirs(os.path.join(work, "app", "core"))
        with open(os.path.join(work, "app", "core", "auth.py"), "w") as fh:
            fh.write("approved\n")
        assert preserved_drift(work), "an unapproved preserved file passed"
        blob = working_blobs(work)["app/core/auth.py"]
        update_state(work, lambda st: st["preserved_approvals"][0].__setitem__("blob", blob))
        assert active_ticket(load_state(work)) == "KAN-3" and not preserved_drift(work)
        update_state(work, lambda st: st["preserved_approvals"][0].__setitem__("ticket", "KAN-9"))
        assert preserved_drift(work), "another branch's approval counted"
        update_state(work, lambda st: st["preserved_approvals"][0].__setitem__("ticket", None))
        assert preserved_drift(work), "an approval given with no ticket active held for a ticket"
        shutil.rmtree(os.path.join(work, "app"))

        # --- the session is lost: a new checkout rebuilds the record, and only the unsealed ticket is lost
        gate("start", "KAN-4", pages["KAN-4"])
        commit("KAN-4: never sealed", f="f\n")
        push()
        subprocess.run(["git", "clone", "-q", "-b", "run-x", os.path.join(base, "origin.git"), os.path.join(base, "w2")],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        here["work"] = work = toplevel(os.path.join(base, "w2"))
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
            git(work, "config", key, value)
        assert load_state(work) == {}
        assert "gate rebuild" in said_by(cmd_session_start, {"cwd": work, "session_id": "s2"})[1]
        # a ticket started here before another session sealed it is taken over too; a seal committed here is not
        gate("start", "KAN-1", pages["KAN-1"])
        update_state(work, lambda st: [t.__setitem__("started", "2000-01-01T00:00:00+00:00") for t in st["tickets"] + [st["ticket"]]])
        remote = head_commit(work)
        commit("KAN-5: never read", g="g\n")
        assert empty_commit(work, "KAN-5: sealed\n\n{} 1\nTicket: KAN-5\nPage: {}\nTree: {}\n".format(
            SEAL_MARKER, pages["KAN-5"], head_tree(work)), "by hand")
        rc, said = gate("rebuild")
        record = run_record(work, load_state(work))
        assert rc == 0 and "KAN-5 carries a seal that was made in this checkout" in said and record["KAN-1"]["seal"], said
        assert not record["KAN-5"]["seal"], "a seal made here round the gate was taken over"
        assert built_elsewhere(load_state(work), "KAN-1"), "taken over, yet its page read back would not count"
        assert "carries a seal" in gate("rebuild")[1] and not run_record(work, load_state(work))["KAN-5"]["seal"]
        git(work, "reset", "-q", "--hard", remote)
        os.remove(state_path(work))
        git(work, "worktree", "add", "-q", "--detach", os.path.join(base, "w3"), "HEAD~3")
        assert not made_here(toplevel(os.path.join(base, "w3")), git(work, "rev-parse", "HEAD~3")[1]), "a new worktree made it"
        git(base, "init", "-q", "-b", "run-x", os.path.join(base, "w4"))
        git(os.path.join(base, "w4"), "pull", "-q", os.path.join(base, "origin.git"), "run-x")
        assert head_commit(os.path.join(base, "w4")) == remote and not made_here(os.path.join(base, "w4"), remote)
        # a cloud session's clone can hold the run's branch only: the start and the rebuild fetch main themselves
        store = os.path.join(base, "origin.git")

        def alone(name, *how):
            git(base, "clone", "-q", "--single-branch", *how, "-b", "run-x", "file://" + store, os.path.join(base, name))
            return toplevel(os.path.join(base, name))

        def start(root):
            return said_by(cmd_session_start, {"cwd": root, "session_id": "s3"})[1]
        for i, told in enumerate(("gate rebuild", "KAN-1 sealed")):
            copy = alone("alone{}".format(i))
            assert not merge_base_main(copy)
            git(copy, "remote", "set-url", "origin", os.path.join(base, "gone.git"))
            assert "could not be fetched" in start(copy) and "Run on this branch" not in start(copy), start(copy)
            assert rebuild_run(copy)[0] == 1 and "could not be fetched" in rebuild_run(copy)[1]
            git(copy, "remote", "set-url", "origin", "file://" + store)
            said = str(rebuild_run(copy)) if i else start(copy)
            assert told in said and "could not be fetched" not in said, said
            # main moves on: this copy follows it, so the push gate and `land` do not judge by the main of its start
            was = git(copy, "rev-parse", "origin/main")[1]
            git(store, "update-ref", "refs/heads/main", git(store, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                                            "commit-tree", "main^{tree}", "-p", "main", "-m", "main moves on")[1])
            assert fetch_main(copy)[0] and git(copy, "rev-parse", "origin/main")[1] != was, "origin/main stands still"
            assert "does not contain origin/main" in (behind_main_problem(copy, "HEAD") or "")
            git(store, "update-ref", "refs/heads/main", was)
        shallow = alone("shallow", "--depth", "1")
        assert "no common commit" in start(shallow) and "no common commit" in rebuild_run(shallow)[1], start(shallow)
        git(shallow, "fetch", "-q", "--unshallow", "origin")
        assert "gate rebuild" in start(shallow), start(shallow)
        whole = os.path.join(base, "whole")
        git(base, "clone", "-q", "-b", "run-x", store, whole)
        assert "gate rebuild" in start(whole) and not os.path.exists(os.path.join(git_dir(whole), "FETCH_HEAD")), \
            "fetched, though origin/main is there"
        # a cloud session may start on a detached HEAD: the push would stay unknown, and the due hand-over unasked
        git(whole, "checkout", "-q", "--detach")
        rc, said = rebuild_run(whole)
        assert rc == 1 and "`git switch run-x`" in said and not load_state(whole).get("events"), said
        git(whole, "switch", "-q", "run-x")
        assert "Pushed: " + head_commit(whole)[:10] in rebuild_run(whole)[1] and events(load_state(whole), "handover-open")
        rc, said = gate("rebuild")
        assert rc == 0 and "KAN-1 sealed" in said and "KAN-3 taken off" in said and "lost: KAN-4" in said, said
        assert registered(load_state(work), "KAN-2")["page_id"] == pages["KAN-2"]
        assert gate("rebuild")[0] == 0 and len(events(load_state(work), "push")) == 1, "the push was rebuilt twice"
        assert missing() == {"run": {"review"}, "KAN-1": {"notion"}, "KAN-2": {"notion"}, "KAN-3": {"notion"},
                             "KAN-4": {"review", "screenshot", "notion"}}, missing()
        assert stop() == "block", "the new session could leave the run's hand-over"
        # when a ticket was first pushed is not known here: its seal's own time counts, not the last push's
        update_state(work, lambda st: events(st, "push")[-1].__setitem__("at", "2999-06-01T00:00:00+00:00"))
        read("KAN-1", "In Progress", 7)
        read("KAN-1", "In Review", 6)
        read("KAN-1", "In Review", 7, edited="2000-01-01T00:00:00.000Z")
        assert "KAN-1" in missing(), "a page that is not handed over, or for another PR, counted"
        read("KAN-1", "In Review", 7)
        read("KAN-2", "Done", 7)
        assert set(missing()) == {"run", "KAN-3", "KAN-4"}, missing()
        told = str(run_problems(work, load_state(work), run_record(work, load_state(work)), {}))
        assert "read it (notion-fetch)" in told and "gate waive notion" in told, told
        read("KAN-3", "Anto Review", 7, edited="2000-01-01T00:00:00.000Z")
        assert "KAN-3" in missing(), "its page was written before it was taken off"
        for handed_over in ("In Review", "Done"):
            read("KAN-3", handed_over, 7)
            assert "KAN-3" in missing(), "a ticket taken off is still handed over on its page"
        read("KAN-3", "Anto Review", 7)
        assert set(missing()) == {"run", "KAN-4"}, missing()

        # --- close: the PR's title cannot name every ticket, its seal does; the last one ends the hand-over
        messages = git(work, "log", "--reverse", "--format=%B%x02", "origin/main..HEAD")[1].split("\x02")
        messages = [m.lstrip("\n") for m in messages]
        assert [sealed_in(messages, "KAN-{}".format(n)) for n in range(1, 6)] == [True, True, False, False, False]
        assert not sealed_in(messages + ["KAN-1: after its seal"], "KAN-1"), "a seal that was opened again counted"
        titled = {"number": 7, "title": "Run 1", "head": {"ref": "run-x"}}
        assert pick_ticket_pull("KAN-1", titled, [], 7)[0] is None
        assert pick_ticket_pull("KAN-1", titled, [], 7, lambda p: True)[0] is titled
        gate("start", "KAN-1", pages["KAN-1"])
        assert "Left of the run: KAN-2" in gate("close", "--abandon")[1] and handover_open(load_state(work))
        gate("start", "KAN-2", pages["KAN-2"])
        gate("close", "--abandon")
        assert not handover_open(load_state(work))

        # --- one ticket reviewed in slices needs the confirming review too: the last slice names the final code
        git(work, "switch", "-q", "-c", "kan-5-x", "--no-track", "origin/main")
        gate("start", "KAN-5", pages["KAN-5"])
        first = commit("KAN-5: slice one", g="g\n")
        commit("KAN-5: slice two", h="h\n")
        push()
        assert "screenshot" in missing()["run"], "a branch with one ticket was handed over without a screenshot"
        gate("no-visual", "none")
        read("KAN-5", "In Review", 7)
        assert missing() == {"run": {"review", "notion"}}, "a page read back passed for a ticket built here"
        read("KAN-5", "Anto Review", 7)
        assert stop() == "block", "a page read back passed for the write that parks a ticket"
        gate("start", "KAN-5", pages["KAN-5"])
        assert stop("RUN GOES ON: more") == "block", "a branch with one ticket is no run"
        notion("KAN-5", "In Review")
        review("PASS", "TICKET: KAN-5", "SLICE FROM: " + first)
        assert missing() == {"run": {"review"}, "KAN-5": {"review"}}, missing()
        review("PASS", "TICKET: RUN")
        assert missing() == {"KAN-5": {"review"}}, missing()
        review("PASS", "TICKET: KAN-5", sha=first)
        assert missing() == {}, missing()
        # ...and a ticket started here that left no commit of its own number still owes its page a word
        update_state(work, lambda st: register_ticket(st, {"id": "KAN-6", "page_id": pages["KAN-6"], "head": first,
                                                           "started": now()}))
        assert missing() == {}, "a ticket that was only registered, never written to, owes nothing"
        notion("KAN-6", "In Progress", callout=False)
        assert missing() == {"KAN-6": {"notion"}}, missing()
        notion("KAN-6", "Attended Session")
        assert missing() == {}, missing()
        # one that was started on another branch of this checkout owes this branch nothing
        update_state(work, lambda st: register_ticket(st, {"id": "KAN-7", "page_id": pages["KAN-7"], "head": "0" * 40,
                                                           "started": now()}))
        notion("KAN-7", "In Progress", callout=False)
        assert missing() == {}, missing()
        # nor does a ticket that was built on another branch, though it was started where this one begins
        git(work, "branch", "kan-8-x", git(work, "commit-tree", head_tree(work), "-p", "HEAD", "-m", "KAN-8: elsewhere")[1])
        update_state(work, lambda st: register_ticket(st, {"id": "KAN-8", "page_id": pages["KAN-8"], "started": now(),
                                                           "head": git(work, "rev-parse", "origin/main")[1]}))
        # (the commit above grew on this branch: set aside, not built elsewhere)
        notion("KAN-8", "In Review", callout=False)
        assert missing() == {"KAN-8": {"notion"}}, "what was set aside from this branch counted as built elsewhere"
        for message, owed in (("a note\n\nKAN-8 is only named here", True), ("KAN-8: elsewhere", False)):
            git(work, "branch", "-f", "kan-8-x", git(work, "commit-tree", head_tree(work), "-p", "origin/main", "-m", message)[1])
            assert ("KAN-8" in missing()) is owed, message
        git(work, "branch", "-m", "kan-8-x", "kan-8-parked")
        assert missing() == {"KAN-8": {"notion"}}, "a parked ticket's side branch counted as another branch"
        git(work, "branch", "-m", "kan-8-parked", "kan-8-x")
        # the run's first ticket, reset away: nothing on the branch leads to its commit any more, the branch's log does
        tip = head_commit(work)
        git(work, "reset", "-q", "--hard", "origin/main")
        commit("KAN-8: half", h="h\n")
        git(work, "branch", "-f", "kan-8-x")
        git(work, "reset", "-q", "--hard", tip)
        assert missing() == {"KAN-8": {"notion"}}, "the run's first ticket, set aside, counted as built elsewhere"
        # what a branch held when it was created came from the other one: that ticket was built there
        branch = current_branch(work)
        git(work, "switch", "-q", "-c", "run-y", "kan-8-x")
        git(work, "reset", "-q", "--hard", tip)
        assert missing() == {}, "a ticket of the branch this one was cut from counted as set aside"
        git(work, "switch", "-q", branch)
        update_state(work, lambda st: st.__setitem__("tickets", [t for t in st["tickets"] if t["id"] != "KAN-8"]))
        # a waiver given for a ticket that is not in the PR excuses nothing of the one that is
        push()
        gate("start", "KAN-6", pages["KAN-6"])
        for kind in ("notion", "screenshot", "review"):
            gate("waive", kind, "for KAN-6")
        update_state(work, lambda st: st.__setitem__("events", [e for e in st["events"] if e["kind"] not in ("notion", "novisual", "review")]))
        assert missing() == {"run": {"notion", "screenshot", "review"}}, missing()
        gate("start", "KAN-5", pages["KAN-5"])
        for kind in ("notion", "screenshot", "review"):
            gate("waive", kind, "for KAN-5")
        assert missing() == {}, missing()
        update_state(work, lambda st: (st.__setitem__("events", [e for e in st["events"] if e["kind"] != "waiver"]),
                                       st.__setitem__("tickets", [t for t in st["tickets"] if t["id"] != "KAN-6"])))
        gate("no-visual", "none")
        review("PASS")
        notion("KAN-5", "In Review")
        assert missing() == {}, missing()
        # a parked ticket that left the branch does not let the session stop before the finished one is handed over
        gate("start", "KAN-4", pages["KAN-4"])
        commit("KAN-4: half of it", f="f\n")
        git(work, "revert", "--no-edit", "HEAD")
        push()
        notion("KAN-4", "Anto Review")
        update_state(work, lambda st: st.__setitem__("events", [e for e in st["events"] if e.get("ticket") != "KAN-5" or
                                                                e["kind"] != "notion"]))
        assert live_tickets(run_record(work, load_state(work))) == ["KAN-5"] and stop() == "block", \
            "a parked ticket excused the finished one from its Notion update"
        # nor does its review stand for the finished one's (the earlier ones read this very code: out of the way)
        update_state(work, lambda st: st.__setitem__("events", [e for e in st["events"] if e["kind"] != "review"]))
        review("PASS", "TICKET: KAN-4")
        assert "review" in missing()["run"], "the review of a ticket that left stood for the one that is in the PR"
        review("PASS", "TICKET: KAN-5")
        assert "review" not in missing()["run"]
        # a review recorded before KAN-1306 names no ticket and counts, also once a merge of main carried it over
        update_state(work, lambda st: [e.pop("ticket", None) for e in st["events"] if e["kind"] == "review"] and None)
        branch = current_branch(work)
        git(work, "switch", "-q", "main")
        commit("main moves on", zz="z\n")
        git(work, "push", "-q", "origin", "main")
        git(work, "switch", "-q", branch)
        assert git(work, "merge", "-q", "--no-edit", "origin/main")[0] == 0
        push()
        carry_merge_evidence(work)
        assert "review" not in missing()["run"], "a carried review without a ticket stopped counting"
    finally:
        os.chdir(cwd)
        globals()["pr_status"] = real_status
        if saved_remote is not None:
            os.environ["CLAUDE_CODE_REMOTE"] = saved_remote
        shutil.rmtree(base, ignore_errors=True)


def selftest():
    """Cheap assertions run by scripts/dev/check whenever .claude/ changes."""
    def words(command):
        return [w for w, _r in shell_commands(command)]

    # --- KAN-385: a .venv pyproject.toml cannot produce (the comparison; the conflict check is
    # `uv pip check`'s own, shown by a dry run)
    venv_root = tempfile.mkdtemp(prefix="nexotec-selftest-venv-")
    try:
        assert venv_drift(venv_root, check_dependencies=False) == ["this checkout has no .venv"]
        site = os.path.join(venv_root, ".venv", "lib", "python3.13", "site-packages")
        os.makedirs(os.path.join(site, "argon2_cffi-25.1.0.dist-info"))
        with open(os.path.join(site, "argon2_cffi-25.1.0.dist-info", "METADATA"), "w") as fh:
            fh.write("Metadata-Version: 2.4\nName: argon2-cffi\nVersion: 25.1.0\n")
        pyproject, marker = os.path.join(venv_root, "pyproject.toml"), os.path.join(venv_root, VENV_MARKER)
        open(pyproject, "w").close()
        drift = venv_drift(venv_root, check_dependencies=False)
        assert len(drift) == 1 and "is missing" in drift[0], drift
        open(marker, "w").close()
        os.utime(pyproject, (1_700_000_000, 1_700_000_000))
        os.utime(marker, (1_700_000_000, 1_700_000_000))
        assert venv_drift(venv_root, check_dependencies=False) == [], "a marker as new as pyproject.toml is fresh"
        os.utime(marker, (1_699_999_000, 1_699_999_000))  # touch -d: installed before pyproject.toml changed
        drift = venv_drift(venv_root, check_dependencies=False)
        assert len(drift) == 1 and "pyproject.toml is newer than the last install" in drift[0], drift
        assert pinned_versions(venv_root) == {"cryptography": None, "webauthn": None, "argon2-cffi": "25.1.0",
                                              "pyotp": None}, pinned_versions(venv_root)
        assert dependency_check(venv_root) == (None, ".venv/bin/python is missing")  # not a "conflict"
        # KAN-757 (3): exit 1 with a finding is a conflict; uv's own error (exit 2, or an `error:` line) is not
        os.utime(marker, (1_700_000_000, 1_700_000_000))
        real_check = globals()["dependency_check"]
        try:
            for rc, out, said in ((1, "Checked 3 packages\nfoo 1.0 requires bar<2, but bar 2.1 is installed",
                                   "conflict with the pins"),
                                  (2, "error: Failed to query Python interpreter", "failed: error: Failed to query"),
                                  (1, "error: No virtual environment found", "failed: error: No virtual"),
                                  (1, "", "failed without output")):
                globals()["dependency_check"] = lambda root, rc=rc, out=out: (rc, out)
                drift = venv_drift(venv_root)
                assert len(drift) == 1 and said in drift[0], (rc, out, drift)
                assert ("conflict" in drift[0]) == (said == "conflict with the pins"), drift
        finally:
            globals()["dependency_check"] = real_check
    finally:
        shutil.rmtree(venv_root, ignore_errors=True)

    # --- reading shell commands
    assert words("cd x && git push -u origin HEAD") == [["cd", "x"], ["git", "push", "-u", "origin", "HEAD"]]
    assert words("timeout 120 git push origin HEAD") == [["git", "push", "origin", "HEAD"]]
    assert words("nohup nice -n 5 env FOO=1 git push") == [["git", "push"]]
    assert words("(git push -u origin HEAD)") == [["git", "push", "-u", "origin", "HEAD"]]
    assert ["git", "push"] in words("echo $(git push)")
    assert words("bash -c 'git push origin HEAD'") == [["git", "push", "origin", "HEAD"]]
    assert words("if true; then git push; fi") == [["true"], ["git", "push"], []]
    msg = "git commit -m \"$(cat <<'EOF'\nFix x\n\ngit push origin main\nEOF\n)\""
    assert words(msg) == [["cat"], ["git", "commit", "-m", "$(...)"]], words(msg)
    assert words("git log --grep 'a;b|c'") == [["git", "log", "--grep", "a;b|c"]]
    assert words("git push 2>&1 | tail -5") == [["git", "push"], ["tail", "-5"]]
    assert shell_commands("echo x > out.txt 2>/dev/null") == [(["echo", "x"], [(">", "out.txt"), (">", "/dev/null")])]
    assert git_verb(["git", "-C", "/tmp/x", "push", "origin"]) == ("push", ["origin"])
    assert [w for _t, _r, w in located_commands("cd sub && git -C ../x push", "/r")] == ["/r/x"]
    # --- push
    assert push_destinations(["-u", "origin", "HEAD"], "main") == ["main"]
    assert push_destinations(["origin", "HEAD:refs/heads/main"], "kan-1-x") == ["main"]
    assert push_destinations(["origin", "+kan-1-x"], "kan-1-x") == ["kan-1-x"]
    assert push_destinations([], "kan-1-x") == ["kan-1-x"]
    assert push_destinations(["-o", "ci.skip", "origin", "kan-1-x"], "kan-1-x") == ["kan-1-x"]
    assert push_pairs(["origin", "kan-9"], "kan-1") == [("kan-9", "kan-9")]
    assert "f" in option_letters(["-uf", "origin"], takes_value="o")
    assert "f" not in option_letters(["-o", "-f", "origin"], takes_value="o")
    assert "n" in option_letters(["-anm", "msg"], takes_value="mFcCt", takes_attached="Su")
    assert "n" not in option_letters(["-m", "-n"], takes_value="mFcCt", takes_attached="Su")
    assert "n" not in option_letters(["-mn"], takes_value="mFcCt", takes_attached="Su")
    assert push_mode(["origin", "--delete", "kan-1-x"]) == "delete" and push_mode(["-n", "origin"]) == "dry-run"
    assert push_mode(["-u", "origin", "HEAD"]) == "push"
    # --- writes
    assert write_targets(["sed", "-i", "", "s/a/b/", "f.py"], [], "/r") == ["/r/s/a/b", "/r/f.py"]
    assert write_targets(["cp", "a.py", "dir"], [], "/r") == ["/r/dir", "/r/dir/a.py"]
    assert write_targets(["git", "mv", "a", "b"], [], "/r") == ["/r/a", "/r/b"]
    assert write_targets(["cat", "x"], [(">", "y"), (">", "/dev/null")], "/r") == ["/r/y"]
    assert write_targets(["grep", "-rn", "x", "."], [], "/r") == []
    assert classify_write(None, "/r/.git/nexotec-gates/state.json")[0] == "deny"
    # a preserved-file or gate-file "ask" reaches Anto only in an attended mode; elsewhere it is denied (KAN-255)
    for mode in ("default", "acceptEdits", "plan"):
        assert settle_ask({"permission_mode": mode}, "ask", "x") == ("ask", "x")
    for mode in ("auto", "bypassPermissions", "dontAsk", "someFutureMode", None):
        decision, why = settle_ask({"permission_mode": mode} if mode else {}, "ask", "x")
        assert decision == "deny" and why.startswith("x") and why.endswith(PARK_AT_DESK), (mode, why)
        assert "Status Attended Session" in why and "ask Anto in chat" not in why, (mode, why)
    assert settle_ask({"permission_mode": "auto"}, "deny", "y") == ("deny", "y")
    assert settle_ask({"permission_mode": "auto"}, None, "") == (None, "")
    # --- KAN-648: one setup approval per session - asked once, bound to the session id, attended modes only
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-setup-")
    cwd = os.getcwd()
    try:
        git(repo, "init", "-q")
        repo = toplevel(repo)

        def hook_says(fn, data):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                fn(dict(data, cwd=repo))
            said = json.loads(out.getvalue() or "{}").get("hookSpecificOutput") or {}
            return said.get("permissionDecision"), said.get("permissionDecisionReason") or said.get("additionalContext")

        def edit(rel, session="s1", mode="acceptEdits", **extra):
            return hook_says(cmd_pre_edit, dict({"session_id": session, "permission_mode": mode,
                                                 "tool_input": {"file_path": os.path.join(repo, rel)}}, **extra))
        hooks_file, preserved = ".claude/hooks/nexotec_hooks.py", "app/core/auth.py"
        approve = 'scripts/dev/gate approve-setup "KAN-1 changes the gates"'
        # before any approval: setup and preserved files ask in an attended mode, are denied elsewhere
        for rel in (hooks_file, ".claude/settings.json", "scripts/dev/check", ".claude/agents/r.md", preserved):
            assert edit(rel)[0] == "ask", rel
            assert edit(rel, mode="auto")[0] == "deny", rel
        assert edit("app/main.py")[0] is None
        # approve-setup itself: asked in an attended mode; denied unattended, for the reviewer, or without a reason
        bash = {"session_id": "s1", "permission_mode": "default", "tool_name": "Bash", "tool_input": {"command": approve}}
        assert hook_says(cmd_pre_bash, bash)[0] == "ask"
        assert hook_says(cmd_pre_bash, dict(bash, tool_input={"command": "python3 .claude/hooks/nexotec_hooks.py cli "
                                                                         "approve-setup x"}))[0] == "ask"
        for mode in ("auto", "bypassPermissions", "dontAsk", None):
            decision, why = hook_says(cmd_pre_bash, dict(bash, permission_mode=mode))
            assert decision == "deny" and PARK_AT_DESK in why, (mode, why)  # says where the ticket goes (KAN-1019)
        # KAN-1019: the mode the Bash hook last saw is what `gate status` prints; the reviewer's is not recorded
        assert load_state(repo)["permission_mode"]["mode"] == "dontAsk"
        hook_says(cmd_pre_bash, dict(bash, permission_mode="plan", agent_type="reviewer"))
        assert load_state(repo)["permission_mode"]["mode"] == "dontAsk"
        hook_says(cmd_pre_bash, dict(bash, session_id="s9"))
        assert load_state(repo)["permission_mode"]["mode"] == "default"
        assert load_state(repo)["permission_mode"]["session"] == "s9"
        said = preserved_drift_message(repo, [{"path": preserved, "kind": "modified"}], "auto")
        assert PARK_AT_DESK in said and "in chat which file" not in said, said
        assert PARK_AT_DESK not in preserved_drift_message(repo, [{"path": preserved, "kind": "modified"}], "default")
        decision, why = hook_says(cmd_pre_bash, dict(bash, permission_mode="auto", tool_input={
            "command": "scripts/dev/gate approve-preserved " + preserved}))
        assert decision == "deny" and PARK_AT_DESK in why, why
        assert mode_words("acceptEdits") == "`acceptEdits` - attended"
        assert mode_words("auto").startswith("`auto` - not attended") and mode_words(None).startswith("`unknown` - not")
        assert hook_says(cmd_pre_bash, dict(bash, agent_type="reviewer"))[0] == "deny"
        assert hook_says(cmd_pre_bash, dict(bash, tool_input={"command": "scripts/dev/gate approve-setup"}))[0] == "deny"
        # a post-tool event with no request the CLI recorded binds nothing
        hook_says(cmd_post_tool, bash)
        assert not load_state(repo).get("setup_approvals")
        # the CLI records the request; the post-tool hook binds it to the session that ran it
        os.chdir(repo)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert cli(["approve-setup", "KAN-1 changes the gates"]) == 0
            assert cli(["approve-setup"]) == 2
        os.chdir(cwd)
        assert hook_says(cmd_post_tool, dict(bash, permission_mode="auto"))[0] is None  # unattended: not bound
        assert not load_state(repo).get("setup_approvals")

        def request(why="KAN-1 changes the gates"):
            os.chdir(repo)
            with contextlib.redirect_stdout(io.StringIO()):
                cli(["approve-setup", why])
            os.chdir(cwd)
        request("something else")  # the approved command and the recorded request must carry the same reason
        hook_says(cmd_post_tool, bash)
        assert not load_state(repo).get("setup_approvals")
        request()  # an interrupted command binds nothing
        hook_says(cmd_post_tool, dict(bash, tool_response={"interrupted": True}))
        assert not load_state(repo).get("setup_approvals")
        request()
        assert "approved for this session" in hook_says(cmd_post_tool, bash)[1]
        assert [a["session"] for a in load_state(repo)["setup_approvals"]] == ["s1"]
        # the approved session: setup writes allowed, by Edit and through the shell; preserved files still ask
        for rel in (hooks_file, ".claude/settings.json", "scripts/dev/check", ".claude/agents/r.md"):
            decision, why = edit(rel)
            assert decision == "allow" and "KAN-648" in why, (rel, decision)
            assert edit(rel, mode="default")[0] == "allow"
            assert edit(rel, mode="plan")[0] == "ask"  # plan mode edits nothing unprompted, the setup included
        assert hook_says(cmd_pre_bash, dict(bash, tool_input={"command": "sed -i s/a/b/ scripts/dev/check"}))[0] is None
        assert edit(preserved)[0] == "ask"
        assert hook_says(cmd_pre_bash, dict(bash, tool_input={"command": "sed -i s/a/b/ " + preserved}))[0] == "ask"
        # ...another session, an unattended mode and the reviewer are refused as before
        assert edit(hooks_file, session="s2")[0] == "ask" and edit(hooks_file, session=None)[0] == "ask"
        for mode in ("auto", "bypassPermissions", "dontAsk", None):
            assert edit(hooks_file, mode=mode)[0] == "deny", mode
        assert edit(hooks_file, agent_type="reviewer")[0] == "deny"
        # a stale request (older than SETUP_REQUEST_TTL) is never bound
        update_state(repo, lambda st: st.__setitem__("setup_request", {"why": "KAN-1 changes the gates",
                                                                        "at": "2026-01-01T00:00:00+00:00"}))
        assert bind_setup_approval(repo, "s3", "KAN-1 changes the gates") is False
        # a broken state file never turns into an unprompted write: the hook still asks (attended) or denies
        with open(state_path(repo)) as fh:
            kept_state = fh.read()
        for broken in ("[]", '{"setup_approvals": {"s1": 1}}', '{"setup_approvals": "s1"}'):
            with open(state_path(repo), "w") as fh:
                fh.write(broken)
            assert edit(hooks_file)[0] == "ask" and edit(hooks_file, mode="auto")[0] == "deny", broken
            assert hook_says(cmd_pre_bash, dict(bash, tool_input={"command": "rm scripts/dev/check"}))[0] == "ask"
        with open(state_path(repo), "w") as fh:
            fh.write(kept_state)
        assert setup_approval([], "s1") is None and setup_approval({"setup_approvals": "s1"}, "s1") is None
        gates = os.path.dirname(state_path(repo))  # the lookup itself raising (no gate-state folder possible)
        os.rename(gates, gates + ".kept")
        with open(gates, "w") as fh:
            fh.write("not a folder")
        try:
            assert edit(hooks_file)[0] == "ask" and edit(hooks_file, mode="auto")[0] == "deny"
        finally:
            os.remove(gates)
            os.rename(gates + ".kept", gates)
        assert edit(hooks_file)[0] == "allow"
        # a resumed session keeps its approval; a new session's start drops every other session's
        start_setup_approvals(repo, {"source": "resume", "session_id": "s1"})
        assert edit(hooks_file)[0] == "allow"
        start_setup_approvals(repo, {"source": "startup", "session_id": "s2"})
        assert edit(hooks_file)[0] == "ask"
        update_state(repo, lambda st: st.__setitem__("setup_approvals", [{"session": "s1", "why": "w", "at": "t"}]))
        end_setup_approvals(repo, keep_session="s1")
        assert edit(hooks_file)[0] == "allow"
        cmd_session_end({"cwd": repo, "session_id": "s1"})
        assert edit(hooks_file)[0] == "ask"
    finally:
        os.chdir(cwd)
        shutil.rmtree(repo, ignore_errors=True)
    # ...and settings.json leaves the decision to the hook: no `ask` rule for the setup paths, one for approve-setup,
    # and the SessionEnd hook that ends the approval
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings.json")) as fh:
        configured = json.load(fh)
    asks = (configured.get("permissions") or {}).get("ask") or []
    assert not [a for a in asks if a.startswith(("Edit(/.claude/", "Edit(/scripts/dev"))], asks
    assert "Bash(scripts/dev/gate approve-setup*)" in asks and "Bash(git push*)" in asks
    assert "Edit(/app/core/auth.py)" in asks
    assert any("session-end" in h.get("command", "") for entry in configured["hooks"].get("SessionEnd") or []
               for h in entry.get("hooks") or [])
    # --- gate CLI and hand-over
    assert gate_cli_command(["python3", ".claude/hooks/nexotec_hooks.py", "cli", "stamp-checks"]) == "stamp-checks"
    assert gate_cli_command(["scripts/dev/gate", "waive", "ci", "x"]) == "waive"
    assert gate_cli_command(["scripts/dev/check", "--full"]) is None
    assert handover_open({"events": [{"kind": "handover-open"}, {"kind": "handover-complete"}]}) is None
    assert handover_open({"events": [{"kind": "handover-complete"}, {"kind": "handover-open", "at": "t"}]})
    # --- reviewer
    assert reviewer_problem(["ruff", "check", "--fix", "app"], [], "/r", "/r")
    assert reviewer_problem(["ruff", "check", "app"], [], "/r", "/r") is None
    assert reviewer_problem(["git", "diff", "origin/main..HEAD"], [], "/r", "/r") is None
    assert reviewer_problem(["git", "commit", "-m", "x"], [], "/r", "/r")
    assert reviewer_problem(["git", "patch-id", "--verbatim"], [], "/r", "/r") is None  # KAN-704: reads stdin
    assert reviewer_problem(["npx", "vitest", "run", "-u"], [], "/r", "/r")
    # KAN-896: the hooks' own selftest writes only temporary repositories, and git's version and help
    # read nothing of the checkout - the reviewer repeats them as written, not on a scratch copy
    assert reviewer_problem(["python3", ".claude/hooks/nexotec_hooks.py", "cli", "selftest"], [], "/r", "/r") is None
    assert reviewer_problem(["scripts/dev/gate", "selftest"], [], "/r", "/r") is None
    assert reviewer_problem(["scripts/dev/gate", "start", "KAN-1", "u"], [], "/r", "/r")
    assert reviewer_problem(["python3", ".claude/hooks/nexotec_hooks.py", "cli", "approve-setup", "x"], [], "/r", "/r")
    assert reviewer_problem(["git", "--version"], [], "/r", "/r") is None
    assert reviewer_problem(["git", "version"], [], "/r", "/r") is None
    assert reviewer_problem(["git", "help", "log"], [], "/r", "/r") is None
    assert reviewer_problem(["git", "--help"], [], "/r", "/r") is None
    assert reviewer_problem(["git", "--exec-path=/tmp", "commit"], [], "/r", "/r")
    assert reviewer_problem(["git"], [], "/r", "/r")
    # the verdict in the last message, or in a hand-back tool call when the message is a "Done"
    report = "Findings: none.\nREVIEWED: 0123abc\nVERDICT: PASS"
    assert subagent_report({"last_assistant_message": report}) == report
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
        fh.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "SubagentHandback", "input": {"message": report}}]}}) + "\n")
        fh.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "Done."}]}}) + "\n")
    try:
        got = subagent_report({"last_assistant_message": "Done.", "agent_transcript_path": fh.name})
        assert REVIEW_VERDICT.findall(got) == ["PASS"] and REVIEWED_COMMIT.findall(got) == ["0123abc"], got
        assert subagent_report({"last_assistant_message": "Done.", "agent_transcript_path": fh.name + ".gone"}) \
            == "Done."
    finally:
        os.unlink(fh.name)
    # --- GitHub over REST (KAN-155): recorded response shapes, no network
    head_sha = "6266cfb0bfc512858711c07847fe192c8e8fdb22"
    pull_open = {"number": 7, "state": "open", "merged_at": None, "html_url": "https://github.com/o/r/pull/7",
                 "head": {"sha": head_sha}}
    pull_old = {"number": 3, "state": "closed", "merged_at": None, "head": {"sha": "0" * 40}}
    pull_merged = {"number": 9, "state": "closed", "merged_at": "2026-10-06T05:51:51Z", "head": {"sha": head_sha}}
    assert pick_pull([pull_old, pull_open]) is pull_open and pick_pull([pull_old, pull_merged]) is pull_merged
    assert pick_pull([pull_merged, pull_open]) is pull_open  # the open PR wins over a newer closed one
    assert pick_pull([]) is None
    green = [{"name": "pytest", "status": "completed", "conclusion": "success"},
             {"name": "docs", "status": "completed", "conclusion": "skipped"}]
    pr = pr_from_rest(pull_open, green, [])
    assert pr["headRefOid"] == head_sha and pr["state"] == "OPEN" and pr["number"] == 7
    assert ci_problem(pr, head_sha) is None
    assert "not your local HEAD" in ci_problem(pr, "f" * 40)
    # KAN-619: the hand-over waits for nothing GitHub has not decided yet - only a failure blocks
    assert ci_problem(pr_from_rest(pull_open, [], []), head_sha) is None  # a draft: nothing reported
    pending = green + [{"name": "mypy", "status": "in_progress", "conclusion": None}]
    assert ci_problem(pr_from_rest(pull_open, pending, []), head_sha) is None
    assert ci_state(pr_from_rest(pull_open, pending, [])) == (["mypy"], [])
    assert "is closed" in ci_problem(pr_from_rest(pull_old, green, []), "0" * 40)
    failed = green + [{"name": "ruff", "status": "completed", "conclusion": "failure"}]
    assert "CI failed: ruff" in ci_problem(pr_from_rest(pull_open, failed, []), head_sha)
    status_pending = [{"context": "deploy/preview", "state": "pending"}]
    assert ci_problem(pr_from_rest(pull_open, green, status_pending), head_sha) is None
    status_error = [{"context": "deploy/preview", "state": "error"}]
    assert "CI failed: deploy/preview" in ci_problem(pr_from_rest(pull_open, green, status_error), head_sha)
    assert pr_from_rest(pull_merged, green, [])["state"] == "MERGED"
    # a required check that never reported counts as pending (GraphQL's EXPECTED) - it no longer holds the gate
    assert ci_state(pr_from_rest(pull_open, green, [], ["pytest", "mypy"]))[0] == ["mypy"]
    assert ci_problem(pr_from_rest(pull_open, green, [], ["pytest", "mypy"]), head_sha) is None
    # KAN-116: Anto pressed «Update branch» (a merge of main on top of the session's HEAD), then merged
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-update-branch-")
    try:
        git(repo, "init", "-q", "-b", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
            git(repo, "config", key, value)

        def commit_on(branch, name, *merge):
            git(repo, "switch", "-q", branch)
            if merge:
                git(repo, "merge", "-q", "--no-ff", "--no-edit", *merge)
            else:
                with open(os.path.join(repo, name), "w") as fh:
                    fh.write(name + "\n")
                git(repo, "add", "-A")
                git(repo, "commit", "-q", "-m", name)
            return head_commit(repo)

        commit_on("main", "m0")
        git(repo, "branch", "kan-1")
        git(repo, "branch", "side")
        mine = commit_on("kan-1", "t1")                      # the session's verified, pushed HEAD
        side = commit_on("side", "s1")                       # a branch that is not main
        commit_on("main", "m1")
        update = commit_on("kan-1", None, "main")            # GitHub's «Update branch»
        git(repo, "switch", "-q", "main")
        git(repo, "merge", "-q", "--squash", "kan-1")
        git(repo, "commit", "-q", "-m", "squash")            # the PR merged (squash)
        before = head_commit(repo) + "^1"

        def on_main(sha):
            return git(repo, "merge-base", "--is-ancestor", sha, before)[0] == 0

        def rest(*shas):
            return [{"sha": s, "parents": [{"sha": p} for p in git(repo, "rev-list", "--parents", "-n", "1", s)[1]
                                           .split()[1:]]} for s in shas]

        def clean_merge(sha, first, second):  # the production check itself (handover_check uses it so)
            return merge_is_gits_own(repo, sha, first, second)

        def merged_at(sha, runs=green):
            return pr_from_rest(dict(pull_merged, head={"sha": sha}, merge_commit_sha="f" * 40), runs, [])

        def judged(pr, local, commits, main=on_main):
            return ci_problem(pr, local, commits, main, clean_merge)
        assert judged(merged_at(update), mine, rest(mine, update)) is None, "update-branch + merge"
        assert "not green" in judged(merged_at(update, pending), mine, rest(mine, update))
        assert "not only clean merges of main" in judged(merged_at(update), mine, rest(mine, update), None)
        # a real unpushed local commit: the PR's head does not lead to it - blocked
        unpushed = commit_on("kan-1", "t2")
        assert "not only clean merges of main" in judged(merged_at(update), unpushed, rest(mine, update))
        # a commit that is not main's on top of the update merge - blocked, wherever the list puts it: the walk
        # starts at the PR's head, not at the list's last entry
        on_top = commit_on("kan-1", "x")
        for listed in (rest(mine, update, unpushed, on_top), rest(on_top, unpushed, mine, update)):
            assert "not only clean merges of main" in judged(merged_at(on_top), mine, listed)
        # an «Update branch» merge edited by hand (its tree is not git's own result) - blocked
        git(repo, "reset", "-q", "--hard", mine)
        git(repo, "merge", "-q", "--no-ff", "--no-commit", update + "^2")
        with open(os.path.join(repo, "slipped.py"), "w") as fh:
            fh.write("unreviewed\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "--no-edit")
        edited = head_commit(repo)
        assert on_main(update + "^2") and not clean_merge(edited, mine, update + "^2")
        assert "not only clean merges of main" in judged(merged_at(edited), mine, rest(mine, edited))
        # a merge of a branch other than main - blocked; and an open PR never takes this path
        git(repo, "reset", "-q", "--hard", update)
        side_merge = commit_on("kan-1", None, "side")
        assert not on_main(side)
        assert "not only clean merges of main" in judged(merged_at(side_merge), mine, rest(mine, update, side_merge))
        assert "push the latest commit" in judged(dict(merged_at(update), state="OPEN"), mine, rest(mine, update))
    finally:
        shutil.rmtree(repo, ignore_errors=True)
    # close (KAN-619): green merged work and a green nightly close; a red check or a red nightly refuses Done
    merged_green = pr_from_rest(pull_merged, green, [])
    nightly_green = {"conclusion": "success", "head_sha": "a" * 40, "html_url": "https://x/runs/1"}
    nightly_red = {"conclusion": "failure", "head_sha": "a" * 40, "html_url": "https://x/runs/2"}
    assert close_ci_problem(merged_green, nightly_green) is None
    assert close_ci_problem(merged_green, None) is None
    red = close_ci_problem(pr_from_rest(pull_merged, failed, []), nightly_green)
    assert red and "ruff" in red and "not Done" in red and "Bug ticket" in red
    assert "nightly run of aaaaaaaaaa" in close_ci_problem(merged_green, nightly_red)
    assert close_ci_problem(pr_from_rest(pull_merged, pending, []), nightly_green) is None  # still running: not red
    assert close_ci_problem(merged_green, dict(nightly_green, conclusion="cancelled")) is None  # no verdict
    assert "cancelled" in close_ci_note(merged_green, dict(nightly_green, conclusion="cancelled"), None)
    early = dict(nightly_green, created_at="2026-10-06T02:17:00Z")
    assert "started before the merge" in close_ci_note(merged_green, early, "2026-10-06T05:51:51Z")
    assert close_ci_note(merged_green, dict(early, created_at="2026-10-07T02:17:00Z"), "2026-10-06T05:51:51Z") == ""
    # KAN-886: a red nightly that started before the merge does not hold the close (the note says so);
    # one that started after it, or a red check of the merged PR, still refuses
    merged_at = "2026-10-06T05:51:51Z"
    red_before = dict(nightly_red, created_at="2026-10-06T02:17:00Z")
    assert close_ci_problem(merged_green, red_before, merged_at) is None
    assert "started before the merge" in close_ci_note(merged_green, red_before, merged_at)
    assert "nightly run" in close_ci_problem(merged_green, dict(nightly_red, created_at="2026-10-07T02:17:00Z"),
                                             merged_at)
    assert "ruff" in close_ci_problem(pr_from_rest(pull_merged, failed, []), red_before, merged_at)
    assert close_ci_problem(merged_green, red_before) is not None  # merge time unknown: judged as before
    # KAN-626: a merge with a required check not green is put on the ticket as an admin override
    required = ["nexotec/check", "pr-light"]
    light_ok = [{"name": "pr-light", "status": "completed", "conclusion": "success"}]
    check_ok = [{"context": "nexotec/check", "state": "success"}]
    assert override_notes(light_ok, check_ok, required) == []
    assert override_notes(light_ok, check_ok, []) == []  # unprotected: nothing is required
    assert override_notes([{"name": "pr-light", "status": "completed", "conclusion": "failure"}], check_ok, required) \
        == ["merged by admin override, pr-light was failure"]
    assert override_notes([{"name": "pr-light", "status": "in_progress", "conclusion": None}], [], required) == \
        ["merged by admin override, nexotec/check was not reported", "merged by admin override, pr-light was in_progress"]
    # newest first: a later success over an earlier error is green, a later error over a success is not
    assert override_notes(light_ok, [check_ok[0], {"context": "nexotec/check", "state": "error"}], required) == []
    assert override_notes(light_ok, [{"context": "nexotec/check", "state": "error"}, check_ok[0]], required) == \
        ["merged by admin override, nexotec/check was error"]
    # --- KAN-618: generated files are never printed whole; grep and a bounded range still work
    gen = "frontend/apps/dms/src/api/schema.d.ts"

    def read_problem(command, where="/r"):
        return [whole_read_problem(w, r, where, "/r") for w, r in shell_commands(command)]
    for refused in ("cat " + gen, "less " + gen, "head -n 500 " + gen, "head -500 " + gen, "head --lines=300 " + gen,
                    "tail -n +1 " + gen, "sed -n '1,$p' " + gen, "sed -n p " + gen, "sed 's/a/b/' " + gen,
                    "sed -n '1~1p' " + gen, "sed -n '$!p' " + gen,
                    "sed -n '1,400p' " + gen, "cat < " + gen, "head -c 99999 " + gen, "cat frontend/package-lock.json",
                    "cat ../api/schema.d.ts"):
        where = "/r/frontend/apps/dms/src/x" if refused.startswith("cat ../") else "/r"
        found = [p for p in read_problem(refused, where) if p]
        assert found and "scripts/dev/api-type" in found[0] and "grep -n" in found[0], refused
    for allowed in ("grep -n CustomerRead " + gen, "head -n 50 " + gen, "head " + gen, "sed -n '6600,6700p' " + gen,
                    "sed -n '/CustomerRead: {/p' " + gen, "tail -n 20 " + gen, "wc -l " + gen, "cat README.md",
                    "grep -c x frontend/package-lock.json", "sed -i 's/a/b/' other.txt"):
        assert not any(read_problem(allowed)), allowed
    # the Read tool: a whole read is refused, a bounded one (offset + limit <= 200) is not; other files untouched
    assert "scripts/dev/api-type" in whole_read_tool_problem("/r", {"file_path": "/r/" + gen})
    assert whole_read_tool_problem("/r", {"file_path": "/r/" + gen, "limit": 500})
    assert whole_read_tool_problem("/r", {"file_path": "/r/frontend/package-lock.json"})
    assert whole_read_tool_problem("/r", {"file_path": "/r/" + gen, "offset": 6600, "limit": 120}) is None
    assert whole_read_tool_problem("/r", {"file_path": "/r/frontend/apps/dms/src/api/types.ts"}) is None
    newest_first = [{"context": "deploy", "state": "success"}, {"context": "deploy", "state": "pending"}]
    assert latest_statuses(newest_first) == newest_first[:1]
    real_run = subprocess.run
    try:
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a[0], 1, "", (
            "HTTP 403: GitHub GraphQL is not available from Claude Code sessions\n"))
        data, problem = gh_api("/", "repos/{owner}/{repo}/pulls?head=x")
        assert data is None and problem == ("GitHub refused `gh api repos/{owner}/{repo}/pulls`: HTTP 403: GitHub "
                                            "GraphQL is not available from Claude Code sessions"), problem
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a[0], 0, json.dumps([pull_merged]), "")
        assert branch_pull("/", "kan-1-x") == (pull_merged, None)
        # KAN-1052: `close` reads the active ticket's PR. KAN-917 closed from KAN-1044's branch read #514.
        pr_514 = {"number": 514, "title": "KAN-1044: drift audit", "head": {"ref": "kan-1044-drift-audit"},
                  "state": "open", "merged_at": None}
        pr_460 = {"number": 460, "title": "KAN-917 PR-2: the thing", "head": {"ref": "claude/x"},
                  "state": "closed", "merged_at": "2026-12-06T10:00:00Z"}
        pr_461 = {"number": 461, "title": "KAN-9170: another", "head": {"ref": "kan-91-y"}, "state": "open",
                  "merged_at": None}

        def answers(*a, **k):
            path = a[0][2]
            body = [pr_514] if "head=" in path else [pr_514, pr_461, pr_460]
            return subprocess.CompletedProcess(a[0], 0, json.dumps(body), "")
        subprocess.run = answers
        real_which, shutil.which = shutil.which, lambda name: "/usr/bin/" + name
        try:
            assert ticket_pull("/", "KAN-917", "kan-1044-drift-audit") == (pr_460, None)
            assert ticket_pull("/", "KAN-1044", "kan-1044-drift-audit") == (pr_514, None)
            assert ticket_pull("/", None, "kan-1044-drift-audit") == (pr_514, None)  # no active ticket: the branch's
            # a PR named with --pr that is older than the last 100 is fetched by its number
            pr_88 = {"number": 88, "title": "KAN-917: the first part", "head": {"ref": "kan-917-a"},
                     "state": "closed", "merged_at": "2026-10-01T10:00:00Z"}
            asked = []

            def older(*a, **k):
                path = a[0][2]
                asked.append(path)
                body = pr_88 if path.endswith("/pulls/88") else ([pr_514] if "head=" in path else [pr_514, pr_460])
                return subprocess.CompletedProcess(a[0], 0, json.dumps(body), "")
            subprocess.run = older
            assert ticket_pull("/", "KAN-917", "kan-1044-drift-audit", 88) == (pr_88, None)
            assert any(path.endswith("/pulls/88") for path in asked), asked
        finally:
            shutil.which = real_which
        assert names_ticket(pr_461, "KAN-9170") and not names_ticket(pr_461, "KAN-917")
        assert names_ticket(pr_461, "KAN-91") and names_ticket(pr_514, "kan-1044")
        assert pick_ticket_pull("KAN-917", pr_514, [pr_460, dict(pr_460, number=470, merged_at=None,
                                                                 state="open")])[0] is None
        assert "#470 (open), #460 (merged)" in pick_ticket_pull("KAN-917", pr_514, [pr_460, dict(
            pr_460, number=470, merged_at=None, state="open")])[1]
        assert pick_ticket_pull("KAN-917", pr_514, [pr_460, dict(pr_460, number=470)], number=460) == (pr_460, None)
        assert "does not name KAN-917" in pick_ticket_pull("KAN-917", pr_514, [pr_460], number=514)[1]
        assert "gate close --pr" in pick_ticket_pull("KAN-5", pr_514, [pr_460])[1]
        assert "does not exist" in pick_ticket_pull("KAN-917", None, [pr_460], number=999)[1]
        pages = iter([json.dumps({"check_runs": green * 50}), json.dumps({"check_runs": green[:1]})])
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a[0], 0, next(pages), "")
        runs, problem = gh_api_pages("/", "repos/{owner}/{repo}/commits/x/check-runs", key="check_runs")
        assert problem is None and len(runs) == 101
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a[0], 0, json.dumps({"check_runs": green * 50}), "")
        runs, problem = gh_api_pages("/", "repos/{owner}/{repo}/commits/x/check-runs", key="check_runs")
        assert runs is None and "more than 1000" in problem  # never a silently shortened list
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a[0], 1, "", "gh: Branch not found (HTTP 404)\n")
        assert gh_api("/", "repos/{owner}/{repo}/branches/x/protection", missing_ok=True) == (None, None)
        assert gh_api("/", "repos/{owner}/{repo}/branches/x/protection")[1].endswith("(HTTP 404)")
        assert required_checks("/", "main") == ([], None)  # KAN-626: an unprotected branch requires nothing
        subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a[0], 0, json.dumps(
            {"strict": True, "contexts": ["nexotec/check", "pr-light"],
             "checks": [{"context": "nexotec/check", "app_id": None}, {"context": "pr-light", "app_id": 15368}]}), "")
        assert required_checks("/", "main") == (["nexotec/check", "pr-light"], None)
    finally:
        subprocess.run = real_run
    # --- KAN-625: the check result as a commit status, only ever for the tree that passed
    tree_a, tree_b = "a" * 40, "b" * 40
    passed = {"tree": tree_a, "result": "pass", "lanes": ["frontend"], "not_run": ["backend", "migrations"],
              "counts": "dms vitest 1890 passed", "at": "t"}
    status = check_status_payload(passed, tree_a)
    assert status == {"state": "success", "context": "nexotec/check",
                      "description": "frontend only · tree aaaaaaaaaaaa · dms vitest 1890 passed"}, status
    assert check_status_payload(passed, tree_b) is None  # another tree: nothing to post
    assert check_status_payload(dict(passed, result="fail"), tree_a) is None
    assert check_status_payload({}, tree_a) is None and check_status_payload(None, tree_a) is None
    assert check_status_payload(passed, None) is None and check_status_payload(passed, "") is None
    full = check_status_payload(dict(passed, lanes=["config", "backend"], not_run=[], counts="pytest 4213 passed"),
                                tree_a)
    assert full["description"] == "all lanes · tree aaaaaaaaaaaa · pytest 4213 passed", full
    legacy = {k: v for k, v in passed.items() if k not in ("not_run", "counts")}
    assert check_status_payload(legacy, tree_a)["description"] == \
        "frontend · tree aaaaaaaaaaaa · no test counts recorded"  # never "all lanes" on a record that cannot say
    assert check_status_payload(dict(passed, lanes=[]), tree_a)["description"].startswith("no lane covers")
    assert len(check_status_payload(dict(passed, counts="x" * 300), tree_a)["description"]) == CHECK_STATUS_MAX
    # KAN-1075: a backend lane that ran a selection says so, ahead of the counts the cut may take
    picked = check_status_payload(dict(passed, lanes=["backend"], not_run=["frontend"], counts="pytest 812 passed",
                                       selection="selected 92 test modules, 7013 known tests left out (map 1a2b3c4d)"),
                                  tree_a)
    assert picked["description"] == ("backend only · selected 92 test modules · tree aaaaaaaaaaaa · "
                                     "pytest 812 passed"), picked
    long_pick = check_status_payload(dict(passed, lanes=["backend"], not_run=["frontend"], counts="pytest 812 passed",
                                          selection="whole suite (" + "x" * 200 + ")"), tree_a)["description"]
    assert long_pick == "backend only · whole backend suite · tree aaaaaaaaaaaa · pytest 812 passed", long_pick
    five = check_status_payload(dict(passed, lanes=["api-types", "config", "migrations", "backend", "frontend"],
                                     not_run=["deploy"], counts="api-types ok, ui-kit vitest 363 passed, "
                                     "dms vitest 3003 passed, pytest 3686 passed, alembic heads 13",
                                     selection="selected 323 test modules, 455 known tests left out (map cdcfcf46)"),
                                tree_a)["description"]
    assert len(five) == CHECK_STATUS_MAX and " only · selected 323 test modules · tree " in five, five
    assert selection_tag("none") == "" and selection_tag("") == "" and selection_tag(None) == ""
    # the status is not typed: a write naming the context is refused, a read or a search is not
    for typed in ("gh api -X POST repos/o/r/statuses/abc -f state=success -f context=nexotec/check",
                  "gh api repos/o/r/statuses/abc --method POST --field context=nexotec/check",
                  "curl -d '{\"context\": \"nexotec/check\"}' https://api.github.com/repos/o/r/statuses/abc",
                  # the forms the first guard missed: an attached field, a file, a variable, a check run
                  "gh api repos/o/r/statuses/abc -fcontext=nexotec/check -fstate=success",
                  "gh api repos/{owner}/{repo}/statuses/abc --input status.json",
                  "curl --data @status.json https://api.github.com/repos/o/r/statuses/abc",
                  "gh api /repos/o/r/statuses/$SHA -f context=$C -f state=success",
                  "gh api repos/o/r/check-runs -f name=nexotec/check -f head_sha=abc",
                  "python3 -c 'post(\"nexotec/check\")'"):
        assert any(types_check_status(w) for w in words(typed)), typed
    for harmless in ("gh api repos/o/r/commits/abc/statuses --jq '.[] | select(.context==\"nexotec/check\")'",
                     "gh api repos/o/r/commits/abc/check-runs", "gh api repos/o/r/commits/abc/status",
                     "grep -rn nexotec/check .claude", "git commit -m 'post nexotec/check from the hook'",
                     "gh api -X POST repos/{owner}/{repo}/pulls -f title=x -f body='nexotec/check was refused'",
                     "gh api -X POST repos/o/r/pulls -f title=x"):
        assert not any(types_check_status(w) for w in words(harmless)), harmless
    # posting end to end in a throwaway repository, `gh` and git's commit lookup stubbed: the POST
    # goes to the pushed commit with the recorded description; a commit of another tree, and a
    # refusal, post nothing more and are recorded in GitHub's own words
    real_run, real_git, real_load, real_append = subprocess.run, globals()["git"], globals()["load_state"], \
        globals()["append_event"]
    calls, recorded = [], []
    try:
        def stub_git(*a):
            if a[0] == "log":  # KAN-696: "marked" is an evidence commit on a tree with a recorded pass
                return "x\n\n{} 1\nTree: {}".format(EVIDENCE_MARKER, "f" * 40) if a[-1] == "d" * 40 else "plain"
            if a[-1].endswith("^{commit}"):
                return "d" * 40 if a[-1].startswith("marked") else "c" * 40
            return tree_a if a[-1].startswith(("good", "marked")) else tree_b
        globals()["git"] = lambda root, *a, **k: (0, stub_git(*a))
        globals()["load_state"] = lambda root: {"checks": passed}
        globals()["append_event"] = lambda root, kind, **f: recorded.append(dict(f, kind=kind))
        subprocess.run = lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "{}", "")
        assert post_check_status("/", "good")["result"] == "posted"
        assert calls == [["gh", "api", "repos/{owner}/{repo}/statuses/" + "c" * 40, "-X", "POST",
                          "-f", "context=nexotec/check",
                          "-f", "description=frontend only · tree aaaaaaaaaaaa · dms vitest 1890 passed",
                          "-f", "state=success"]], calls
        assert post_check_status("/", "other")["result"] == "no-evidence" and len(calls) == 1  # no POST at all
        # KAN-696: a marked commit is the workflow's to judge - no POST, even with a pass for its tree
        marked = post_check_status("/", "marked")
        assert marked["result"] == "skipped-evidence-commit" and len(calls) == 1, (marked, calls)
        assert "pr-light's evidence step" in check_status_note(marked)
        assert "check-evidence" not in check_status_note(marked)  # KAN-909: that workflow is gone
        assert status_write_refused({"events": [{"kind": "check-status", "result": "refused",
                                                 "detail": "x (HTTP 403)", "at": "1"}, dict(marked, at="2")]})
        recorded.pop()
        refusal = "gh: Write access to this GitHub API path is not permitted through this proxy. (HTTP 403)\n"
        subprocess.run = lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 1, "", refusal)
        refused = post_check_status("/", "good")
        assert refused["result"] == "refused" and refused["detail"].endswith("through this proxy. (HTTP 403)")
        assert "NOT posted" in check_status_note(refused) and check_status_note(recorded[0]) == ""
        assert [e["result"] for e in recorded] == ["posted", "no-evidence", "refused"]
        # the hand-over retries only what may still pass: not a posted one, not an HTTP refusal
        before = len(calls)
        ensure_check_status("/", {"events": [dict(recorded[2], commit="c" * 40)]}, [{"head": "c" * 40}])
        ensure_check_status("/", {"events": [dict(recorded[0], commit="c" * 40)]}, [{"head": "c" * 40}])
        assert len(calls) == before
        ensure_check_status("/", {"events": []}, [{"head": "good"}])
        assert len(calls) == before + 1
    finally:
        subprocess.run = real_run
        globals().update(git=real_git, load_state=real_load, append_event=real_append)
    # --- KAN-620: a re-review stands only on a reviewed ancestor and a small, plain range
    assert REREVIEW_OF.findall("RE-REVIEW OF: 0123abc\nREVIEWED: 4567def\nVERDICT: PASS") == ["0123abc"]
    assert REREVIEW_OF.findall("REVIEWED: 4567def\nVERDICT: PASS") == []
    assert REREVIEW_OF.findall("**RE-REVIEW OF:** `0123abc`\nREVIEWED: 4567def") == ["0123abc"]
    # prose is not the marker: a full review that mentions an earlier one stays a full review
    assert REREVIEW_OF.findall("This is not a re-review of 0123abc.\nA full review, no RE-REVIEW OF: 0123abc line.") == []
    assert rereview_full_reason(["3\t1\tapp/sales/services/offer.py", "10\t0\ttests/test_x.py"]) is None
    assert "preserved file" in rereview_full_reason(["1\t0\tapp/core/tenancy.py"])
    assert "preserved file" in rereview_full_reason(["1\t0\tapp/core/outbox_worker.py"])
    assert "migration" in rereview_full_reason(["1\t0\talembic/versions/platform/abc_x.py"])
    assert "public door" in rereview_full_reason(["1\t0\tapp/sales/public.py"])
    assert rereview_full_reason(["1\t0\tfrontend/public.py"]) is None
    assert "binary" in rereview_full_reason(["-\t-\tdocs/x.png"])
    assert "151 lines" in rereview_full_reason(["100\t51\tapp/x.py"])
    assert rereview_full_reason(["100\t50\tapp/x.py"]) is None
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-")
    try:
        ident = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]

        def commit_file(name, text):
            with open(os.path.join(repo, name), "w") as fh:
                fh.write(text)
            git(repo, "add", "-A")
            git(repo, *(ident + ["commit", "-q", "-m", name]))
            return git(repo, "rev-parse", "HEAD")[1]
        git(repo, "init", "-q")
        first = commit_file("a.py", "a\n")
        second = commit_file("b.py", "b\n")
        git(repo, "checkout", "-q", "-b", "side", first)
        side = commit_file("c.py", "c\n")
        git(repo, "checkout", "-q", "-")
        reviewed = {"events": [{"kind": "review", "commit": first, "verdict": "FINDINGS"}]}
        assert rereview_refusal(repo, reviewed, first, second) is None
        assert "no review" in rereview_refusal(repo, {"events": []}, first, second)
        refused_base = {"events": [{"kind": "review", "commit": first, "verdict": "REREVIEW-REFUSED"}]}
        assert "no review" in rereview_refusal(repo, refused_base, first, second)
        assert "not an ancestor" in rereview_refusal(repo, {"events": [{"kind": "review", "commit": side,
                                                                        "verdict": "PASS"}]}, side, second)
        assert "not a commit" in rereview_refusal(repo, reviewed, "f" * 40, second)
        # KAN-973: `<sha>^` is named by the commit it resolves to, in full - not the argument cut short
        rc, text = review_scope(repo, reviewed, second + "^", second)
        assert rc == 0 and "RE-REVIEW OF: {}`".format(first) in text and second[:10] not in text, text
        assert review_scope(repo, {"events": []}, first, second)[0] == 1
        assert first in rereview_refusal(repo, {"events": []}, first, second)  # the refusals name it in full too
        # KAN-1095: a push to a branch whose open PR has auto-merge on is refused; a failed lookup is a note
        real_pull, real_which = globals()["branch_pull"], shutil.which
        try:
            git(repo, "remote", "add", "origin", "https://github.com/acme/demo.git")
            shutil.which = lambda name, *a, **k: "/usr/bin/" + name
            globals()["branch_pull"] = lambda root, b: ({"number": 9, "state": "open", "auto_merge": {"x": 1}}, None)
            refusal, note = armed_pull_problem(repo, "work")
            assert note is None and "automerge disarm 9" in refusal, refusal
            globals()["branch_pull"] = lambda root, b: ({"number": 9, "state": "open", "auto_merge": None}, None)
            assert armed_pull_problem(repo, "work") == (None, None)
            globals()["branch_pull"] = lambda root, b: (None, "GitHub refused it")
            refusal, note = armed_pull_problem(repo, "work")
            assert refusal is None and "GitHub refused it" in note, note
            git(repo, "remote", "remove", "origin")
            globals()["branch_pull"] = lambda root, b: (_ for _ in ()).throw(AssertionError("asked without GitHub"))
            assert armed_pull_problem(repo, "work") == (None, None)
        finally:
            globals()["branch_pull"], shutil.which = real_pull, real_which
        big = commit_file("d.py", "x\n" * 151)
        assert "needs a full review" in rereview_refusal(repo, reviewed, first, big)
        # the SubagentStop handler: a valid re-review PASS is recorded for the new commit; one on
        # an unreviewed or foreign base is recorded as refused, never as PASS
        update_state(repo, lambda st: st.update(reviewed))

        def stop(report):
            cmd_subagent_stop({"cwd": repo, "agent_type": "reviewer", "last_assistant_message": report})
            return events(load_state(repo), "review")[-1]
        ok = stop("RE-REVIEW OF: {}\nREVIEWED: {}\nVERDICT: PASS".format(first, second))
        assert (ok["verdict"], ok["mode"], ok["commit"]) == ("PASS", "re-review", second), ok
        bad = stop("RE-REVIEW OF: {}\nREVIEWED: {}\nVERDICT: PASS".format(side, second))
        assert bad["verdict"] == "REREVIEW-REFUSED" and "not an ancestor" in bad["reason"], bad
        too_big = stop("RE-REVIEW OF: {}\nREVIEWED: {}\nVERDICT: PASS".format(first, big))
        assert too_big["verdict"] == "REREVIEW-REFUSED" and "full review" in too_big["reason"], too_big
        plain = stop("REVIEWED: {}\nVERDICT: PASS".format(big))
        assert (plain["verdict"], plain["mode"]) == ("PASS", "full"), plain
    finally:
        shutil.rmtree(repo, ignore_errors=True)
    assert reviewer_problem(["scripts/dev/gate", "review-scope", "0123abc"], [], "/r", "/r") is None
    assert reviewer_problem(["scripts/dev/gate", "waive", "ci", "x"], [], "/r", "/r")
    # --- Notion
    assert notion_id("https://app.notion.com/p/3cf3e79334dd80f69bb8c2e6a19481ef?pvs=4") == "3cf3e79334dd80f69bb8c2e6a19481ef"
    assert notion_id("3cf3e793-34dd-805c-9017-000b5a24915f") in KANBAN_IDS
    assert notion_id("https://www.notion.so/Margin-drops-3e83e79334dd81c3b6f1d732105a81e6?v=0123456789abcdef0123456789abcdef") == "3e83e79334dd81c3b6f1d732105a81e6"
    assert notion_tool("mcp__claude_ai_Notion__notion-update-page") == "notion-update-page"
    assert notion_decision({"tool_name": "mcp__claude_ai_Notion__notion-fetch"}) is None
    assert notion_decision({"tool_name": "mcp__claude_ai_Notion__notion-update-page"})[0] == "allow"
    assert notion_decision({"tool_name": "mcp__Notion__notion-move-pages"})[0] == "allow"
    assert notion_decision({"tool_name": "mcp__Notion__notion-update-page", "agent_type": "reviewer"})[0] == "deny"
    # KAN-640: every name the Notion server appears under - the Mac (claude.ai connector) and a cloud session -
    # gets its writes allowed by the hook, matched by settings.json's hook matcher and allowed by its rules
    settings = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings.json")))
    notion_matchers = [entry["matcher"] for entry in settings["hooks"]["PreToolUse"]
                       if "otion" in entry.get("matcher", "")]
    assert notion_matchers, "no PreToolUse hook matches the Notion tools"
    for server in NOTION_SERVERS:
        assert server in settings["permissions"]["allow"], server
        for tool in ("notion-update-page", "notion-create-comment", "notion-create-pages", "notion-move-pages"):
            name = "{}__{}".format(server, tool)
            assert any(re.fullmatch(m, name) for m in notion_matchers), name
            assert notion_decision({"tool_name": name})[0] == "allow", name
            assert notion_decision({"tool_name": name, "agent_type": "reviewer"})[0] == "deny", name
        assert notion_decision({"tool_name": server + "__notion-fetch"}) is None
    # KAN-685: replace_content only on the active ticket and on pages this session created
    gap, ticket_page, mine = "3b73e79334dd81cbb181f85d58471d52", "4173e79334dd818a889bf4ddf7a05669", "4" * 32
    notion_state = {"ticket": {"id": "KAN-685", "page_id": ticket_page},
                    "notion_created": [{"page": mine, "session": "s1"}]}

    def notion_write(page, command, **extra):
        return notion_decision(dict({"tool_name": "mcp__claude_ai_Notion__notion-update-page", "session_id": "s1",
                                     "tool_input": {"page_id": page, "command": command}}, **extra), notion_state)
    denied = notion_write("https://app.notion.com/p/" + gap, "replace_content")
    assert denied[0] == "deny" and "update_content" in denied[1] and "insert_content" in denied[1], denied
    assert notion_write(gap, "replace_content", tool_name="mcp__Notion__notion-update-page")[0] == "deny"
    assert notion_write("4173e793-34dd-818a-889b-f4ddf7a05669", "replace_content")[0] == "allow"  # the active ticket
    assert notion_write(mine, "replace_content")[0] == "allow"  # created in this session
    assert notion_write(mine, "replace_content", session_id="s2")[0] == "deny"  # created in another session
    assert notion_write(None, "replace_content")[0] == "deny"
    for command in ("update_content", "insert_content", "update_properties"):
        assert notion_write(gap, command)[0] == "allow", command
    for command in ("replace_content", "update_content"):
        assert notion_write(ticket_page, command, agent_type="reviewer")[0] == "deny", command
    assert notion_decision({"tool_name": "mcp__Notion__notion-create-pages", "agent_type": "reviewer"})[0] == "deny"
    # only pages[].id / url count as created; a parent, ancestor or relation in the answer never does
    parent_echo = json.dumps({"pages": [{"id": "4173e793-34dd-81aa-bbbb-ccccdddd0002",
                                         "properties": {"Parent": "https://app.notion.com/p/" + gap}}],
                              "parent": {"page_id": ticket_page}})
    assert created_page_ids([{"type": "text", "text": parent_echo}]) == {"4173e79334dd81aabbbbccccdddd0002"}
    assert created_page_ids("not json " + gap) == set() and created_page_ids(None) == set()
    assert created_page_ids({"pages": "x"}) == set() and created_page_ids({"pages": [{"url": "nothing"}]}) == set()
    # the post-tool hook remembers what notion-create-pages made - the new page, not its parent
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-notion-")
    try:
        git(repo, "init", "-q")
        new_page = "4173e793-34dd-81aa-bbbb-ccccdddd0001"
        cmd_post_tool({"cwd": repo, "session_id": "s1", "tool_name": "mcp__Notion__notion-create-pages",
                       "tool_input": {"parent": {"data_source_id": "3cf3e793-34dd-805c-9017-000b5a24915f"},
                                      "pages": [{"content": "see https://app.notion.com/p/" + gap}]},
                       "tool_response": [{"type": "text", "text": json.dumps({"pages": [
                           {"id": new_page, "url": "https://app.notion.com/p/" + new_page.replace("-", "")}]})}]})
        created = load_state(repo).get("notion_created")
        assert [c["page"] for c in created] == [new_page.replace("-", "")] and created[0]["session"] == "s1", created
        assert notion_decision({"tool_name": "mcp__Notion__notion-update-page", "session_id": "s1",
                                "tool_input": {"page_id": new_page, "command": "replace_content"}},
                               load_state(repo))[0] == "allow"
    finally:
        shutil.rmtree(repo, ignore_errors=True)
    # --- KAN-686: Render's connector - every recorded tool is allowed (a read) or denied by name, under
    # each server name; nothing in settings.json names a Render tool the record does not; the hook denies
    # a non-read under any name
    assert len(set(RENDER_TOOLS)) == len(RENDER_TOOLS) and set(RENDER_READ_TOOLS) <= set(RENDER_TOOLS)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings.json")) as fh:
        settings = json.load(fh)
    permissions = settings.get("permissions") or {}
    allow, deny = set(permissions.get("allow") or []), set(permissions.get("deny") or [])
    for server in RENDER_SERVERS:
        for tool in RENDER_TOOLS:
            name = "{}__{}".format(server, tool)
            listed = (name in allow, name in deny)
            assert listed == ((True, False) if tool in RENDER_READ_TOOLS else (False, True)), (name, listed)
    recorded = {"{}__{}".format(s, t) for s in RENDER_SERVERS for t in RENDER_TOOLS}
    unrecorded = [r for r in allow | deny | set(permissions.get("ask") or []) if r.startswith("mcp__")
                  and "render" in r.split("__")[1].lower() and r not in recorded]
    assert not unrecorded, "settings.json names Render tools the record does not: {}".format(unrecorded)
    assert any(h.get("matcher") == "mcp__.*[Rr]ender.*" and "pre-render" in h["hooks"][0]["command"]
               for h in settings["hooks"]["PreToolUse"]), "the pre-render hook is not registered"
    for server in RENDER_SERVERS + ("mcp__some_future_Render",):
        assert render_decision(server + "__query_render_postgres") is None
        assert render_decision(server + "__list_deploys") is None
        for tool in ("trigger_deploy", "update_environment_variables", "create_postgres", "select_workspace"):
            assert render_decision("{}__{}".format(server, tool))[0] == "deny", (server, tool)
    assert render_decision("mcp__Notion__notion-update-page") is None and render_decision("Bash") is None
    # --- evidence
    assert is_screenshot("mcp__Claude_Preview__preview_screenshot", {})
    assert is_screenshot("mcp__Claude_Browser__computer", {"action": "screenshot"})
    assert is_screenshot("mcp__Claude_Browser__browser_batch",
                         {"actions": [{"name": "navigate", "input": {}},
                                      {"name": "computer", "input": {"action": "screenshot"}}]})
    assert not is_screenshot("mcp__claude-in-chrome__computer", {"action": "screenshot"})
    assert not is_screenshot("mcp__remote-devices__computer_screenshot", {})
    assert not is_screenshot("Bash", {"command": "pytest"})
    assert not is_screenshot("Bash", {"command": "npx playwright screenshot https://github.com/x/y/pull/7 p.png"})
    assert is_screenshot("Bash", {"command": "npx playwright screenshot http://localhost:5173 .claude/evidence/a.png"})
    assert COMPLETION_CLAIM.search("Done - pushed and green") and not COMPLETION_CLAIM.search("Should I proceed?")
    assert REVIEW_VERDICT.findall("...\nVERDICT: PASS") == ["PASS"]
    assert REVIEWED_COMMIT.findall("REVIEWED: 1a2b3c4d5e6f\nVERDICT: PASS") == ["1a2b3c4d5e6f"]
    assert DECISION_NEEDED.search("CI failed twice on a flaky test.\n\nDECISION NEEDED: re-run it or investigate?")
    assert DECISION_NEEDED.search("**DECISION NEEDED:** waive the screenshot?")
    assert not DECISION_NEEDED.search("Pushed and PR opened. Let me know if you'd like any changes.")
    assert not DECISION_NEEDED.search("Done. PR #7 is open.\n\nAnything else?")
    # --- a business question parks the ticket in Anto Review, a legitimate stop (KAN-639, ADR-126)
    assert ticket_write_facts({"command": "update_properties", "properties": {"Status": "Anto Review"}}) == \
        {"status": "Anto Review"}
    assert ticket_write_facts({"command": "insert_content", "position": {"type": "start"},
                               "content": "<callout icon=\"❓\">Question for Anto: …</callout>"}) == {"callout": True}
    assert ticket_write_facts({"command": "update_content", "content_updates": [
        {"old_str": "x", "new_str": "<callout>In Review - PR #7</callout>"}]}) == {"callout": True}
    assert ticket_write_facts({"markdown": "Started on kan-1-x"}) == {}
    asked = [{"status": "Anto Review"}, {"callout": True}]
    assert parked_for_anto(asked) and parked_for_anto(asked[::-1])
    assert not parked_for_anto([{"status": "Anto Review"}])                    # no question written
    assert not parked_for_anto([{"callout": True}, {"status": "In Review"}])  # an ordinary hand-over
    assert not parked_for_anto(asked + [{"status": "In Progress"}])            # answered, work resumed
    # --- a ticket that needs Anto at the desk parks in Attended Session with its note (ADR-281 (5), KAN-1019)
    desk = [{"callout": True}, {"status": "Attended Session"}]
    assert parked_for_anto(desk) and parked_for_anto(desk[::-1])
    assert not parked_for_anto([{"status": "Attended Session"}])               # no note written
    assert not parked_for_anto(desk + [{"status": "In Progress"}])             # Anto started it at the desk
    assert parked_for_anto(asked + [{"status": "Attended Session"}])           # answered, the rest needs the desk
    assert stop_verdict(desk, False, "Parked KAN-1 for Anto's desk.") == "open"
    assert stop_verdict([{"status": "Attended Session"}], False, "Parked.") == "block"
    assert stop_verdict(asked, False, "Parked KAN-1 for Anto.") == "open"       # first stop goes through
    assert stop_verdict([{"status": "In Review"}], False, "Done.") == "block"
    assert stop_verdict([], False, "DECISION NEEDED: waive the screenshot?") == "block"  # listed first
    assert stop_verdict([], True, "DECISION NEEDED: waive the screenshot?") == "open"
    # ...end to end: the post-tool hook records what the ticket writes did; the Stop hook, after a push,
    # lets the first stop through once the ticket is parked, and only writes made since that push count
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-parked-")
    try:
        git(repo, "init", "-q")
        repo = toplevel(repo)
        page = "4143e79334dd810ca2d5d2b67bb25188"
        update_state(repo, lambda st: st.__setitem__("ticket", {"id": "KAN-1", "page_id": page, "url": "u"}))

        def write(**ti):
            cmd_post_tool({"cwd": repo, "session_id": "s1", "tool_name": "mcp__Notion__notion-update-page",
                           "tool_input": dict(ti, page_id=page)})

        def stop(active=False, session="s1"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cmd_stop({"cwd": repo, "session_id": session, "stop_hook_active": active,
                          "last_assistant_message": "Parked KAN-1."})
            return json.loads(out.getvalue() or "{}").get("decision")
        write(command="update_properties", properties={"Status": "Anto Review"})  # before the push: ignored
        write(command="insert_content", content="<callout>Question for Anto</callout>")
        update_state(repo, lambda st: st.setdefault("events", []).append(
            {"kind": "push", "session": "s1", "at": "9999-01-01T00:00:00+00:00", "head": "x", "tree": "x",
             "ticket": "KAN-1"}))
        assert stop() == "block"  # the parking writes came before the push
        # the push moves to the past and the writes made before it are dropped: from here on every write is
        # after the push, so each step below tests what parking needs, not the since-the-push filter
        update_state(repo, lambda st: st.__setitem__("events", [
            dict(e, at="2000-01-01T00:00:00+00:00") for e in st["events"] if e.get("kind") == "push"]))
        write(command="update_properties", properties={"Status": "Anto Review"})
        assert stop() == "block"  # Anto Review alone, no question written
        write(command="insert_content", position={"type": "start"}, content="<callout>Question for Anto</callout>")
        assert stop() is None and handover_open(load_state(repo))  # first stop through, hand-over kept open
        # ...for the parking run only: a later session in this worktree is still held by the open hand-over
        update_state(repo, lambda st: st["events"].append(dict(next(e for e in st["events"] if e["kind"] == "push"),
                                                               session="s2")))
        assert stop(session="s2") == "block"
        write(command="update_properties", properties={"Status": "In Progress"})
        assert stop() == "block"  # answered, work resumed: an ordinary hand-over again
        # ...the rest needs Anto's desk (ADR-281 (5), KAN-1019). The writes so far are dropped, so only what
        # this park writes counts: the Status alone is blocked, the Status with its note goes through
        update_state(repo, lambda st: st.__setitem__("events", [e for e in st["events"] if e.get("kind") != "notion"]))
        write(command="update_properties", properties={"Status": "Attended Session", "Attended Session": "Yes"})
        assert stop() == "block"  # no note on the ticket
        write(command="insert_content", position={"type": "start"},
              content="<callout>Attended Session - what is left: the hook edit; branch kan-1-x, head abc</callout>")
        assert stop() is None and handover_open(load_state(repo))
        write(command="update_properties", properties={"Status": "In Progress"})
        assert stop() == "block"  # Anto started it at the desk
        # ...and only for the ticket that was pushed: parking another ticket lets no other hand-over through
        update_state(repo, lambda st: st.__setitem__("ticket", {"id": "KAN-2", "page_id": page, "url": "u"}))
        write(command="update_properties", properties={"Status": "Anto Review"})
        write(command="insert_content", content="<callout>Question for Anto</callout>")
        assert stop() == "block"  # KAN-2 parked: KAN-1's hand-over, the one pushed, is not let through
    finally:
        shutil.rmtree(repo, ignore_errors=True)
    # --- the evidence commit where the status write is refused (KAN-647)
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-evidence-")
    saved_remote = os.environ.get("CLAUDE_CODE_REMOTE")
    try:
        git(repo, "init", "-q", "-b", "kan-1-x")
        git(repo, "config", "user.name", "t")
        git(repo, "config", "user.email", "t@example.invalid")
        git(repo, "config", "commit.gpgsign", "false")
        with open(os.path.join(repo, "a.py"), "w") as fh:
            fh.write("a\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "one")
        base, tree = head_commit(repo), head_tree(repo)
        checks = {"result": "pass", "tree": tree, "lanes": ["backend"], "not_run": ["frontend"],
                  "counts": "pytest 3 passed", "at": "2026-11-13T00:00:00+00:00"}
        update_state(repo, lambda st: st.update({"checks": checks}))
        os.environ.pop("CLAUDE_CODE_REMOTE", None)
        assert add_evidence_commit(repo) is None, "made where the status can be written"
        os.environ["CLAUDE_CODE_REMOTE"] = "true"
        made = add_evidence_commit(repo)
        assert made and head_commit(repo) == made and head_tree(repo) == tree
        assert commit_facts(repo, made)[2] == [tree] and current_branch(repo) == "kan-1-x"
        assert add_evidence_commit(repo) is None and head_commit(repo) == made, "evidence commits stacked"
        ok = evidence_verdict(repo, made)
        assert ok["state"] == "success" and ok["context"] == CHECK_STATUS_CONTEXT, ok
        assert "backend only" in ok["description"] and "evidence commit" in ok["description"], ok
        assert len(ok["description"]) <= CHECK_STATUS_MAX
        assert evidence_verdict(repo, base) is None, "a commit without the marker gets a status"
        # KAN-1075: the selection travels in the evidence commit and reaches the status; "none" adds nothing
        assert "Selection: none" in evidence_message(checks, tree)
        picked = git(repo, "commit-tree", tree, "-p", base, "-m", evidence_message(
            dict(checks, selection="selected 92 test modules, 7013 known tests left out (map 1a2b3c4d)"), tree))[1]
        said = evidence_verdict(repo, picked)["description"]
        assert "backend only · selected 92 test modules · tree " in said, said
        assert " · none" not in evidence_verdict(repo, made)["description"]
        # KAN-1118: the trailer says what each lane took and the load at the end; not recorded reads so
        fields = parse_evidence(commit_facts(repo, made)[3])
        assert fields["seconds"] == "not recorded" and fields["load"] == "not recorded", fields
        timed = evidence_message(dict(checks, seconds={"backend": 903, "frontend": 410, "total": 958},
                                      load="11.20 9.80 7.10"), tree)
        fields = parse_evidence(timed)
        assert fields["seconds"] == "backend 903 s, frontend 410 s, total 958 s", fields
        assert fields["load"] == "11.20 9.80 7.10", fields
        assert parse_lane_seconds("config:12,backend:903,bogus,x:y,total:958") == \
            {"config": 12, "backend": 903, "total": 958}
        cwd = os.getcwd()
        os.chdir(repo)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                assert cli(["stamp-checks", tree, "pass", "backend", "not-run=frontend", "counts=pytest 3 passed",
                            "seconds=backend:903,total:958", "load=1.00 2.00 3.00",
                            "selection=whole suite (--full)"]) == 0
        finally:
            os.chdir(cwd)
        stamped = load_state(repo)["checks"]
        assert stamped["seconds"] == {"backend": 903, "total": 958} and stamped["load"] == "1.00 2.00 3.00", stamped
        assert stamped["selection"] == "whole suite (--full)" and stamped["lanes"] == ["backend"], stamped
        update_state(repo, lambda st: st.update({"checks": checks}))
        # a hand-made empty commit naming another tree, and one with the marker that changes files
        forged = git(repo, "commit-tree", tree, "-p", made, "-m", evidence_message(dict(checks, tree="f" * 40), "f" * 40))[1]
        assert "names" in evidence_verdict(repo, forged)["description"]
        # KAN-696: the hook posts nothing on a marked commit, and says what the workflow will post on it
        assert "= `error`" in check_status_note({"result": "skipped-evidence-commit", "commit": forged}, repo)
        assert "posts `nexotec/check` on it" in check_status_note({"result": "skipped-evidence-commit",
                                                                   "commit": made}, repo)
        with open(os.path.join(repo, "b.py"), "w") as fh:
            fh.write("b\n")
        git(repo, "add", "-A")
        changed_tree = git(repo, "write-tree")[1]
        changed = git(repo, "commit-tree", changed_tree, "-p", made,
                      "-m", evidence_message(dict(checks, tree=changed_tree), changed_tree))[1]
        bad = evidence_verdict(repo, changed)
        assert bad["state"] == "error" and "changes files" in bad["description"], bad
        # no recorded pass for HEAD's tree: no evidence commit
        git(repo, "reset", "-q", "--hard", base)
        update_state(repo, lambda st: st.update({"checks": dict(checks, tree="0" * 40)}))
        assert add_evidence_commit(repo) is None and head_commit(repo) == base
        os.environ.pop("CLAUDE_CODE_REMOTE", None)
        assert status_write_refused({"events": [{"kind": "check-status", "result": "refused",
                                                 "detail": "GitHub refused `gh api x`: HTTP 403: no (HTTP 403)"}]})
        assert not status_write_refused({"events": [{"kind": "check-status", "result": "posted"}]})
        # only the hook makes one: a typed commit carrying the marker is refused
        marker_file = os.path.join(repo, "msg.txt")
        with open(marker_file, "w") as fh:
            fh.write("x\n\n{} 1\n".format(EVIDENCE_MARKER))
        assert types_evidence_commit(["git", "commit", "--allow-empty", "-m", "x\n\n{} 1".format(EVIDENCE_MARKER)], repo)
        assert types_evidence_commit(["git", "-C", repo, "commit-tree", "t", "-m", EVIDENCE_MARKER + " 1"], repo)
        assert types_evidence_commit(["git", "commit", "-F", "msg.txt"], repo)
        assert types_evidence_commit(["git", "commit", "--file=msg.txt"], repo)
        assert types_evidence_commit(["python3", "-c", "print('{} 1')".format(EVIDENCE_MARKER)], repo)
        assert not types_evidence_commit(["git", "commit", "-m", "fix"], repo)
        assert not types_evidence_commit(["git", "log", "--grep", EVIDENCE_MARKER], repo)

        # the PreToolUse hook end to end: a piped marker is refused; a push that goes out gets the commit first
        def pre_bash(command):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cmd_pre_bash({"cwd": repo, "tool_input": {"command": command}})
            return out.getvalue()
        os.remove(marker_file)
        assert "deny" in pre_bash("printf '{} 1' | git commit-tree {} -F -".format(EVIDENCE_MARKER, tree))
        update_state(repo, lambda st: st.update({"checks": checks}))
        os.environ["CLAUDE_CODE_REMOTE"] = "true"
        assert pre_bash("git push --force origin HEAD") and head_commit(repo) == base, "made for a refused push"
        assert pre_bash("git push -u origin HEAD") == "" and head_commit(repo) != base
        assert parse_evidence(commit_facts(repo, "HEAD")[3])["tree"] == tree
        evidence = head_commit(repo)
        # its message reused, or fed from a file another way, is refused too
        with open(marker_file, "w") as fh:
            fh.write("x\n\n{} 1\n".format(EVIDENCE_MARKER))
        assert types_evidence_commit(["git", "commit", "--amend", "--no-edit"], repo)
        assert types_evidence_commit(["git", "commit", "--allow-empty", "-C", evidence], repo)
        assert types_evidence_commit(["git", "commit", "--reedit-message=HEAD"], repo)
        assert types_evidence_commit(["git", "commit", "-F-"], repo, [("<", "msg.txt")])
        assert types_evidence_commit(["git", "commit-tree", tree], repo, [("<", "msg.txt")])
        assert types_evidence_commit(["git", "commit", "-t", "msg.txt"], repo)
        assert not types_evidence_commit(["git", "commit", "-C", base], repo)
        assert "deny" in pre_bash("git commit --amend --no-edit")
        # a `--tags` push makes none; a push that did not land (no remote here) drops the commit again
        os.remove(marker_file)  # an untracked file would stop the push at the gate
        git(repo, "update-ref", "refs/heads/kan-1-x", base, evidence)
        assert pre_bash("git push --tags") == "" and head_commit(repo) == base
        git(repo, "update-ref", "refs/heads/kan-1-x", evidence, base)

        def post_push(command):
            with contextlib.redirect_stdout(io.StringIO()):
                cmd_post_tool({"cwd": repo, "tool_name": "Bash", "tool_input": {"command": command}})
        post_push("git push https://example.invalid/r.git HEAD")  # a URL: no tracking ref to tell, so kept
        assert head_commit(repo) == evidence, "dropped after a push to a URL"
        git(repo, "remote", "add", "origin", os.path.join(repo, "no-such-remote.git"))
        post_push("git push -u origin HEAD")
        assert head_commit(repo) == base and head_tree(repo) == tree, "a failed push left the evidence commit"
        assert drop_unpushed_evidence_commit(repo) is False
        # landed under another name (push_landed cannot see it): a remote branch holds it, so it stays
        bare = os.path.join(repo, "remote.git")
        git(repo, "init", "-q", "--bare", bare)
        git(repo, "remote", "set-url", "origin", bare)
        git(repo, "update-ref", "refs/heads/kan-1-x", evidence, base)
        git(repo, "push", "-q", "origin", "HEAD:refs/heads/elsewhere")
        git(repo, "fetch", "-q", "origin")
        post_push("git push -u origin HEAD")
        assert head_commit(repo) == evidence, "dropped an evidence commit a remote branch holds"
        ok = evidence_verdict(repo, evidence)
        assert ok["description"].startswith("evidence commit") and len(ok["description"]) <= CHECK_STATUS_MAX, ok
        long = evidence_verdict(repo, git(repo, "commit-tree", tree, "-p", evidence, "-m", evidence_message(
            dict(checks, counts="pytest 4710 passed, 3 skipped · vitest 1470 passed, 2 skipped · ui-kit 193 passed"),
            tree))[1])
        assert long["description"].startswith("evidence commit") and len(long["description"]) == CHECK_STATUS_MAX
    finally:
        if saved_remote is None:
            os.environ.pop("CLAUDE_CODE_REMOTE", None)
        else:
            os.environ["CLAUDE_CODE_REMOTE"] = saved_remote
        shutil.rmtree(repo, ignore_errors=True)
    # --- KAN-683: landing is one at a time - a push without current main is refused; a clean merge of
    # main carries the review and the screenshot, a conflicted or edited one does not; no network, no block
    repo = tempfile.mkdtemp(prefix="nexotec-selftest-land-")
    saved_remote = os.environ.pop("CLAUDE_CODE_REMOTE", None)
    try:
        bare, work = os.path.join(repo, "origin.git"), os.path.join(repo, "w")
        git(repo, "init", "-q", "--bare", bare)
        git(repo, "init", "-q", "-b", "main", work)
        for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
            git(work, "config", key, value)
        git(work, "remote", "add", "origin", bare)

        def land_commit(name, text):
            with open(os.path.join(work, name), "w") as fh:
                fh.write(text)
            git(work, "add", "-A")
            git(work, "commit", "-q", "-m", name)
            return head_commit(work)

        def main_moves(name, text):
            git(work, "switch", "-q", "main")
            git(work, "reset", "-q", "--hard", "origin/main")
            land_commit(name, text)
            git(work, "push", "-q", "origin", "main")
            git(work, "switch", "-q", "kan-1-x")

        def checked():
            update_state(work, lambda st: st.update({"checks": {"result": "pass", "tree": head_tree(work),
                                                                "lanes": ["config"], "not_run": [], "at": "t"}}))

        def pre_bash_at(command):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cmd_pre_bash({"cwd": work, "tool_input": {"command": command}})
            return out.getvalue()

        def post_bash_at(command):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cmd_post_tool({"cwd": work, "tool_name": "Bash", "tool_input": {"command": command}})
            return out.getvalue()
        land_commit("a.py", "a\n")
        git(work, "push", "-q", "origin", "main")
        git(work, "switch", "-q", "-c", "kan-1-x")
        ticket = land_commit("t.py", "ticket\n")
        checked()
        assert pre_bash_at("git push -u origin HEAD") == "", "a branch that contains main was refused"
        main_moves("m.py", "main moved\n")
        refused = pre_bash_at("git push -u origin HEAD")
        assert "deny" in refused and "does not contain origin/main" in refused, refused
        assert "git merge --no-edit origin/main" in refused and "scripts/dev/check" in refused, refused
        assert "does not contain origin/main" in "".join(push_problems(work, [])), "gate status does not say it"
        # reviewed and shown before the merge; a clean merge keeps the ticket's change, so both carry over
        update_state(work, lambda st: st.setdefault("events", []).extend([
            {"kind": "review", "verdict": "PASS", "tree": head_tree(work), "commit": ticket, "mode": "full"},
            {"kind": "screenshot", "tool": "file:x.png", "tree": head_tree(work)}]))
        git(work, "merge", "-q", "--no-edit", "origin/main")
        note = post_bash_at("git merge --no-edit origin/main")
        assert "carried over" in note and "scripts/dev/check" in note, note
        state = load_state(work)
        carried = latest(events(state, "evidence-carried"))
        assert (carried["from"], carried["to"]) == (ticket, head_commit(work)) and carried["review"] and \
            carried["screenshot"], carried
        review = latest([r for r in events(state, "review") if r.get("tree") == head_tree(work)])
        assert (review["verdict"], review["mode"], review["carried_from"]) == ("PASS", "carried", ticket), review
        assert latest([e for e in events(state, "screenshot") if e.get("tree") == head_tree(work)])
        assert carry_merge_evidence(work) is None, "the carry-over was recorded twice"
        assert "No passing local check" in pre_bash_at("git push -u origin HEAD"), "the check carried over the merge"
        checked()
        assert pre_bash_at("git push -u origin HEAD") == "", "a merged and checked branch was refused"
        # a conflicted merge carries nothing: its resolution is reviewed - and only the resolution, not the
        # 200 lines main gained (they would force a full review)
        main_moves("big.py", "x\n" * 200)
        main_moves("t.py", "main's own\n")
        git(work, "merge", "-q", "--no-edit", "origin/main")
        with open(os.path.join(work, "t.py"), "w") as fh:
            fh.write("resolved\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "--no-edit")
        assert "no evidence carried over" in post_bash_at("git commit --no-edit")
        missed = latest(events(load_state(work), "evidence-not-carried"))
        assert missed["to"] == head_commit(work) and "conflicts" in missed["reason"], missed
        assert not [r for r in events(load_state(work), "review") if r.get("tree") == head_tree(work)]
        first_parent = git(work, "rev-parse", "HEAD^1")[1]
        # the plain range holds main's 200 new lines, so it alone would need a full review
        assert "lines" in str(rereview_full_reason(git(work, "diff", "--numstat", first_parent, "HEAD")[1].splitlines()))
        assert rereview_refusal(work, load_state(work), first_parent, head_commit(work)) is None, "resolution not scoped"
        base, merge_info = rereview_base(work, first_parent, head_commit(work))
        assert merge_info and base == merge_info["result_tree"] and merge_info["conflicted"]
        assert rereview_base(work, ticket, head_commit(work))[1] is None  # not the first parent: the plain range
        # a merge edited by hand (clean, but its tree is not git's own result) carries nothing either
        main_moves("n.py", "n\n")
        git(work, "merge", "-q", "--no-commit", "--no-ff", "origin/main")
        with open(os.path.join(work, "extra.py"), "w") as fh:
            fh.write("slipped in\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "--no-edit")
        edited = carry_merge_evidence(work)
        assert edited["kind"] == "evidence-not-carried" and "edited" in edited["reason"], edited
        assert merge_carry_verdict(work, ticket) is None, "a plain commit read as a merge"
        # KAN-704: main edited the same file elsewhere - the blob ids and hunk offsets move, the patch does
        # not (git patch-id --verbatim, per file), so a clean merge still carries ...
        ten = "".join("line {}\n".format(n) for n in range(1, 11))
        main_moves("shared.py", ten)
        git(work, "merge", "-q", "--no-edit", "origin/main")
        land_commit("shared.py", ten + "ticket's tail\n")
        main_moves("shared.py", "main's head\n" + ten)
        git(work, "merge", "-q", "--no-edit", "origin/main")
        moved = merge_carry_verdict(work)
        assert moved["carry"] and moved.get("same") == "patch", moved
        # ... but main editing a context line of the ticket's hunk changes the patch: nothing carries
        main_moves("shared.py", "main's head\n" + ten.replace("line 8\n", "line 8, main's\n"))
        git(work, "merge", "-q", "--no-edit", "origin/main")
        assert open(os.path.join(work, "shared.py")).read().endswith("line 8, main's\nline 9\nline 10\nticket's tail\n")
        context = merge_carry_verdict(work)
        assert not context["carry"] and "shared.py" in context["reason"], context
        # line offsets and blob ids are ignored, whitespace is not (it is meaning in Python and YAML)
        assert diff_patch_ids(work, "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+  b") != \
            diff_patch_ids(work, "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b")
        assert diff_patch_ids(work, "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b") == \
            diff_patch_ids(work, "diff --git a/x b/x\nindex 1..2 100644\n--- a/x\n+++ b/x\n@@ -7 +7 @@\n-a\n+b")
        assert diff_patch_ids(work, "stray\ndiff --git a/x b/x\n") is None, "text before the first file was ignored"

        def reviewed_here():
            update_state(work, lambda st: st.setdefault("events", []).extend([
                {"kind": "review", "verdict": "PASS", "tree": head_tree(work), "commit": head_commit(work),
                 "mode": "full"}, {"kind": "screenshot", "tool": "file:x.png", "tree": head_tree(work)}]))
        # under the hook's evidence commit (pushed after the merge), the merge below it still carries
        reviewed_here()
        main_moves("p.py", "p\n")
        git(work, "merge", "-q", "--no-edit", "origin/main")
        clean_merge = head_commit(work)
        checked()
        git(work, "update-ref", "refs/heads/kan-1-x", git(work, "commit-tree", head_tree(work), "-p", clean_merge, "-m",
                                                          evidence_message(load_state(work)["checks"], head_tree(work)))[1])
        assert head_commit(work) != clean_merge and merge_carry_verdict(work)["to"] == clean_merge
        on_evidence = carry_merge_evidence(work)
        assert on_evidence["kind"] == "evidence-carried" and on_evidence["to"] == clean_merge, on_evidence
        # a clean merge of another branch than main changes the three-dot diff: nothing carries
        reviewed_here()
        git(work, "switch", "-q", "-c", "side")
        land_commit("s.py", "side\n")
        git(work, "switch", "-q", "kan-1-x")
        git(work, "merge", "-q", "--no-ff", "--no-edit", "side")
        # ... and its re-review is not narrowed to an (empty) resolution: side's lines are unreviewed
        side_first = git(work, "rev-parse", "HEAD^1")[1]
        assert rereview_base(work, side_first, head_commit(work)) == (side_first, None), "a side merge was narrowed"
        # a push and a commit in one command line: the push is recorded and the merge's note still said
        pushes_before = len(events(load_state(work), "push"))
        update_state(work, lambda st: st.__setitem__("ticket", {"id": "KAN-1", "page_id": "p", "url": "u"}))
        git(work, "push", "-q", "origin", "HEAD")
        git(work, "fetch", "-q", "origin")
        said = post_bash_at("git push -u origin HEAD; git commit --dry-run -m x")
        assert len(events(load_state(work), "push")) == pushes_before + 1, "the push was not recorded"
        # KAN-885: parking (KAN-639) reads the pushed ticket from this event - the real recorder must write it
        assert latest(events(load_state(work), "push"))["ticket"] == "KAN-1", "the push did not record its ticket"
        assert "no evidence carried over" in said, said
        side_merge = latest(events(load_state(work), "evidence-not-carried"))
        assert side_merge["to"] == head_commit(work) and "is not the same" in side_merge["reason"], side_merge
        # the network never blocks a push: a failed fetch judges by the last known origin/main and says so
        git(work, "remote", "set-url", "origin", os.path.join(repo, "gone.git"))
        checked()
        said = pre_bash_at("git push -u origin HEAD")
        assert "deny" not in said and "could not fetch origin/main" in said and "systemMessage" in said, said
    finally:
        if saved_remote is not None:
            os.environ["CLAUDE_CODE_REMOTE"] = saved_remote
        shutil.rmtree(repo, ignore_errors=True)
    selftest_guarded_writes()
    selftest_run()
    print("hooks selftest: ok")
    return 0


# --------------------------------------------------------------------------

HOOKS = {
    "session-start": cmd_session_start,
    "session-sync": cmd_session_sync,
    "pre-bash": cmd_pre_bash,
    "pre-read": cmd_pre_read,
    "pre-edit": cmd_pre_edit,
    "pre-notion": cmd_pre_notion,
    "pre-render": cmd_pre_render,
    "post-tool": cmd_post_tool,
    "subagent-stop": cmd_subagent_stop,
    "stop": cmd_stop,
    "session-end": cmd_session_end,
}


def main(argv):
    if len(argv) >= 1 and argv[0] == "cli":
        return cli(argv[1:])
    if not argv or argv[0] not in HOOKS:
        print("usage: nexotec_hooks.py <{}> | cli <command>".format("|".join(HOOKS)), file=sys.stderr)
        return 2
    try:
        HOOKS[argv[0]](read_input())
    except Exception:  # never block work because of a bug in a hook
        sys.stderr.write("nexotec hook '{}' failed (not blocking):\n{}".format(argv[0], traceback.format_exc()))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
