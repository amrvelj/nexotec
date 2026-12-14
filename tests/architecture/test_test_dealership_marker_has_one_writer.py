"""KAN-962 PR-6 (Anto's D2 = A, 2026-12-05; ADR-310 as amended): `dealership.is_test_dealership`
marks Nexotec's own test Betrieb, whose manager may then deliver events on demand on staging
(`platform.public.on_demand_delivery`). The mark widens who may start a platform-wide step, so it
has exactly one writer: the test Betrieb's seed, `scripts/seed_test_betrieb.py::_mark_as_test`,
which acts only on the Betrieb it created. No screen and no request can set it: no OpenAPI schema
carries it.

The scan reads every module of `app/`, `scripts/` and `alembic/` that spells the column's name and
fails on any other write of it:

- an attribute assigned, or a keyword argument named after the column;
- a dict key that is the column's name, a name assigned it (`C = "is_test_dealership"`, directly or
  through another such name), or the mapped attribute;
- `setattr` with the column's name, or with any name that is not a literal (one function allowed by
  name, `_INDIRECT_ALLOWED`, until it names the column);
- raw SQL: a string naming the column in a module whose strings hold an UPDATE, an INSERT or an
  ALTER, wherever each sits;
- a default other than false (`default`, `server_default`, `insert_default`, `onupdate`,
  `server_onupdate`; none and false are no default), which would mark every Betrieb at once: on the
  model's declaration of the column; on a column call (`Column`, `mapped_column`, `alter_column`,
  a batch's too) unless a string literal where the column's name goes shows it is another column (a
  loop variable, a tuple, a constant or a parameter shows nothing, so it counts); and on any other
  call that names the column, or a name assigned it, in an argument or a keyword.

Not caught: a module that never spells the column (a name built at run time, or imported from another
module), and in one that does, a dict keyed by the name held any other way (a class attribute, a loop
variable). The review keeps those out. Tests may mark a Betrieb; they are not scanned.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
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


def _call_name(call: ast.Call) -> str | None:
    return call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", None)


def _where_its_column_is_named(call: ast.Call) -> ast.expr | None:
    """For a column call, what stands where the column's name goes; None for any other call."""
    for keyword in call.keywords:
        if keyword.arg in {"name", "column_name"}:
            return keyword.value
    name = _call_name(call)
    if name in {"Column", "mapped_column"}:
        return call.args[0] if call.args else ast.Constant(value=None)
    if name == "alter_column":
        on_op = isinstance(call.func, ast.Attribute) and getattr(call.func.value, "id", None) == "op"
        position = 1 if on_op else 0  # `op.alter_column(table, column, …)`; a batch's `alter_column(column, …)`
        return call.args[position] if len(call.args) > position else ast.Constant(value=None)
    return None


def _another_columns(call: ast.Call) -> bool:
    """Whether a string literal where the column's name goes shows the call is for another column."""
    named = _where_its_column_is_named(call)
    return isinstance(named, ast.Constant) and isinstance(named.value, str) and named.value != COLUMN


def _bound_to_the_column(tree: ast.AST) -> frozenset[str]:
    """The names the module binds to the column's name, directly or through another such name."""
    bound: set[str] = set()
    while True:
        before = len(bound)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
                value = node.value
                holds = (isinstance(value, ast.Constant) and value.value == COLUMN) or (
                    isinstance(value, ast.Name) and value.id in bound
                )
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if holds:
                    bound.update(target.id for target in targets if isinstance(target, ast.Name))
        if len(bound) == before:
            return frozenset(bound)


def _names_the_column(call: ast.Call, refers: Callable[[ast.AST], bool]) -> bool:
    """Whether the call names the column in an argument or in a keyword other than a default."""
    values = [*call.args, *(keyword.value for keyword in call.keywords if keyword.arg not in _DEFAULTS)]
    return any(refers(value) for value in values)


def _sets_a_default(call: ast.Call) -> bool:
    return any(keyword.arg in _DEFAULTS and not _is_false(keyword.value) for keyword in call.keywords)


def _writes(source: str) -> list[tuple[int, str | None]]:
    """(line, enclosing function) of every write of the column in the module."""

    tree = ast.parse(source)
    skip = _docstrings(tree)
    names_column = COLUMN in source
    bound = _bound_to_the_column(tree)

    def refers(node: ast.AST) -> bool:
        return (isinstance(node, ast.Constant) and node.value == COLUMN) or (
            isinstance(node, ast.Name) and node.id in bound
        )

    held = [
        part
        for part in ast.walk(tree)
        if isinstance(part, ast.Constant) and isinstance(part.value, str) and id(part) not in skip
    ]
    # Raw SQL: the statement and the column's name may sit apart (a constant used in a function).
    raw_sql_module = any(_RAW_WRITE.search(part.value) for part in held)
    found: set[tuple[int, str | None]] = set()
    declarations: set[int] = set()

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
        # naming the column (`sa.Column(…)`, `op.alter_column(…)`, a batch's `alter_column(…)`): a
        # default other than false marks every Betrieb.
        if isinstance(node, ast.AnnAssign | ast.Assign) and isinstance(node.value, ast.Call):
            targets_declared = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {target.id for target in targets_declared if isinstance(target, ast.Name)}
            if names:
                declarations.add(id(node.value))  # the attribute's own name says which column it is
                if COLUMN in names and _sets_a_default(node.value):
                    found.add((node.lineno, function))
        if isinstance(node, ast.Call) and _sets_a_default(node) and id(node) not in declarations:
            column_call = _where_its_column_is_named(node) is not None
            if (column_call and not _another_columns(node)) or _names_the_column(node, refers):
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
                    if refers(arg) or (not isinstance(arg, ast.Constant) and names_column):
                        found.add((node.lineno, function))
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if key is not None and (refers(key) or (isinstance(key, ast.Attribute) and key.attr == COLUMN)):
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
    """Whether the function holds the column's name in any string, or a name the module assigned it:
    an indirect `setattr` there may write it, and the allowance no longer holds."""
    node = _function(source, function)
    bound = _bound_to_the_column(ast.parse(source))
    return node is not None and any(
        (isinstance(part, ast.Constant) and isinstance(part.value, str) and COLUMN in part.value)
        or (isinstance(part, ast.Name) and part.id in bound)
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
    model = (
        "is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default=false())\n"
        "flag: Mapped[bool] = mapped_column(Boolean, default=True)\n"
        'owner: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("a.id"), default=uuid7)\n'
    )
    assert _writes(model) == [], "another column's default in the module that declares the mark"
    column = (
        'C = "is_test_dealership"\nop.add_column("dealership", sa.Column(C, sa.Boolean(), server_default=sa.true()))\n'
    )
    assert _writes(column) == [(2, None)]
    # Second re-review: the batch form (the column first), `name=` through a constant, a column without
    # a type, a constant bound through another, and a dict keyed by a constant.
    const = 'C = "is_test_dealership"\n'
    batch = 'with op.batch_alter_table("dealership") as b:\n    b.alter_column(C, server_default=sa.true())\n'
    assert _writes(const + batch) == [(3, None)]
    assert _writes(const + "sa.Column(name=C, type_=sa.Boolean(), server_default=sa.true())\n") == [(2, None)]
    assert _writes(const + "sa.Column(C, server_default=sa.true())\n") == [(2, None)]
    assert _writes(const + "D = C\nop.alter_column('dealership', D, server_default='true')\n") == [(3, None)]
    assert _writes(const + "def f(db):\n    db.execute(update(Dealership).values({C: True}))\n") == [(3, "f")]
    # Third review: a column call whose column is not shown, by a literal, to be another one counts.
    spelled = '"""is_test_dealership"""\nX = "is_test_dealership"\n'
    looped = (
        'for name in ("x", "is_test_dealership"):\n    op.alter_column("dealership", name, server_default="true")\n'
    )
    assert _writes(looped) == [(2, None)]
    added = 'for n in ("is_test_dealership",):\n    op.add_column("dealership", sa.Column(n, sa.Boolean(), server_default=sa.true()))\n'
    assert _writes(added) == [(2, None)]
    assert _writes(
        'C, D = "is_test_dealership", "x"\nop.alter_column("dealership", C, server_default=sa.true())\n'
    ) == [(2, None)]
    assert _writes('op.alter_column("dealership", (C := "is_test_dealership"), server_default=sa.true())\n') == [
        (1, None)
    ]
    param = 'def up(col="is_test_dealership"):\n    op.alter_column("dealership", col, server_default=sa.true())\n'
    assert _writes(param) == [(2, "up")]
    klass = 'class K:\n    C = "is_test_dealership"\nop.alter_column("dealership", K.C, server_default=sa.true())\n'
    assert _writes(klass) == [(3, None)]
    # A literal for another column, no default or a false one, and the batch's own column first.
    assert _writes(spelled + 'op.alter_column("dealership", "kind", server_default="dealer")\n') == []
    assert _writes(spelled + 'op.alter_column("dealership", X, server_default=None)\n') == []
    assert _writes(spelled + 'op.alter_column("dealership", X, server_default=sa.text("false"))\n') == []
    batch_other = 'with op.batch_alter_table("dealership") as b:\n    b.alter_column("kind", server_default="dealer")\n'
    assert _writes(spelled + batch_other) == []
    assert _names("def f(row):\n    setattr(row, 'is_test_dealership', 1)", "f")
    assert not _names("def f(row, column):\n    setattr(row, column, 1)", "f")
    assert _names('_MARK = "is_test_dealership"\ndef f(row):\n    setattr(row, _MARK, 1)', "f")
