"""KAN-962 PR-6 (Anto's D2 = A, 2026-12-05; ADR-310 as amended): `dealership.is_test_dealership`
marks Nexotec's own test Betrieb, whose manager may then deliver events on demand on staging
(`platform.public.on_demand_delivery`). The mark widens who may start a platform-wide step, so it
has exactly one writer: the test Betrieb's seed, `scripts/seed_test_betrieb.py::_mark_as_test`,
which acts only on the Betrieb it created. No screen and no request can set it: no OpenAPI schema
carries it.

The scan reads `app/`, `scripts/` and `alembic/` as Python and fails on any other write of the
column: an attribute assigned, a keyword argument, a dict key (a literal or the mapped attribute),
`setattr` with its name or with a name that is not a literal in a module that names the column; raw
SQL (a string naming the column in a module whose strings hold an UPDATE, an INSERT or an ALTER,
wherever each sits); and a default other than false (`default`, `server_default`, `insert_default`,
`onupdate`, `server_onupdate`) on the model's declaration or on any call that names the column, as
an argument or a keyword's value (a migration's `sa.Column("is_test_dealership", …)`,
`op.alter_column(…, "is_test_dealership", …)` or `op.alter_column(…, column_name="is_test_dealership",
…)`), which would mark every Betrieb at once; in a module that names the column, such a default on a
column call that names its column through a variable or a constant counts too (it could be this one). The
declaration and the migration's column with a false default write nothing.

Not caught, because the column's name never appears in the module: a name built at run time (an
f-string over parts, `**{CONST: …}`, `table.c[...]`) or imported from elsewhere. The review keeps
those out. Tests may mark a Betrieb; they are not scanned.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
COLUMN = "is_test_dealership"
WRITER = ("scripts/seed_test_betrieb.py", "_mark_as_test")
_RAW_WRITE = re.compile(r"\b(UPDATE|INSERT|ALTER)\b", re.IGNORECASE)
_DEFAULTS = frozenset({"default", "server_default", "insert_default", "onupdate", "server_onupdate"})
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


def _is_false(node: ast.expr) -> bool:
    """`False`, `"false"`, `0` or `false()` / `sa.false()`: the one default the mark may have."""
    if isinstance(node, ast.Constant):
        return node.value is False or node.value in ("false", "0") or (type(node.value) is int and node.value == 0)
    if isinstance(node, ast.Call) and not node.args and not node.keywords:
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        return name == "false"
    return False


def _named_apart(call: ast.Call) -> bool:
    """Whether a column call names its column through a constant or a variable, where a column's name
    goes: `op.alter_column(table, <name>, …)` or its `column_name=` keyword, and `Column(<name>, <type>,
    …)` / `mapped_column(<name>, <type>, …)` (a lone first argument there is the type)."""
    apart = (ast.Name, ast.Attribute, ast.JoinedStr)
    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", None)
    if name == "alter_column":
        named = [*call.args[1:2], *(k.value for k in call.keywords if k.arg == "column_name")]
        return any(isinstance(value, apart) for value in named)
    if name in {"Column", "mapped_column"}:
        return len(call.args) >= 2 and isinstance(call.args[0], apart)
    return False


def _may_name_the_column(call: ast.Call, names_column: bool) -> bool:
    """Whether the call names the column, as an argument or a `column_name=`/`name=` keyword's value, or
    - in a module that spells the column somewhere - names its column through a constant or a variable."""
    values = [*call.args, *(k.value for k in call.keywords if k.arg in {"column_name", "name"})]
    if any(isinstance(value, ast.Constant) and value.value == COLUMN for value in values):
        return True
    return names_column and _named_apart(call)


def _sets_a_default(call: ast.Call) -> bool:
    return any(keyword.arg in _DEFAULTS and not _is_false(keyword.value) for keyword in call.keywords)


def _writes(source: str) -> list[tuple[int, str | None]]:
    """(line, enclosing function) of every write of the column in the module."""

    tree = ast.parse(source)
    skip = _docstrings(tree)
    names_column = COLUMN in source
    held = [
        part
        for part in ast.walk(tree)
        if isinstance(part, ast.Constant) and isinstance(part.value, str) and id(part) not in skip
    ]
    # Raw SQL: the statement and the column's name may sit apart (a constant used in a function).
    raw_sql_module = any(_RAW_WRITE.search(part.value) for part in held)
    found: set[tuple[int, str | None]] = set()

    def visit(node: ast.AST, function: str | None) -> None:
        if isinstance(node, _FUNCTIONS):
            function = node.name
        if (
            raw_sql_module
            and isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skip
            and COLUMN in node.value
        ):
            found.add((node.lineno, function))
        # The model's declaration (`is_test_dealership: Mapped[bool] = mapped_column(…)`) and any call
        # naming the column (`sa.Column("is_test_dealership", …)`, `op.alter_column(…)`): a default other
        # than false marks every Betrieb.
        if isinstance(node, ast.AnnAssign | ast.Assign) and isinstance(node.value, ast.Call):
            targets_declared = node.targets if isinstance(node, ast.Assign) else [node.target]
            declared = any(isinstance(target, ast.Name) and target.id == COLUMN for target in targets_declared)
            if declared and _sets_a_default(node.value):
                found.add((node.lineno, function))
        if isinstance(node, ast.Call) and _sets_a_default(node) and _may_name_the_column(node, names_column):
            found.add((node.lineno, function))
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
    assert _writes("is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default=false())") == []
    assert (
        _writes('op.add_column("dealership", sa.Column("is_test_dealership", sa.Boolean(), server_default=sa.false()))')
        == []
    )
    assert _writes('op.drop_column("dealership", "is_test_dealership")') == []


def test_the_scan_finds_a_default_that_marks_every_betrieb_and_sql_split_across_scopes():
    """Review of PR-6: a migration flipping the default would mark every Betrieb at once."""

    assert _writes("is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default=true())") == [(1, None)]
    assert _writes("is_test_dealership: Mapped[bool] = mapped_column(Boolean, default=True)") == [(1, None)]
    assert _writes('op.alter_column("dealership", "is_test_dealership", server_default=sa.true())') == [(1, None)]
    assert _writes(
        'op.add_column("dealership", sa.Column("is_test_dealership", sa.Boolean(), server_default="true"))'
    ) == [(1, None)]
    split = '_M = "is_test_dealership"\ndef k(db):\n    db.execute(text(f"UPDATE dealership SET {_M} = true"))\n'
    assert _writes(split) == [(1, None)]
    altered = 'def m():\n    op.execute("ALTER TABLE dealership ALTER COLUMN is_test_dealership SET DEFAULT true")\n'
    assert _writes(altered) == [(2, "m")]
    # Re-review of PR-6: the column named by keyword, as Alembic's own signature allows, or through a constant.
    by_keyword = 'op.alter_column(table_name="dealership", column_name="is_test_dealership", server_default=sa.true())'
    assert _writes(by_keyword) == [(1, None)]
    by_constant = 'C = "is_test_dealership"\nop.alter_column("dealership", C, server_default=sa.true())\n'
    assert _writes(by_constant) == [(2, None)]
    # Another column's default in a module that names this one by a literal is not this column's.
    other = 'op.alter_column("dealership", "kind", server_default="dealer")\nop.drop_column("dealership", "is_test_dealership")\n'
    assert _writes(other) == []
    model = "is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default=false())\nflag: Mapped[bool] = mapped_column(Boolean, default=True)\n"
    assert _writes(model) == [], "another column's default, its type the lone argument"
    column = (
        'C = "is_test_dealership"\nop.add_column("dealership", sa.Column(C, sa.Boolean(), server_default=sa.true()))\n'
    )
    assert _writes(column) == [(2, None)]
    assert _names("def f(row):\n    setattr(row, 'is_test_dealership', 1)", "f")
    assert not _names("def f(row, column):\n    setattr(row, column, 1)", "f")
