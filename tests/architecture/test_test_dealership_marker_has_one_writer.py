"""KAN-962 PR-6 (Anto's D2 = A, 2026-12-05; ADR-310 as amended): `dealership.is_test_dealership`
marks Nexotec's own test Betrieb, whose manager may then deliver events on demand on staging
(`platform.public.on_demand_delivery`). The mark widens who may start a platform-wide step, so it
has exactly one writer: the test Betrieb's seed, `scripts/seed_test_betrieb.py::_mark_as_test`,
which acts only on the Betrieb it created. No screen and no request can set it: no OpenAPI schema
carries it.

The scan reads `app/`, `scripts/` and `alembic/` as Python and fails on any other write of the
column: an attribute assigned, a keyword argument, a dict key (a literal or the mapped attribute),
`setattr` with its name or with a name that is not a literal in a module that names the column, and
raw SQL (a string naming the column where the strings of the same function hold an UPDATE or an
INSERT). The model's declaration and the migration's `sa.Column("is_test_dealership", …)` declare
it and write nothing. Tests may mark a Betrieb; they are not scanned.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
COLUMN = "is_test_dealership"
WRITER = ("scripts/seed_test_betrieb.py", "_mark_as_test")
_RAW_WRITE = re.compile(r"\b(UPDATE|INSERT)\b", re.IGNORECASE)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# A `setattr` whose name is not a literal, in a module that names the column, decided one by one; an
# entry loses its allowance the moment its function names the column.
_INDIRECT_ALLOWED = {
    # The seed hands its system writes to the Geschäftsführer: `created_by` and `updated_by` only.
    ("scripts/seed_test_betrieb.py", "_hand_over"),
}


def _docstrings(tree: ast.AST) -> set[int]:
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def _writes(source: str) -> list[tuple[int, str | None]]:
    """(line, enclosing function) of every write of the column in the module."""

    tree = ast.parse(source)
    skip = _docstrings(tree)
    names_column = COLUMN in source
    found: set[tuple[int, str | None]] = set()

    def strings(nodes: list[ast.AST]) -> list[ast.Constant]:
        return [
            part
            for node in nodes
            for part in ast.walk(node)
            if isinstance(part, ast.Constant) and isinstance(part.value, str) and id(part) not in skip
        ]

    def raw_sql(scope: list[ast.AST], function: str | None) -> None:
        held = strings(scope)
        if any(_RAW_WRITE.search(s.value) for s in held):
            found.update((s.lineno, function) for s in held if COLUMN in s.value)

    def visit(node: ast.AST, function: str | None) -> None:
        if isinstance(node, _FUNCTIONS):
            function = node.name
            raw_sql([node], function)
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AugAssign | ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        for target in targets:
            if any(isinstance(part, ast.Attribute) and part.attr == COLUMN for part in ast.walk(target)):
                found.add((node.lineno, function))
        if isinstance(node, ast.Call):
            if any(keyword.arg == COLUMN for keyword in node.keywords):
                found.add((node.lineno, function))
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if name in {"setattr", "__setattr__"}:
                position = 1 if isinstance(node.func, ast.Name) else 0
                if len(node.args) > position:
                    arg = node.args[position]
                    if (isinstance(arg, ast.Constant) and arg.value == COLUMN) or (
                        not isinstance(arg, ast.Constant) and names_column
                    ):
                        found.add((node.lineno, function))
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if (isinstance(key, ast.Constant) and key.value == COLUMN) or (
                    isinstance(key, ast.Attribute) and key.attr == COLUMN
                ):
                    found.add((node.lineno, function))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    raw_sql([n for n in tree.body if not isinstance(n, (*_FUNCTIONS, ast.ClassDef))], None)
    visit(tree, None)
    return sorted(found, key=lambda item: (item[0], item[1] or ""))


def test_only_the_test_betriebs_seed_writes_the_mark():
    offenders: list[str] = []
    writer_seen = False
    for folder in ("app", "scripts", "alembic"):
        for file in sorted((ROOT / folder).rglob("*.py")):
            source = file.read_text(encoding="utf-8")
            if COLUMN not in source:
                continue
            relative = file.relative_to(ROOT).as_posix()
            lines = source.splitlines()
            for lineno, function in _writes(source):
                if (relative, function) == WRITER:
                    writer_seen = True
                    continue
                line = lines[lineno - 1]
                if (relative, function) in _INDIRECT_ALLOWED and "setattr(" in line and not _names(source, function):
                    continue
                offenders.append(f"{relative}:{lineno} ({function or 'module'}): {lines[lineno - 1].strip()}")
    assert writer_seen, "_mark_as_test no longer writes the mark: the scan is looking at the wrong writer"
    assert not offenders, (
        "A second writer of the test Betrieb's mark (KAN-962 PR-6): only the test Betrieb's seed sets it.\n"
        + "\n".join(offenders)
    )


def _function(source: str, name: str | None) -> ast.AST | None:
    return next((n for n in ast.walk(ast.parse(source)) if isinstance(n, _FUNCTIONS) and n.name == name), None)


def _names(source: str, function: str | None) -> bool:
    """Whether the function holds the column's name in any string: an indirect `setattr` there may
    write it, and the allowance no longer holds."""
    node = _function(source, function)
    return node is not None and any(
        isinstance(part, ast.Constant) and isinstance(part.value, str) and COLUMN in part.value
        for part in ast.walk(node)
    )


def test_the_indirect_writes_allowed_still_exist():
    for path, function in _INDIRECT_ALLOWED:
        node = _function((ROOT / path).read_text(encoding="utf-8"), function)
        assert node is not None and "setattr(" in ast.unparse(node), f"{path}::{function}: remove the entry"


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


PLANTED = '''
"""A docstring may say «UPDATE dealership SET is_test_dealership» - prose, not SQL."""
_MARK = "UPDATE dealership SET is_test_dealership = true"
def a(d):
    d.is_test_dealership = True
def b(db):
    db.add(Dealership(is_test_dealership=True))
def c(db):
    db.execute(update(Dealership).values({Dealership.is_test_dealership: True}))
def d(db):
    db.execute(update(Dealership).values({"is_test_dealership": True}))
def e(d):
    setattr(d, "is_test_dealership", True)
def f(d):
    """Reads only: update nothing."""
    return d.is_test_dealership and select(Dealership).where(Dealership.is_test_dealership.is_(True))
def g(db):
    db.execute(text("UPDATE dealership SET is_test_dealership = true WHERE id = :id"))
def h(d, column):
    setattr(d, column, True)
def i(d):
    d.__setattr__("is_test_dealership", True)
'''


def test_the_scan_finds_each_kind_of_write():
    """The guard proved red: each write in a planted module is found (the module-level SQL as
    `None`), the reads and the docstring are not."""

    assert {function for _, function in _writes(PLANTED)} == {None, "a", "b", "c", "d", "e", "g", "h", "i"}
    assert _writes("is_test_dealership: Mapped[bool] = mapped_column(Boolean)") == []
    assert _writes('op.add_column("dealership", sa.Column("is_test_dealership", sa.Boolean()))') == []
    assert _names("def f(row):\n    setattr(row, 'is_test_dealership', 1)", "f")
    assert not _names("def f(row, column):\n    setattr(row, column, 1)", "f")
