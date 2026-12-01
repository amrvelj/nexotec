"""The label rules of scripts/dev/usage-report (KAN-613, KAN-645; split out by KAN-691): which category a
tool call or attachment falls in, and the one printable name it may carry - a path the operating system
resolved, a program from a fixed list, never a word of the transcript's text. Standard library only."""

import fcntl
import json
import os
import re
import shlex
import stat
import sys


def _word(name):
    """`name` as a whole word of a command (a program or an argument), with any directory in
    front (.venv/bin/pytest) - never a part of a longer word or path (/tmp/pytest-of-anto/)."""
    return r"(?:^|(?<=[\s;&|(`]))(?:[^\s;&|(`]*/)?" + name + r"(?=[\s;&|)`]|$)"  # linear: ( and ` end a prefix


CI_BASH = re.compile(_word("gh") + r"\s+(pr\s+checks|run\s+(watch|view|list)|api\b[^\n]*(check-runs|check-suites|actions/runs|/status\b))")
CI_WORDS = re.compile(r"check-runs|check-suites|gh\s+pr\s+checks|gh\s+run\b|\bCI\b")
TEST_BASH = [("scripts/dev/check", _word("scripts/dev/check")), ("pytest", _word("pytest")),
             ("vitest", _word("vitest")), ("npm lint/build/test", _word("npm") + r"[^\n;&|]*\b(lint|build|test)\b"),
             ("mypy", _word("mypy")), ("ruff", _word("ruff")), ("lint-imports", _word("lint-imports")),
             ("tsc", _word("tsc")), ("alembic", _word("alembic"))]
VIEW_BASH = re.compile(r"^\s*(cat|head|tail|nl|less|sed\s+-n)\b")
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
HEREDOC = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")
# A Bash result is labelled by its program only when the program is one of these: the first
# word of a command can be text when a command is not what it seems.
KNOWN_PROGRAMS = frozenset((
    "alembic", "api-type", "awk", "basename", "bash", "black", "bootstrap", "brew", "cat", "check",
    "chmod", "cloud-postgres", "code", "cp", "createdb", "curl", "date", "defaults", "df", "diff", "dirname",
    "docker", "dropdb", "du", "echo", "env", "eslint", "export", "false", "file", "find", "for", "gate", "gh",
    "git", "grep", "head", "if", "jq", "kill", "launchctl", "less", "ln", "ls", "lsof", "make", "md5", "mkdir",
    "mv", "mypy", "nl", "node", "npm", "npx", "open", "osascript", "pg_ctl", "pg_isready", "pgrep", "pip",
    "pip3", "pkill", "playwright", "printf", "ps", "psql", "pytest", "python", "python3", "readlink",
    "realpath", "rg", "rm", "ruff", "run-api", "sed", "sh", "shasum", "sleep", "sort", "source", "sqlite3",
    "stat", "tail", "tar", "tee", "test", "time", "touch", "tr", "true", "uniq", "usage-report", "uvicorn",
    "wc", "which", "while", "xargs", "zsh",
))
PROGRAM = re.compile(r"^[A-Za-z0-9_.-]{1,20}$")
PATHLIKE = re.compile(r"^[A-Za-z0-9_./~@+-]{1,200}$")
EXTENSION = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}$")  # .py, .md, .json - not 1.5k
ATTACHMENT_KIND = re.compile(r"^[a-z_]{1,40}$")
NOTION_ID = re.compile(r"([0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")

# ---------------------------------------------------------------- paths and sizes


class Paths:
    """Turns a path seen in a transcript into one fit to print."""

    def __init__(self, repo):
        self.repo = repo.rstrip("/") if repo else ""
        self.real_repo = os.path.realpath(self.repo) if self.repo else ""

    def show(self, path):
        if not isinstance(path, str) or not path:
            return "?"
        if path.startswith("/"):
            path = os.path.normpath(path)
        roots = sorted({self.repo, self.real_repo} - {""})
        for repo in roots:  # this repository's worktrees only; another repository's are outside
            if path.startswith(repo + "/.claude/worktrees/"):
                inside = path[len(repo + "/.claude/worktrees/"):].split("/", 1)
                return inside[1] if len(inside) == 2 and inside[1] else "?"
        for repo in roots:
            if path == repo or path.startswith(repo + "/"):
                return os.path.relpath(path, repo)
        if path.startswith(("/", "~")) or ".." in path.split("/"):
            return "<outside repo>/" + os.path.basename(path)
        return path

    def view_label(self, path):
        """The printable name of the file `path` names on this machine now, else "?".

        `path` is looked up as given when absolute (or under ~), else - and, for a worktree's
        path, also - relative to the repository's main checkout. The label is then made from
        the file the operating system found, never from the text: on macOS the kernel's own
        path of the opened file (F_GETPATH - `.`, `..`, symlinks, firmlinks and letter case as
        on disk), on Linux /proc/self/fd, elsewhere os.path.realpath - and only for a regular
        file (KAN-645). Device, volume-id and process paths (/dev/, /.vol/, /proc/), whose names
        are numbers, are refused as written and as resolved, as is a `~user` that names no user."""
        if not isinstance(path, str) or not path or "\0" in path:
            return "?"
        candidates = []
        if path.startswith(("/", "~")):
            candidates.append(os.path.expanduser(path))
            m = re.search(r"/\.claude/worktrees/[^/]+/(.*)$", path)
            if m and self.repo:
                candidates.append(os.path.join(self.repo, m.group(1)))
        elif self.repo:
            candidates.append(os.path.join(self.repo, path))
        for candidate in candidates:
            if candidate.startswith(("~",) + NUMBERED_ROOTS) or not os.path.isfile(candidate):
                continue
            resolved = canonical_path(candidate)
            if resolved and not resolved.startswith(NUMBERED_ROOTS):
                return self.show(resolved)
        return "?"


# Roots whose entries are named by numbers (devices, volume ids, processes), never by a file name
NUMBERED_ROOTS = ("/dev/", "/.vol/", "/proc/")


def canonical_path(path):
    """The operating system's own path of the regular file at `path`, or None if it cannot say.

    The file is opened (without blocking, never read) and the descriptor must be a regular file
    (KAN-645: a folder, a FIFO or a device is refused on every platform). The path is the kernel's own
    for that descriptor - F_GETPATH on macOS, /proc/self/fd on Linux - elsewhere os.path.realpath."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        if sys.platform == "darwin" and hasattr(fcntl, "F_GETPATH"):
            raw = fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024)
            return raw.split(b"\0", 1)[0].decode("utf-8", "replace") or None
        if sys.platform.startswith("linux") and os.path.isdir("/proc/self/fd"):
            return os.readlink(f"/proc/self/fd/{fd}")  # the descriptor's own file, as macOS does
        return os.path.realpath(path)
    except OSError:
        return None
    finally:
        os.close(fd)


def size_of(content):
    """(characters, images) of a message's content, thinking left out."""
    if content is None:
        return 0, 0
    if isinstance(content, str):
        return len(content), 0
    if isinstance(content, dict):
        content = [content]
    chars = images = 0
    for block in content:
        if not isinstance(block, dict):
            chars += len(str(block))
            continue
        kind = block.get("type")
        if kind == "text":
            chars += len(block.get("text") or "")
        elif kind == "image":
            images += 1
        elif kind == "tool_result":
            c, i = size_of(block.get("content"))
            chars, images = chars + c, images + i
        elif kind in ("thinking", "redacted_thinking"):
            pass
        else:
            chars += len(json.dumps(block))
    return chars, images


# ---------------------------------------------------------------- classification


def classify_tool(name, data, paths):
    """(category, printable label) of a tool's result - never its content."""
    data = data if isinstance(data, dict) else {}
    short = name.split("__")[-1] if name.startswith("mcp__") else name
    if name == "Read":
        return "read", "Read " + paths.show(data.get("file_path"))
    if name in ("Grep", "Glob"):
        return "search", name
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return "edits", name
    if name in ("Agent", "Task"):
        kind = data.get("subagent_type") or "general-purpose"
        return "agents", "Agent " + (kind if isinstance(kind, str) and PROGRAM.match(kind) else "sub-agent")
    if name == "ToolSearch":
        return "toolsearch", "ToolSearch"
    if "notion" in name.lower():
        label = short
        for key in ("id", "page_id", "url"):
            value = data.get(key)
            if isinstance(value, str):
                m = NOTION_ID.search(value.lower())
                if m:
                    label += " " + m.group(1).replace("-", "")
                    break
        return "notion", label
    if name.startswith(("mcp__Claude_Browser__", "mcp__claude-in-chrome__", "mcp__computer-use__",
                        "mcp__Claude_Code_iOS_Simulator__")):
        return "browser", short
    if name == "mcp__ccd_pr__get_status":
        return "ci", "PR status"
    if name == "Bash":
        # The first 50,000 characters classify a command (the longest real one measured 46,696 on
        # 2026-11-11); reading a longer one whole only costs time - some patterns scan to the end
        # of the text once per possible start.
        command = (data.get("command") if isinstance(data.get("command"), str) else "")[:50000]
        skeleton = bash_skeleton(command)
        if CI_BASH.search(skeleton):
            return "ci", "Bash (CI poll)"
        for label, pattern in TEST_BASH:
            if re.search(pattern, skeleton):
                return "tests", "Bash (" + label + ")"
        body = first_command(skeleton)
        if VIEW_BASH.match(body):
            return "read", "Bash view " + ("?" if "<<" in command else view_target(body, paths))
        words = [w for w in body.split() if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w)]
        program = os.path.basename(words[0]) if words else ""
        return "shell", "Bash (" + (program if program in KNOWN_PROGRAMS else "other") + ")"
    if name in ("Monitor", "ScheduleWakeup"):
        if CI_WORDS.search(json.dumps(data)):
            return "ci", name + " (CI)"
        return "other", name
    return "other", short if PROGRAM.match(short) else "mcp tool"


def bash_skeleton(command):
    """A command without what it carries: heredoc bodies, comments, and every quoted string
    with a space in it (a commit message, an inline script) become ` _ `; a one-word quoted
    string (a path, a sed range) keeps its word. What follows an unbalanced quote is dropped."""
    kept, until = [], None
    for line in command.split("\n"):
        if until is not None:
            if line.strip() == until:
                until = None
            continue
        m = HEREDOC.search(line)
        if m:
            until = m.group(1)
            line = line[: m.start()]
        kept.append(line)
    text = QUOTED.sub(lambda m: " _ " if re.search(r"\s", m.group(0)) else m.group(0)[1:-1], "\n".join(kept))
    text = re.split(r"['\"]", text)[0]
    return re.sub(r"(^|\s)#[^\n]*", r"\1", text)


ASSIGNMENTS = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*(?:\s+|$))+$")  # linear: one per space-separated word
SEPARATORS = re.compile(r"\n|&&|\|\||;|\||(?<![<>&])&(?![>&])")  # `&` but not in 2>&1 or &>file
# The options of the view programs that take the next word as their value (so the word is
# never taken for the file): GNU and BSD spellings both.
VIEW_VALUE_OPTIONS = {
    "cat": set(),
    "head": {"-n", "-c", "--lines", "--bytes"},
    "tail": {"-n", "-c", "-b", "--lines", "--bytes", "--pid", "--sleep-interval", "-s"},
    "nl": {"-b", "-d", "-f", "-h", "-i", "-l", "-n", "-s", "-v", "-w", "--body-numbering", "--section-delimiter",
           "--footer-numbering", "--header-numbering", "--line-increment", "--join-blank-lines",
           "--number-format", "--number-separator", "--starting-line-number", "--number-width"},
    "less": {"-p", "-P", "-o", "-O", "-t", "-T", "-x", "-y", "-z", "-j", "-b", "-h", "-k", "--pattern",
             "--prompt", "--log-file", "--LOG-FILE", "--tag", "--tag-file", "--tabs", "--max-forw-scroll",
             "--window", "--jump-target", "--buffers", "--max-back-scroll", "--lesskey-file"},
    "sed": {"-e", "-f", "-l", "--expression", "--file", "--line-length"},
}


def first_command(skeleton):
    """The first simple command of a skeleton that is neither a bare `cd` nor only variable
    assignments. `&` (background) separates commands like `;`."""
    for part in SEPARATORS.split(skeleton):
        part = part.strip()
        if part and not re.match(r"^cd(\s|$)", part) and not ASSIGNMENTS.match(part):
            return part
    return ""


def view_target(command, paths):
    """The first file a cat/head/tail/nl/less/sed command names - a word shaped like a path,
    nothing else.

    Called with one command of a skeleton (no heredoc, no quoted text with spaces). Options
    are read much as getopt reads them, to find the right word: in a group of short options
    (`-Ip`) the first letter that takes a value (VIEW_VALUE_OPTIONS) ends the group, and its
    value is the rest of the word or, when the letter is last, the next word; a long option
    takes `=value` or, when its full name is in the table, the next word; `--` ends the
    options; sed's script - its first argument unless -e/-f gave one - and +commands (less
    +/pattern, tail +5) are skipped. Abbreviated long options, process substitution and sed's
    -i are not parsed. What makes the label safe is not the parsing but the last step: the
    word becomes a label only when it names an existing file, and the label is made from the
    path the operating system resolved to it (Paths.view_label), else "?"."""
    try:
        words = shlex.split(command)
    except ValueError:
        return "?"
    if not words or words[0] not in VIEW_VALUE_OPTIONS:
        return "?"
    takes_value = VIEW_VALUE_OPTIONS[words[0]]
    short = {option[1] for option in takes_value if re.match(r"^-[A-Za-z]$", option)}
    args, skip, scripted, options_done = [], False, False, False
    for word in words[1:]:
        if skip:
            skip = False
        elif options_done or word == "-" or not word.startswith(("-", "+")):
            args.append(word)
        elif word == "--":
            options_done = True
        elif word.startswith("--"):
            name = word.split("=", 1)[0]
            scripted = scripted or (words[0] == "sed" and name in ("--expression", "--file"))
            skip = "=" not in word and name in takes_value
        elif word.startswith("-"):
            for i, letter in enumerate(word[1:], 1):
                if letter in short:
                    scripted = scripted or (words[0] == "sed" and letter in "ef")
                    skip = i == len(word) - 1  # the value is the next word; else the rest of this one
                    break
        # a +command (less +/pattern, tail +5) is skipped
    if words[0] == "sed" and not scripted:
        args = args[1:]
    for word in args:
        if PATHLIKE.match(word) and ("/" in word or EXTENSION.search(word)) and not word.startswith("s/"):
            # The guarantee: a word is printed only when it names a file that exists on this
            # machine. Whatever the parsing above misreads - an abbreviated long option, a
            # process substitution, an option it does not know - costs at most a "?".
            return paths.view_label(word)
    return "?"


def classify_attachment(attachment, paths):
    kind = attachment.get("type") or ""
    if kind == "nested_memory":
        path = attachment.get("path") or ""
        if "/.claude/rules/" in path:
            return "rules", ".claude/rules/" + os.path.basename(path)
        return "instructions", paths.show(path)
    if kind == "instructions":
        return "instructions", "CLAUDE.md + memory"
    if kind in ("file", "compact_file_reference"):
        return "read", "attached " + paths.show(attachment.get("filename") or attachment.get("path"))
    if kind == "edited_text_file":
        return "edits", "edited file"
    return "harness", "attachment " + (kind if ATTACHMENT_KIND.match(kind) else "other")
