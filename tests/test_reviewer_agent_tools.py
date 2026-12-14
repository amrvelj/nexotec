"""KAN-317: the reviewer reads Notion wherever it runs, and only reads it.

The Notion connector's tools are named `mcp__claude_ai_Notion__…` on the Mac and in the
desktop app and `mcp__Notion__…` in a cloud session (KAN-640). A reviewer whose `tools:` line
names one server only starts in the other with no Notion tool at all — it cannot read the
ticket or the ADR a change is built against. These tests hold `.claude/agents/reviewer.md` to
the servers the hooks know (`NOTION_SERVERS`), each with the three read tools, and to no Notion
tool the hooks would count as a write; the pre-notion hook denies the reviewer every write as
well (its selftest covers both servers).
"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REVIEWER = ROOT / ".claude" / "agents" / "reviewer.md"
READ_TOOLS = ("notion-fetch", "notion-search", "notion-query-data-sources")


def _hooks():
    spec = importlib.util.spec_from_file_location("nexotec_hooks_for_reviewer_test", ROOT / ".claude" / "hooks" / "nexotec_hooks.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reviewer_tools() -> list[str]:
    text = REVIEWER.read_text(encoding="utf-8")
    front = text.split("---", 2)[1]
    line = next(line for line in front.splitlines() if line.startswith("tools:"))
    return [tool.strip() for tool in line.removeprefix("tools:").split(",") if tool.strip()]


def test_the_reviewer_has_the_notion_read_tools_under_every_server_name() -> None:
    hooks = _hooks()
    tools = set(_reviewer_tools())
    missing = [f"{server}__{tool}" for server in hooks.NOTION_SERVERS for tool in READ_TOOLS
               if f"{server}__{tool}" not in tools]
    assert missing == [], f"reviewer.md lacks {missing}: a reviewer started there cannot read Notion"


def test_the_reviewer_holds_no_notion_write_tool() -> None:
    hooks = _hooks()
    writes = [tool for tool in _reviewer_tools()
              if hooks.notion_tool(tool) and not hooks.notion_tool(tool).startswith(hooks.NOTION_READ_PREFIXES)]
    assert writes == []
    for server in hooks.NOTION_SERVERS:
        decision = hooks.notion_decision({"tool_name": f"{server}__notion-update-page", "agent_type": "reviewer"})
        assert decision is not None and decision[0] == "deny", server
