"""Architecture test (KAN-1141, ADR-107, ADR-162): Parts builds what Aftersales' nightly
reconciliation checks against its `parts_article` table (`app/parts/services/reconciliation_targets.py`).

A builder is an EXISTS over Parts' tables answering about any Betrieb; embedded in a live query it
would read across out of `test_no_cross_context_orm_query.py`'s and the tenant filter's sight. So
this test confines its users: the parts context itself and the `reconciliation.py` modules, which
only report. A new caller is an ADR plus an entry here.
"""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_APP = _REPO_ROOT / "app"

_BUILDERS = ("article_not_of_dealership",)

_NAMED = re.compile(r"\b(" + "|".join(_BUILDERS) + r")\b")


def _may_use_them(relative: str) -> bool:
    return relative.startswith("app/parts/") or relative.endswith("/reconciliation.py")


def _users_outside_reconciliation(sources: dict[str, str]) -> list[str]:
    """The `app/…` paths, of `sources` (path -> text), that name a builder but may not."""

    return [path for path, text in sorted(sources.items()) if _NAMED.search(text) and not _may_use_them(path)]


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
    }) == ["app/aftersales/services/positions.py"]
