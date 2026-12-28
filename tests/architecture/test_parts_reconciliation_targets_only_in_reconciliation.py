"""Architecture test (KAN-1141, ADR-107, ADR-162): Parts builds what Aftersales' nightly
reconciliation checks against its `parts_article` table (`app/parts/services/reconciliation_targets.py`).

A builder is an EXISTS over Parts' tables answering about any Betrieb; embedded in a live query it
would read across out of `test_no_cross_context_orm_query.py`'s and the tenant filter's sight. So
this test confines its users: the parts context itself and the `reconciliation.py` modules, which
only report. A new caller is an ADR plus an entry here.

KAN-1389 (ADR-517 (8)): Planning's `list_entry_not_of_dealership` is the same kind of builder over the
planner lists, confined the same way (its owner is the planning context).
"""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_APP = _REPO_ROOT / "app"

# Each builder and the context that owns it.
_OWNER = {"article_not_of_dealership": "app/parts/", "list_entry_not_of_dealership": "app/planning/"}
_BUILDERS = tuple(_OWNER)

_NAMED = {name: re.compile(r"\b" + name + r"\b") for name in _BUILDERS}


def _may_use(name: str, relative: str) -> bool:
    return relative.startswith(_OWNER[name]) or relative.endswith("/reconciliation.py")


def _users_outside_reconciliation(sources: dict[str, str]) -> list[str]:
    """The `app/…` paths, of `sources` (path -> text), that name a builder but may not."""

    return [
        path for path, text in sorted(sources.items())
        if any(pattern.search(text) and not _may_use(name, path) for name, pattern in _NAMED.items())
    ]


def test_the_parts_builders_are_used_only_by_reconciliation():
    offenders = _users_outside_reconciliation(
        {str(path.relative_to(_REPO_ROOT)): path.read_text() for path in sorted(_APP.rglob("*.py"))}
    )

    assert offenders == [], (
        "parts.public's reconciliation builders are for reconciliation only (KAN-1141, ADR-107); "
        f"a new caller needs an ADR and an entry in this test: {offenders}"
    )


def test_every_builder_is_still_used_by_a_reconciliation_module():
    # Not vacuous: each builder this test exists for has its caller.
    text = (_APP / "aftersales" / "reconciliation.py").read_text()
    assert [name for name in _BUILDERS if f"{name}(" not in text] == []


def test_the_guard_reports_a_user_outside_reconciliation():
    # Red before green on synthetic sources.
    assert _users_outside_reconciliation({
        "app/aftersales/services/positions.py": "from app.parts.public import article_not_of_dealership\n",
        "app/parts/services/reconciliation_targets.py": "def article_not_of_dealership(): ...\n",
        "app/aftersales/reconciliation.py": "article_not_of_dealership(model.article_id, model.tenant_id)\n",
        # A longer name is not a use.
        "app/aftersales/services/other.py": "def article_not_of_dealership_label(): ...\n",
        # KAN-1389: Planning's builder, outside reconciliation and in another context's own code.
        "app/aftersales/services/job_needs.py": "from app.planning.public import list_entry_not_of_dealership\n",
        "app/planning/services/list_records.py": "def list_entry_not_of_dealership(): ...\n",
        "app/parts/services/other.py": "list_entry_not_of_dealership\n",
    }) == ["app/aftersales/services/job_needs.py", "app/aftersales/services/positions.py", "app/parts/services/other.py"]
