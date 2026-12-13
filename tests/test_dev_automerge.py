"""KAN-1095: scripts/dev/automerge decides which PRs merge themselves - tooling, tests, comments and
documents only, default-deny - and proves a Python change comments-only by its syntax tree."""

import importlib.machinery
import importlib.util
import json
import pathlib
import subprocess

import pytest

_SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "dev" / "automerge"


@pytest.fixture(scope="module")
def am():
    loader = importlib.machinery.SourceFileLoader("dev_automerge", str(_SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("dev_automerge", loader))
    loader.exec_module(module)
    return module


@pytest.mark.parametrize("path", [
    ".claude/skills/ticket/SKILL.md", ".claude/rules/tests.md", ".claude/agents/reviewer.md",
    ".github/pull_request_template.md", "scripts/dev/overlap", "scripts/dev/bootstrap", "scripts/rule_budget.py",
    "tests/test_x.py", "tests/contact/test_y.py", "Makefile", "CLAUDE.md", "README.md",
    "frontend/apps/dms/src/pages/ContactsPage.test.tsx", "frontend/packages/ui-kit/src/datagrid/x.test.ts",
    "frontend/apps/dms/src/test/fakeBackend.ts",
])
def test_tooling_tests_and_documents_merge_themselves(am, path):
    assert am.path_rule(path) == "self"


@pytest.mark.parametrize("path", [
    "alembic/versions/contact/abc_x.py", "alembic.ini", "render.yaml", "Dockerfile", "docker-compose.yml",
    "pyproject.toml", "frontend/apps/dms/package.json", "frontend/package-lock.json",
    "frontend/apps/dms/src/pages/ContactsPage.tsx", "frontend/apps/dms/src/i18n/de.json",
    "frontend/apps/dms/src/i18n/locale.test.ts",  # a locale folder waits, whatever the file
    "scripts/seed_test_betrieb.py",  # Render's start command runs it - no tooling rule names it
    "frontend/apps/dms/vite.config.ts", ".env.example", "some/new/file.txt",
    # the gates themselves wait (Anto, 2026-12-13), and so do the rulings and the licence notices
    ".claude/hooks/nexotec_hooks.py", ".claude/settings.json", ".github/workflows/pr.yml", "scripts/dev/check",
    "scripts/dev/gate", "scripts/dev/automerge", "tests/architecture/test_x.py", "THIRD_PARTY_NOTICES.md",
    # Markdown self-merges at the root or under a self-merging path, never inside the SPA or app/
    "frontend/apps/dms/src/help/intro.md", "app/contact/README.md", "docs/a/b.md",
])
def test_what_can_reach_a_dealer_waits(am, path):
    assert am.path_rule(path) in ("waits", "python")
    assert am.path_rule(path) != "self"


def test_app_python_is_judged_by_its_diff(am):
    assert am.path_rule("app/core/config.py") == "python"
    assert am.path_rule("scripts/backfill_vehicle_stock_holding.py") == "python"


OLD = '''"""Module doc."""
import os


def f(x):
    """Old doc."""
    # old comment
    return x + 1
'''


@pytest.mark.parametrize(("new", "only"), [
    (OLD.replace("# old comment", "# new comment"), True),
    (OLD.replace("Old doc.", "New doc, longer."), False),  # a docstring can surface in OpenAPI
    (OLD.replace("Module doc.", "Another module doc."), False),
    (OLD.replace("    return x + 1", "    return (\n        x + 1\n    )"), True),  # layout only
    (OLD.replace("x + 1", "x + 2"), False),
    (OLD.replace("import os", "import sys"), False),
    (OLD.replace('    """Old doc."""\n', ""), False),  # a docstring removed changes the body
    (OLD.replace('"""Old doc."""', '"Old doc." + "x"'), False),  # an expression, not a docstring
    (OLD + "\nx = 1\n", False),
    ("def broken(:\n", False),
])
def test_comments_only_is_proved_by_the_syntax_tree(am, new, only):
    assert am.comments_only(OLD, new) is only


def test_an_added_or_deleted_file_is_not_a_comment_change(am):
    assert am.comments_only(None, OLD) is False
    assert am.comments_only(OLD, None) is False


@pytest.fixture()
def repo(tmp_path, am, monkeypatch):
    def run(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=tmp_path, check=True, capture_output=True)

    def put(rel, text):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    run("init", "-q", "-b", "main")
    put("app/core/config.py", OLD)
    put("app/x.py", OLD)
    put("tests/test_a.py", "def test_a():\n    pass\n")
    put("scripts/dev/automerge", _SCRIPT.read_text())  # the rule at the merge base
    run("add", "-A")
    run("commit", "-q", "-m", "base")
    run("checkout", "-q", "-b", "work")
    monkeypatch.setattr(am, "ROOT", str(tmp_path))
    return run, put


def test_a_branch_of_tests_and_comments_merges_itself(am, repo):
    run, put = repo
    put("tests/test_a.py", "def test_a():\n    assert True\n")
    put("app/core/config.py", OLD.replace("# old comment", "# corrected comment"))
    run("commit", "-qam", "w")
    result = am.classify("main")
    assert am.self_merging(result), result
    assert ("app/core/config.py", "self", "comments and layout only (syntax tree unchanged)") in result


def test_one_line_of_app_code_makes_the_branch_wait(am, repo):
    run, put = repo
    put("tests/test_a.py", "def test_a():\n    assert True\n")
    put("app/x.py", OLD.replace("x + 1", "x + 2"))
    run("commit", "-qam", "w")
    result = am.classify("main")
    assert not am.self_merging(result)
    assert ("app/x.py", "waits", "Python code that can reach a dealer") in result


def test_a_rename_out_of_app_counts_both_paths(am, repo):
    run, _put = repo
    run("mv", "app/x.py", "tests/x_moved.py")
    run("commit", "-qm", "w")
    result = {p: v for p, v, _ in am.classify("main")}
    assert result == {"app/x.py": "waits", "tests/x_moved.py": "self"}  # a deleted app file is not a comment


def test_an_empty_diff_is_not_self_merging(am):
    assert am.self_merging([]) is False


def test_enable_refuses_a_waiting_pr_before_asking_github(am, monkeypatch, capsys):
    monkeypatch.setattr(am, "classify", lambda base: [("app/x.py", "waits", "Python code that can reach a dealer")])
    monkeypatch.setattr(am, "gh", lambda *a: pytest.fail("GitHub was asked about a PR that waits"))
    assert am.cmd_enable("7", "origin/main") == 1
    assert "waits for Anto's merge" in capsys.readouterr().out


def test_enable_refuses_an_incomplete_handover(am, monkeypatch, capsys):
    monkeypatch.setattr(am, "classify", lambda base: [("tests/a.py", "self", "tooling, test or document")])
    monkeypatch.setattr(am, "handover_complete", lambda: (False, "Hand-over: would BLOCK: review"))
    monkeypatch.setattr(am, "gh", lambda *a: pytest.fail("GitHub was asked before the hand-over was complete"))
    assert am.cmd_enable("7", "origin/main") == 1
    assert "hand-over is not complete" in capsys.readouterr().out


def test_enable_marks_ready_and_turns_on_auto_merge(am, monkeypatch):
    calls = []
    head = "a" * 40
    monkeypatch.setattr(am, "classify", lambda base: [("tests/a.py", "self", "tooling, test or document")])
    monkeypatch.setattr(am, "handover_complete", lambda: (True, "Hand-over: complete for the last push"))
    monkeypatch.setattr(am, "git", lambda *a: (0, head + "\n"))

    def fake_gh(*args):
        calls.append(args)
        if len(args) == 1:
            return 0, json.dumps({"state": "open", "draft": True, "head": {"sha": head}, "base": {"ref": "main"}}), ""
        return 0, "{}", ""
    monkeypatch.setattr(am, "gh", fake_gh)
    assert am.cmd_enable("7", "origin/main") == 0
    assert calls[1] == ("-X", "POST", "repos/amrvelj/nexotec/pulls/7/ccr/ready_for_review")
    assert calls[2] == ("-X", "PUT", "repos/amrvelj/nexotec/pulls/7/ccr/auto_merge", "-f", "merge_method=merge")


def test_enable_refuses_a_pr_whose_head_is_not_this_checkout(am, monkeypatch, capsys):
    monkeypatch.setattr(am, "classify", lambda base: [("tests/a.py", "self", "tooling, test or document")])
    monkeypatch.setattr(am, "handover_complete", lambda: (True, "Hand-over: complete for the last push"))
    monkeypatch.setattr(am, "git", lambda *a: (0, "b" * 40 + "\n"))
    calls = []

    def fake_gh(*args):
        calls.append(args)
        return 0, json.dumps({"state": "open", "draft": False, "head": {"sha": "a" * 40}, "base": {"ref": "main"}}), ""
    monkeypatch.setattr(am, "gh", fake_gh)
    assert am.cmd_enable("7", "origin/main") == 1
    assert len(calls) == 1, "auto-merge was asked for a head this checkout did not push"


def test_the_rule_at_the_merge_base_judges_not_the_branch_copy(am, repo, tmp_path):
    run, put = repo
    widened = _SCRIPT.read_text().replace('    "tests/*",\n', '    "tests/*",\n    "app/*",\n', 1)
    assert widened != _SCRIPT.read_text()
    put("scripts/dev/automerge", widened)
    put("app/x.py", OLD.replace("x + 1", "x + 2"))
    run("commit", "-qam", "widen the rule and change app code")
    result = {p: v for p, v, _ in am.classify("main")}
    assert result == {"app/x.py": "waits", "scripts/dev/automerge": "waits"}, result


def test_with_no_rule_at_the_merge_base_everything_waits(am, tmp_path, monkeypatch):
    def run(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=tmp_path, check=True, capture_output=True)
    run("init", "-q", "-b", "main")
    (tmp_path / "README.md").write_text("a\n")
    run("add", "-A")
    run("commit", "-qm", "base")
    run("checkout", "-q", "-b", "work")
    (tmp_path / "README.md").write_text("b\n")
    run("commit", "-qam", "doc")
    monkeypatch.setattr(am, "ROOT", str(tmp_path))
    assert am.classify("main") == [("README.md", "waits", "no self-merging rule at the merge base")]


def test_the_handover_counts_as_complete_when_an_earlier_stop_left_it_open(am, monkeypatch):
    class Done:
        stdout = "Check    : pass\nHand-over: OPEN since 2026-12-13T10:00 - complete for the last push\n"
        stderr = ""
    monkeypatch.setattr(am.subprocess, "run", lambda *a, **k: Done())
    assert am.handover_complete()[0] is True
    Done.stdout = "Hand-over: would BLOCK:\n  - review: complete for the last push is not said here\n"
    assert am.handover_complete()[0] is False


def test_disarm_turns_auto_merge_off(am, monkeypatch):
    calls = []
    monkeypatch.setattr(am, "gh", lambda *a: calls.append(a) or (0, "", ""))
    assert am.cmd_disarm("7") == 0
    assert calls == [("-X", "DELETE", "repos/amrvelj/nexotec/pulls/7/ccr/auto_merge")]


def test_a_dangling_base_option_prints_the_usage(am, capsys):
    assert am.main(["check", "--base"]) == 2
    assert "automerge check" in capsys.readouterr().err


def test_a_narrower_rule_at_the_merge_base_holds_back_what_the_branch_copy_lets_through(am, tmp_path, monkeypatch):
    """The checkout's own rule would let a test change merge itself; the merge base's copy, without
    `tests/*`, does not - and the merge base's copy decides."""
    def run(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], cwd=tmp_path, check=True, capture_output=True)
    narrower = _SCRIPT.read_text().replace('    "tests/*",\n', "", 1)
    assert narrower != _SCRIPT.read_text()
    (tmp_path / "scripts" / "dev").mkdir(parents=True)
    (tmp_path / "scripts" / "dev" / "automerge").write_text(narrower)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_t.py").write_text("def test_t():\n    pass\n")
    run("init", "-q", "-b", "main")
    run("add", "-A")
    run("commit", "-qm", "base")
    run("checkout", "-q", "-b", "work")
    (tmp_path / "tests" / "test_t.py").write_text("def test_t():\n    assert True\n")
    run("commit", "-qam", "a test changes")
    monkeypatch.setattr(am, "ROOT", str(tmp_path))
    mb = am.merge_base("main", "HEAD")
    assert am.classify_here(mb, "HEAD")[0][1] == "self"  # the checkout's own rule would let it through
    assert [v for _, v, _ in am.classify("main")] == ["waits"]
