"""KAN-962 PR-6 (Anto's D2 = A, 2026-12-05; ADR-310 as amended): `dealership.is_test_dealership`
marks Nexotec's own test Betrieb, whose manager may then deliver events on demand on staging
(`platform.public.on_demand_delivery`). The mark widens who may start a platform-wide step, so it
has exactly one writer: the test Betrieb's seed, `scripts/seed_test_betrieb.py::_mark_as_test`,
which acts only on the Betrieb it created. No screen and no request can set it: no OpenAPI schema
carries it.

The guard does not try to tell a write from a read. It pins every place in `app/`, `scripts/` and
`alembic/` that spells the column, and what each spells there (`_PLACES`): a mention anywhere else,
or one more in a place listed, fails until a review has read it and listed it, a read included. A
string in an expression statement (a docstring) is prose and does not count. Beside that, no
statement that spells the column may set a default other than false, since such a default would
mark every Betrieb at once (the model's declaration and the migration sit in places listed, where
the spelling alone would not change).

Not caught: a write that never spells the column, with its name built at run time (`"is_test_" +
"dealership"`). A name read from a request cannot reach it, since no schema carries it. The review
keeps the rest out. Tests may mark a Betrieb; they are not scanned.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
COLUMN = "is_test_dealership"
_FOLDERS = ("app", "scripts", "alembic")
_DEFAULTS = frozenset({"default", "server_default", "insert_default", "onupdate", "server_onupdate"})
_SPELLED = f"string {COLUMN!r}"

# Every place (file, the function or class around it, None for the module) that spells the column,
# with what it spells there, as `_spellings` names it. A place leaves the list when its last mention
# goes. The writer is the only place that stores the mark.
_PLACES: dict[tuple[str, str | None], Counter[str]] = {
    # Adds the column, default false, and drops it again.
    ("alembic/versions/platform/3cbb2f054b6b_kan962_test_dealership_marker.py", "upgrade"): Counter({_SPELLED: 1}),
    ("alembic/versions/platform/3cbb2f054b6b_kan962_test_dealership_marker.py", "downgrade"): Counter({_SPELLED: 1}),
    # Declares it, default false.
    ("app/platform/organisation/models/dealership.py", "Dealership"): Counter({"name (Store)": 1}),
    # Reads it: the rule's one question about the Betrieb.
    ("app/platform/identity/services/on_demand_delivery.py", "_is_active_test_dealership"): Counter(
        {"attribute (Load)": 1}
    ),
    # The writer: reads it, audits before and after, sets it.
    ("scripts/seed_test_betrieb.py", "_mark_as_test"): Counter(
        {"attribute (Load)": 1, "attribute (Store)": 1, _SPELLED: 2}
    ),
}
WRITER = ("scripts/seed_test_betrieb.py", "_mark_as_test")


def _call_name(call: ast.Call) -> str | None:
    return call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", None)


def _is_false(node: ast.expr) -> bool:
    """No default, or false: `None`, `False`, `"false"`, `0`, `false()` / `sa.false()`, `text("false")`."""
    if isinstance(node, ast.Constant):
        return (
            node.value is None
            or node.value is False
            or node.value in ("false", "0")
            or (type(node.value) is int and node.value == 0)
        )
    if isinstance(node, ast.Call):
        name = _call_name(node)
        if name == "false" and not node.args and not node.keywords:
            return True
        if name == "text" and len(node.args) == 1:
            argument = node.args[0]
            return isinstance(argument, ast.Constant) and argument.value in ("false", "0")
    return False


def _spelling(node: ast.AST, prose: set[int]) -> str | None:
    """What a node spells of the column, or None when it spells nothing of it."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and COLUMN in node.value:
        return None if id(node) in prose else f"string {node.value!r}"
    if isinstance(node, ast.Attribute) and node.attr == COLUMN:
        return f"attribute ({type(node.ctx).__name__})"
    if isinstance(node, ast.Name) and node.id == COLUMN:
        return f"name ({type(node.ctx).__name__})"
    if isinstance(node, ast.keyword) and node.arg == COLUMN:
        return "keyword"
    if isinstance(node, ast.arg) and node.arg == COLUMN:
        return "parameter"
    if isinstance(node, ast.alias) and COLUMN in (node.name, node.asname):
        return "import"
    return None


def _sets_a_default(statement: ast.stmt) -> bool:
    return any(
        isinstance(call, ast.Call)
        and any(keyword.arg in _DEFAULTS and not _is_false(keyword.value) for keyword in call.keywords)
        for call in ast.walk(statement)
    )


def _scan(source: str) -> tuple[dict[str | None, Counter[str]], list[int]]:
    """Per place (the innermost function or class, None for the module) what it spells of the
    column; and the lines of the statements spelling it that set a default other than false."""
    tree = ast.parse(source)
    prose = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }
    places: dict[str | None, Counter[str]] = {}
    defaults: set[int] = set()

    def visit(node: ast.AST, place: str | None, statement: ast.stmt | None) -> None:
        if isinstance(node, ast.stmt):
            statement = node
        spelled = _spelling(node, prose)
        if spelled is not None:
            places.setdefault(place, Counter())[spelled] += 1
            if statement is not None and _sets_a_default(statement):
                defaults.add(statement.lineno)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            place = node.name
        for child in ast.iter_child_nodes(node):
            visit(child, place, statement)

    visit(tree, None, None)
    return places, sorted(defaults)


def _unreviewed(path: str, source: str, places: dict[tuple[str, str | None], Counter[str]]) -> list[str]:
    found, defaults = _scan(source)
    problems = [
        f"{path} ({place or 'module'}) spells the mark as {dict(spelled)}, the list says {dict(places.get((path, place), {}))}"
        for place, spelled in found.items()
        if places.get((path, place)) != spelled
    ]
    problems += [f"{path}:{line} sets a default other than false on the mark" for line in defaults]
    return problems


def test_only_the_reviewed_places_spell_the_mark_and_only_the_seed_writes_it():
    problems: list[str] = []
    seen: set[tuple[str, str | None]] = set()
    for folder in _FOLDERS:
        for file in sorted((ROOT / folder).rglob("*.py")):
            source = file.read_text(encoding="utf-8")
            if COLUMN not in source:
                continue  # every spelling holds the column's name as text
            path = file.relative_to(ROOT).as_posix()
            problems += _unreviewed(path, source, _PLACES)
            seen.update((path, place) for place in _scan(source)[0])
    problems += [
        f"{path} ({place}) no longer spells the mark: remove it from _PLACES" for path, place in _PLACES.keys() - seen
    ]
    assert not problems, (
        "The test Betrieb's mark (KAN-962 PR-6, ADR-310) is spelled where no review has listed it. Only the "
        "seed's _mark_as_test writes it; a read goes into _PLACES once reviewed.\n" + "\n".join(problems)
    )
    stores = {
        place for place, spelled in _PLACES.items() if any("Store" in kind or kind == "keyword" for kind in spelled)
    }
    assert stores == {WRITER, ("app/platform/organisation/models/dealership.py", "Dealership")}, (
        "only the writer stores the mark, beside the model's declaration of it"
    )


def _property_names(node: Any) -> set[str]:
    if isinstance(node, list):
        return set().union(*(_property_names(item) for item in node)) if node else set()
    if not isinstance(node, dict):
        return set()
    names = set(node.get("properties", {})) if isinstance(node.get("properties"), dict) else set()
    return names.union(*(_property_names(value) for value in node.values()))


def test_no_request_or_response_carries_the_mark():
    from app.main import app

    names = _property_names(app.openapi())
    assert {"isTestDealership", COLUMN} & names == set(), "the mark is the seed's alone: no schema may carry it"
    assert "mayDeliverEventsOnDemand" in names, "the walk reads the schemas (the session's own flag is there)"


_ALL_REVIEWED: dict[tuple[str, str | None], Counter[str]] = {
    ("planted.py", "reads"): Counter({"attribute (Load)": 1}),
    ("planted.py", "D"): Counter({"name (Store)": 1}),
}


def _planted(source: str) -> list[str]:
    return _unreviewed("planted.py", source, _ALL_REVIEWED)


def test_a_mention_where_no_review_listed_it_fails_whatever_it_does():
    """Every write the reviews of PR-6 found the earlier, pattern-based scan missing, and the reads too."""

    writes = [
        "def f(d):\n    d.is_test_dealership = True\n",
        "def f(db):\n    db.add(Dealership(is_test_dealership=True))\n",
        "def f(db):\n    db.execute(update(Dealership).values({Dealership.is_test_dealership: True}))\n",
        'def f(v):\n    v["is_test_dealership"] = True\n',
        'def f(v):\n    v["is_test_dealership"] |= True\n',
        'def f(v):\n    v.setdefault("is_test_dealership", True)\n',
        'def f(d):\n    setattr(d, "is_test_dealership", True)\n',
        'C = "is_test_dealership"\ndef f(d):\n    setattr(d, C, True)\n',
        "def f(q):\n    q.ordered_values((Dealership.is_test_dealership, True))\n",
        'def f(q):\n    q.values(dict([("is_test_dealership", True)]))\n',
        'def f(q):\n    insert(Dealership).from_select(["id", "is_test_dealership"], q)\n',
        'def f(db, t):\n    db.execute(t.update().values({t.c["is_test_dealership"]: True}))\n',
        'def f(db):\n    db.execute(text("UPDATE dealership SET is_test_dealership = true"))\n',
        'def f(db, m):\n    db.execute(text(f"UPDATE dealership SET is_test_dealership = {m}"))\n',
        'for name in ("x", "is_test_dealership"):\n    op.alter_column("dealership", name, server_default="1")\n',
        'import alembic.op as o\nfor n in ("is_test_dealership",):\n    o.alter_column("dealership", n, server_default="1")\n',
        "def f(is_test_dealership=True):\n    return is_test_dealership\n",
        "from app.x import is_test_dealership\n",
    ]
    for source in writes:
        assert _planted(source), source
    # One more mention in a place listed fails too, and so does a read the list does not hold.
    assert _planted("def reads(d):\n    return d.is_test_dealership or d.is_test_dealership\n")
    assert _planted("def elsewhere(d):\n    return d.is_test_dealership\n")
    # What the list holds passes; prose does not count.
    assert (
        _planted(
            '"""Reads `is_test_dealership`."""\ndef reads(d):\n    """is_test_dealership"""\n    return d.is_test_dealership\n'
        )
        == []
    )
    assert (
        _planted("class D:\n    is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default=false())\n")
        == []
    )


def test_a_default_other_than_false_fails_even_in_a_place_listed():
    """Review of PR-6: a default flipped on the declaration or in a migration would mark every Betrieb."""

    for default in ("server_default=true()", "default=True", 'server_default="true"', "server_default=text('1')"):
        assert _planted(f"class D:\n    is_test_dealership: Mapped[bool] = mapped_column(Boolean, {default})\n"), (
            default
        )
    migration = 'op.add_column("dealership", sa.Column("is_test_dealership", sa.Boolean(), server_default=sa.{}()))\n'
    places = {("planted.py", None): Counter({_SPELLED: 1})}
    assert _unreviewed("planted.py", migration.format("false"), places) == []
    assert _unreviewed("planted.py", migration.format("true"), places) == [
        "planted.py:1 sets a default other than false on the mark"
    ]
    for falsy in ("server_default=false()", "default=None", 'server_default="0"', "server_default=sa.text('false')"):
        assert _planted(f"class D:\n    is_test_dealership: Mapped[bool] = mapped_column(Boolean, {falsy})\n") == [], (
            falsy
        )
