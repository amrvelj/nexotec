"""Where the input went, per agent and per session - the attribution of scripts/dev/usage-report (KAN-613;
split out by KAN-691). The method is described in usage-report's own docstring. Standard library only."""

import collections
import glob
import json
import os
import re
import statistics
import subprocess

from usage_report_labels import PROGRAM, classify_attachment, classify_tool, size_of

CHARS_PER_TOKEN = 2.25  # an agent with fewer than five one-item steps (median measured 2026-11-10)
MIN_CHARS_PER_TOKEN = 1.4  # no item is denser (1 in 100 measured results is below 1.49)
IMAGE_TOKENS = 1500  # weight of an image when one step's growth is split
IMAGE_CAP = 2000

TICKET_COMMAND = re.compile(r"<command-name>/?ticket</command-name>\s*<command-args>\s*(KAN-\d+(?:\s+close)?)", re.IGNORECASE)
TICKET_TYPED = re.compile(r"(?m)^\s*/ticket\s+(KAN-\d+(?:\s+close)?)", re.IGNORECASE)
TICKET_BRANCH = re.compile(r"(?i)(?:^|/)kan-(\d+)(?![0-9])")


# ---------------------------------------------------------------- one step's growth


def split_growth(rest, items, chars_per_token=CHARS_PER_TOKEN):
    """Split a step's growth (tokens, the model's output already taken off) among its items.

    In proportion to size, none above its cap: one token per MIN_CHARS_PER_TOKEN characters
    (an image IMAGE_CAP), or - when a ToolSearch ran in the step - one per `chars_per_token`
    (the agent's measured rate), since the schemas a ToolSearch loads are not in the
    transcript and are the likelier source. What the capped items cannot hold goes to the
    step's ToolSearch results, else back as the second value: growth with no recorded source.
    Returns (one share per item, unattributed) - integers that add up to `rest`."""
    shares = [0] * len(items)
    if rest <= 0 or not items:
        return shares, max(rest, 0)
    loaders = [i for i, it in enumerate(items) if it["cat"] == "toolsearch"]
    open_ = [i for i in range(len(items)) if i not in loaders]
    density = chars_per_token if loaders else MIN_CHARS_PER_TOKEN
    caps = {i: int(items[i]["chars"] / density) + items[i]["images"] * IMAGE_CAP for i in open_}
    weight = {i: items[i]["chars"] + items[i]["images"] * IMAGE_TOKENS * 4 for i in range(len(items))}
    left = rest
    while open_ and left > 0:
        total = sum(weight[i] for i in open_)
        if total == 0:
            break
        full = [i for i in open_ if left * weight[i] / total >= caps[i]]
        if not full:
            given = 0
            for i in open_:
                shares[i] = left * weight[i] // total
                given += shares[i]
            # the rounding, at most len(open_) - 1 tokens, to the item furthest below its cap
            roomiest = max(open_, key=lambda i: caps[i] - shares[i])
            shares[roomiest] += left - given
            left = 0
            break
        for i in full:
            shares[i] = caps[i]
            left -= caps[i]
            open_.remove(i)
    if left > 0 and loaders:
        loader_weight = {i: weight[i] or 1 for i in loaders}
        total = sum(loader_weight.values())
        given = 0
        for i in loaders:
            shares[i] = left * loader_weight[i] // total
            given += shares[i]
        shares[loaders[0]] += left - given
        left = 0
    return shares, left


# ---------------------------------------------------------------- one agent's stream


class Stream:
    """One agent's API calls and what entered its context between them."""

    def __init__(self, agent, paths):
        self.agent = agent
        self.paths = paths
        self.calls = []  # dicts: input, read, write, output, pre (items), brk
        self.by_id = {}
        self.pending = []
        self.tool_uses = {}
        self.brk = False
        self.compactions = 0
        self.items = []  # finished items: cat, label, tokens, carry, tool, agent
        self.carried = collections.Counter()
        self.ci_steps = 0
        self.ci_step_tokens = 0
        self.timestamps = []
        self.branches = collections.Counter()
        self.tickets = []
        self.agent_ids = {}  # sub-agent id -> its type, from the Agent calls that started it
        self.chars_per_token = CHARS_PER_TOKEN

    # -- reading
    def add(self, record):
        kind = record.get("type")
        stamp = record.get("timestamp")
        if isinstance(stamp, str):
            self.timestamps.append(stamp)
        branch = record.get("gitBranch")
        if isinstance(branch, str) and branch and branch != "HEAD":
            self.branches[branch] += 1
        if kind == "assistant":
            self._assistant(record)
        elif kind == "user":
            self._user(record)
        elif kind == "attachment":
            self._attachment(record)
        elif kind == "system" and record.get("subtype") == "compact_boundary":
            self.brk = True
            self.compactions += 1

    def _item(self, cat, label, chars, images=0, tool=False):
        self.pending.append({"cat": cat, "label": label, "chars": chars, "images": images, "tool": tool})

    def _assistant(self, record):
        message = record.get("message") or {}
        for block in message.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                self.tool_uses[block.get("id")] = (block.get("name") or "?", block.get("input"))
        usage = message.get("usage")
        if not isinstance(usage, dict) or message.get("model") == "<synthetic>":
            return
        key = message.get("id") or record.get("requestId") or record.get("uuid")
        numbers = {
            "input": int(usage.get("input_tokens") or 0),
            "read": int(usage.get("cache_read_input_tokens") or 0),
            "write": int(usage.get("cache_creation_input_tokens") or 0),
            "output": int(usage.get("output_tokens") or 0),
        }
        if not any(numbers.values()):
            return
        final = message.get("stop_reason") is not None  # else the usage is a streaming snapshot
        if key in self.by_id:
            call = self.calls[self.by_id[key]]
            for k in ("input", "read", "write"):
                call[k] = numbers[k]
            call["output"] = max(call["output"], numbers["output"])
            call["final"] = call["final"] or final
            return
        numbers.update({"pre": self.pending, "brk": self.brk, "final": final})
        self.pending, self.brk = [], False
        self.by_id[key] = len(self.calls)
        self.calls.append(numbers)

    def _user(self, record):
        content = (record.get("message") or {}).get("content")
        if isinstance(content, str):
            self._ticket(content)
            self._item("prompts", "prompt", len(content))
            return
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_result":
                name, data = self.tool_uses.get(block.get("tool_use_id"), ("?", None))
                self._agent_id(name, data, record.get("toolUseResult"))
                cat, label = classify_tool(name, data, self.paths) if name != "?" else ("other", "unknown tool")
                chars, images = size_of(block.get("content"))
                self._item(cat, label, chars, images, tool=True)
            else:
                if block.get("type") == "text":
                    self._ticket(block.get("text") or "")
                chars, images = size_of([block])
                self._item("prompts", "prompt", chars, images)

    def _agent_id(self, name, data, result):
        if name not in ("Agent", "Task") or not isinstance(result, dict):
            return
        agent_id = result.get("agentId")
        kind = (data or {}).get("subagent_type") if isinstance(data, dict) else None
        if isinstance(agent_id, str) and re.match(r"^[A-Za-z0-9_-]{1,64}$", agent_id):
            self.agent_ids[agent_id] = kind if isinstance(kind, str) and PROGRAM.match(kind) else "general-purpose"

    def _ticket(self, text):
        for pattern in (TICKET_COMMAND, TICKET_TYPED):
            for m in pattern.finditer(text):
                ticket = re.sub(r"\s+", " ", m.group(1)).upper().replace(" CLOSE", " close")
                if ticket not in self.tickets:
                    self.tickets.append(ticket)

    def _attachment(self, record):
        attachment = record.get("attachment") or {}
        rendered = record.get("rendered")
        if rendered:
            chars, images = size_of(rendered)
        elif attachment.get("type") in ("nested_memory", "instructions", "file", "edited_text_file"):
            chars, images = len(json.dumps(attachment.get("content") or attachment.get("files") or "")), 0
        else:
            return
        cat, label = classify_attachment(attachment, self.paths)
        self._item(cat, label, chars, images)

    # -- attribution
    def finish(self):
        """Split every call's input over what it carries (the module docstring says how)."""
        n = len(self.calls)
        starts = []
        previous = None
        for k, call in enumerate(self.calls):
            call["ctx"] = call["input"] + call["read"] + call["write"]
            if previous is None or call["brk"] or call["ctx"] < previous:
                starts.append(k)
            previous = call["ctx"]
        ends = {start: (starts[i + 1] if i + 1 < len(starts) else n) for i, start in enumerate(starts)}
        self.chars_per_token = self._measured_chars_per_token(ends)
        end = n
        for k, call in enumerate(self.calls):
            if k in ends:
                end = ends[k]
                base = call["ctx"]
                estimates = [int(it["chars"] / self.chars_per_token) + it["images"] * IMAGE_TOKENS
                             for it in call["pre"]]
                if sum(estimates) > base:
                    estimates = [e * base // sum(estimates) for e in estimates]
                for it, tokens in zip(call["pre"], estimates):
                    self._finish_item(it, tokens, end - k)
                self.carried["start" if k == 0 else "carryover"] += (base - sum(estimates)) * (end - k)
                continue
            carry = end - k
            delta = call["ctx"] - self.calls[k - 1]["ctx"]
            model = min(self.calls[k - 1]["output"], delta)
            self.carried["model"] += model * carry
            shares, sink = split_growth(delta - model, call["pre"], self.chars_per_token)
            for it, tokens in zip(call["pre"], shares):
                self._finish_item(it, tokens, carry)
            self.carried["unattributed"] += sink * carry
            tools = [it for it in call["pre"] if it["tool"]]
            if tools and all(it["cat"] == "ci" for it in tools):
                self.ci_steps += 1
                self.ci_step_tokens += call["ctx"] + call["output"]
        self.carried = collections.Counter({k: v for k, v in self.carried.items() if v})

    def _measured_chars_per_token(self, starts):
        """Median characters per token over the steps that added one text item of 500+
        characters - beside it at most 2% as much (a token-count reminder), no image, no
        ToolSearch. Fewer than five such steps: CHARS_PER_TOKEN."""
        ratios = []
        for k in range(1, len(self.calls)):
            call = self.calls[k]
            if k in starts or not call["pre"]:
                continue
            it = max(call["pre"], key=lambda item: item["chars"])
            others = sum(item["chars"] for item in call["pre"]) - it["chars"]
            delta = call["ctx"] - self.calls[k - 1]["ctx"]
            rest = delta - min(self.calls[k - 1]["output"], delta)
            if (it["chars"] >= 500 and others <= it["chars"] * 0.02 and rest > 0
                    and not any(item["images"] or item["cat"] == "toolsearch" for item in call["pre"])):
                ratios.append(it["chars"] / rest)
        if len(ratios) < 5:
            return CHARS_PER_TOKEN
        return min(6.0, max(MIN_CHARS_PER_TOKEN, statistics.median(ratios)))

    def _finish_item(self, it, tokens, carry):
        self.carried[it["cat"]] += tokens * carry
        self.items.append({"cat": it["cat"], "label": it["label"], "tokens": tokens, "carry": carry,
                           "tool": it["tool"], "agent": self.agent})

    # -- totals
    def totals(self):
        t = {k: sum(c[k] for c in self.calls) for k in ("input", "read", "write", "output")}
        t["calls"] = len(self.calls)
        t["partial"] = sum(1 for c in self.calls if not c["final"])
        t["input_side"] = t["input"] + t["read"] + t["write"]
        t["total"] = t["input_side"] + t["output"]
        return t


# ---------------------------------------------------------------- sessions


def records(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def first_stamp(path):
    for record in records(path):
        if isinstance(record.get("timestamp"), str):
            return record["timestamp"]
    return ""


def agent_type(transcript, started):
    """The sub-agent's type: its .meta.json, else the Agent call that started it."""
    meta = transcript[: -len(".jsonl")] + ".meta.json"
    try:
        with open(meta, encoding="utf-8") as handle:
            kind = json.load(handle).get("agentType")
    except (OSError, ValueError, AttributeError):
        kind = None
    if isinstance(kind, str) and PROGRAM.match(kind):
        return kind
    name = os.path.basename(transcript)[: -len(".jsonl")]
    return started.get(name.removeprefix("agent-"), "sub-agent")


class Session:
    def __init__(self, sid, mains, subs, paths):
        self.sid = sid
        self.main = Stream("main", paths)
        self.skipped_sidechain = 0
        for part in sorted(mains, key=first_stamp):
            for record in records(part):
                if record.get("isSidechain"):
                    self.skipped_sidechain += 1  # older Claude Code kept sub-agents inline
                    continue
                self.main.add(record)
        self.main.finish()
        self.subs = []
        for path in sorted(subs):
            stream = Stream(agent_type(path, self.main.agent_ids), paths)
            for record in records(path):
                stream.add(record)
            stream.finish()
            if stream.calls:
                self.subs.append(stream)
        stamps = sorted(self.main.timestamps)
        self.start = stamps[0] if stamps else ""
        self.branch = self.main.branches.most_common(1)[0][0] if self.main.branches else ""
        self.tickets = list(self.main.tickets)
        if not self.tickets and self.branch:
            m = TICKET_BRANCH.search(self.branch)
            if m:
                self.tickets = [f"KAN-{m.group(1)} (branch)"]

    def streams(self):
        return [self.main] + self.subs

    def total(self):
        return sum(s.totals()["total"] for s in self.streams())


def project_folders(projects, repo):
    encoded = re.sub(r"[^A-Za-z0-9]", "-", repo)
    folders = []
    for path in sorted(glob.glob(os.path.join(glob.escape(projects), "*"))):
        name = os.path.basename(path)
        if os.path.isdir(path) and (name == encoded or name.startswith(encoded + "--claude-worktrees-")):
            folders.append(path)
    return folders


def discover(folders):
    mains = collections.defaultdict(list)
    subs = collections.defaultdict(list)
    for folder in folders:
        for path in glob.glob(os.path.join(glob.escape(folder), "*.jsonl")):
            mains[os.path.basename(path)[: -len(".jsonl")]].append(path)
        for path in glob.glob(os.path.join(glob.escape(folder), "*", "subagents", "**", "*.jsonl"), recursive=True):
            subs[os.path.relpath(path, folder).split(os.sep)[0]].append(path)
    return {sid: (files, subs.get(sid, [])) for sid, files in mains.items()}


def repo_root():
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return os.getcwd()
    return os.path.dirname(common) if os.path.basename(common) == ".git" else common
