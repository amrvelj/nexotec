"""Alembic chain structure (PR-3, ADR-015): one branch per bounded context,
all forked from the same frozen trunk revision. Pure static analysis of
the migration files via ScriptDirectory — no database needed, so this runs
in both lanes. Guards against the chain structure being silently undone
(heads accidentally merged back together, a branch root deleted, a new
revision landing on the wrong parent) without anyone noticing until a
deploy silently skips a context.
"""

from alembic.config import Config
from alembic.script import ScriptDirectory

_TRUNK_HEAD = "b36486886126"  # last revision before the PR-3 split
_EXPECTED_BRANCH_LABELS = {
    "core", "platform", "customer", "vehicle", "sales", "inventory", "valuation", "integration", "reporting",
    "planning", "aftersales", "parts", "finance", "worktime",
}


def _script_directory() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config("alembic.ini"))


def test_exactly_one_head_per_expected_context():
    script = _script_directory()
    heads = script.get_heads()

    labels_by_head = {head: script.get_revision(head).branch_labels for head in heads}
    all_labels = {label for labels in labels_by_head.values() for label in labels}

    assert all_labels == _EXPECTED_BRANCH_LABELS
    # Alembic gives a revision every label of every branch it descends from, so
    # a merge across two contexts carries two labels whether or not its parents
    # were heads (KAN-974: an in-chain merge revision carries its own only).
    assert all(len(labels) == 1 for labels in labels_by_head.values()), (
        f"a head belongs to more than one context branch: {labels_by_head}"
    )
    assert len(heads) == len(_EXPECTED_BRANCH_LABELS), (
        "expected exactly one head per context branch — a merge or a stray "
        f"revision changed the count: {labels_by_head}"
    )


def test_every_context_branch_forks_from_the_same_frozen_trunk_revision():
    script = _script_directory()

    for head in script.get_heads():
        revision = script.get_revision(head)
        # Walk down each branch's own ancestry until it reaches the trunk
        # head — true immediately for these five today (each is a direct
        # child of it), and stays true as a context's chain grows, since
        # the trunk head must still appear somewhere in that ancestry.
        # A merge revision inside one context's chain (KAN-974) has several
        # parents: every one of them must reach the trunk head too. A merge
        # across two contexts fails the one-label-per-head check above.
        _assert_reaches_trunk(script, head, revision, revision, frozenset(), set())


def _assert_reaches_trunk(script, head, revision, current, path: frozenset[str], done: set[str]) -> None:
    """Every parent of `current` (several for a merge revision) reaches the
    frozen trunk head, with no revision met twice on one path (a cycle)."""
    if current.revision == _TRUNK_HEAD or current.revision in done:
        return
    assert current.revision not in path, f"cycle detected walking down from {head}"
    assert current.down_revision is not None, (
        f"{head} ({revision.branch_labels}) walked past <base> without "
        f"passing through the frozen trunk head {_TRUNK_HEAD}"
    )
    parents = current.down_revision if isinstance(current.down_revision, tuple) else (current.down_revision,)
    for parent in parents:
        _assert_reaches_trunk(script, head, revision, script.get_revision(parent), path | {current.revision}, done)
    done.add(current.revision)
