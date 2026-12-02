"""KAN-817 (criterion 1; ADR-213, Decision C; decision 318): every departure of a car is one
service function. `app/aftersales/services/departure.py::_depart` is the only code in `app/`
that writes a stay's end; every screen that lets a car go calls it through the one gate.

The scan reads the source of `app/` as Python and fails on any other write of `departed_at`:

- an attribute assigned (`stay.departed_at = …`, a tuple target included);
- a keyword argument `departed_at=` to any call — the model, `.values(…)`, `dict(…)` — except the
  read models and inputs that only carry the value (`_CARRIERS`);
- a dict key (`{"departed_at": …}`, `{ServiceStay.departed_at: …}`);
- `setattr(…, "departed_at", …)` or `obj.__setattr__("departed_at", …)`;
- a `setattr` whose name is not a literal, in a module that names the column — it could be this
  one (`for column in ("departed_at", …)`, a module constant); the label refreshes that set other
  columns this way are listed by function in `_INDIRECT_ALLOWED`, each with its reason, and lose
  the allowance the moment their function names the column anywhere;
- raw SQL: a string naming the column in a function (or at module level) whose strings hold an
  `UPDATE` or `INSERT` — a literal or a concatenation of literals. Docstrings are prose, not SQL.

Not caught, because the column's name never appears where the write is: a name built at run time
(an f-string over a constant, `**{CONST: …}`, `table.c[...]`, `dict(zip(…))`, a key from
`getattr(ServiceStay, "departed_at")`). The review keeps
those out; ADR-247 names `_depart` the one writer.

Reading the column (filters, comparisons, `stay.departed_at is None`) is not a write.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
WRITER = ("app/aftersales/services/departure.py", "_depart")
COLUMN = "departed_at"
_RAW_WRITE = re.compile(r"\b(UPDATE|INSERT)\b", re.IGNORECASE)
# Calls that carry the value without writing the row: the order's read model and the input of
# «Fahrzeug geht: festhalten».
_CARRIERS = frozenset({"StayRead", "CancelledDepartureInput"})
# A non-literal `setattr` in a module that names the column, decided one by one.
_INDIRECT_ALLOWED = {
    # The order follows a contact merge: id, label and stamp of the order's contact columns.
    ("app/aftersales/services/order_references.py", "repoint_orders_on_contact_merge"),
    # The nightly label refresh of the order's own label columns.
    ("app/aftersales/services/order_references.py", "_apply"),
    # The nightly label refresh of a stay's vehicle and location labels.
    ("app/aftersales/services/order_references.py", "_refresh_stay_labels"),
}
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _docstrings(tree: ast.AST) -> set[int]:
    """The ids of the string constants that are docstrings or bare string statements."""

    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def _strings(nodes: list[ast.AST], skip: set[int]) -> list[ast.Constant]:
    return [
        part
        for node in nodes
        for part in ast.walk(node)
        if isinstance(part, ast.Constant) and isinstance(part.value, str) and id(part) not in skip
    ]


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _writes(tree: ast.Module) -> list[tuple[int, str | None]]:
    """(line, enclosing function) of every write of `departed_at` in the module."""

    found: set[tuple[int, str | None]] = set()
    skip = _docstrings(tree)

    def raw_sql(scope: list[ast.AST], function: str | None) -> None:
        strings = _strings(scope, skip)
        if any(_RAW_WRITE.search(s.value) for s in strings):
            found.update((s.lineno, function) for s in strings if COLUMN in s.value)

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
            name = _call_name(node)
            if name not in _CARRIERS and any(keyword.arg == COLUMN for keyword in node.keywords):
                found.add((node.lineno, function))
            if name in {"setattr", "__setattr__"}:
                # setattr(obj, name, value) names the attribute second; obj.__setattr__(name, value) first.
                position = 1 if isinstance(node.func, ast.Name) else 0
                if len(node.args) > position:
                    arg = node.args[position]
                    if not isinstance(arg, ast.Constant) or arg.value == COLUMN:
                        found.add((node.lineno, function))
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if (isinstance(key, ast.Constant) and key.value == COLUMN) or (
                    isinstance(key, ast.Attribute) and key.attr == COLUMN
                ):
                    found.add((node.lineno, function))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    # SQL held at module level (a constant with an UPDATE), outside every function and class.
    raw_sql([n for n in tree.body if not isinstance(n, (*_FUNCTIONS, ast.ClassDef))], None)
    visit(tree, None)
    return sorted(found, key=lambda item: (item[0], item[1] or ""))


def _names(tree: ast.Module, function: str | None) -> bool:
    """Whether the named function holds the column's name in any string — then an indirect
    `setattr` there may write it, and the allowance no longer holds."""

    skip = _docstrings(tree)
    return any(
        isinstance(node, _FUNCTIONS) and node.name == function
        and any(COLUMN in s.value for s in _strings([node], skip))
        for node in ast.walk(tree)
    )


def _is_model_declaration(path: str, line: str) -> bool:
    # `departed_at: Mapped[…] = mapped_column(…)` declares the column; it writes nothing.
    return path == "app/aftersales/models/service_stay.py" and line.lstrip().startswith(f"{COLUMN}:")


def test_only_the_departure_service_writes_a_stays_end():
    offenders: list[str] = []
    writer_seen = False
    for file in sorted(APP.rglob("*.py")):
        relative = file.relative_to(ROOT).as_posix()
        source = file.read_text(encoding="utf-8")
        if COLUMN not in source:
            continue
        lines = source.splitlines()
        tree = ast.parse(source)
        for lineno, function in _writes(tree):
            line = lines[lineno - 1]
            if (relative, function) == WRITER:
                writer_seen = True
                continue
            if (relative, function) in _INDIRECT_ALLOWED and "setattr(" in line and not _names(tree, function):
                continue
            if _is_model_declaration(relative, line):
                continue
            offenders.append(f"{relative}:{lineno} ({function or 'module'}): {line.strip()}")
    assert writer_seen, "departure._depart no longer writes departed_at — the scan is looking at the wrong writer"
    assert not offenders, (
        "A second write path to a stay's departure (KAN-817, decision 318): every departure goes "
        "through app/aftersales/services/departure.py's gate and `_depart`.\n" + "\n".join(offenders)
    )


def test_the_indirect_writes_allowed_still_exist():
    """An entry of `_INDIRECT_ALLOWED` names a function that still sets attributes indirectly."""

    for path, function in _INDIRECT_ALLOWED:
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        assert any(
            isinstance(node, _FUNCTIONS) and node.name == function and "setattr(" in ast.unparse(node)
            for node in ast.walk(tree)
        ), f"{path}::{function} is allowed an indirect setattr it no longer has — remove the entry"


PLANTED = '''
"""A docstring may say «update departed_at» — prose, not SQL."""
_END = "departed_at"
_RESET = "UPDATE service_stay SET departed_at = NULL"
def a(stay):
    stay.departed_at = now
def b(db):
    db.add(ServiceStay(departed_at=now))
def c(db):
    db.execute(update(ServiceStay).values({ServiceStay.departed_at: now}))
def d(db):
    db.execute(update(ServiceStay).values({"departed_at": now}))
def e(stay):
    setattr(stay, "departed_at", now)
def f(stay):
    """Reads only: update nothing, departed_at is compared."""
    StayRead(departed_at=stay.departed_at)
    return stay.departed_at is None and select(ServiceStay).where(ServiceStay.departed_at.is_(None))
def g(db):
    db.execute(update(ServiceStay).where(ServiceStay.id == 1).values(departed_at=now))
def h(db):
    db.execute(text("UPDATE service_stay SET departed_at = now() WHERE id = :id"))
def i(stay):
    for column, value in (("departed_at", now),):
        setattr(stay, column, value)
def j(db):
    db.execute(text("UPDATE service_stay SET " + "departed_at = now()"))
def k(db):
    db.execute(update(ServiceStay).values(dict(departed_at=now)))
def l(stay):
    setattr(stay, _END, now)
def m(stay):
    stay.__setattr__("departed_at", now)
def n(stay):
    stay.arrived_at, stay.departed_at = now, now
'''


def test_the_scan_finds_each_kind_of_write():
    """The guard proved red: each form of write in a planted module is found — the module-level
    SQL constant as `None` —, the reads and the docstrings are not."""

    found = {function for _, function in _writes(ast.parse(PLANTED))}
    assert found == {None, "a", "b", "c", "d", "e", "g", "h", "i", "j", "k", "l", "m", "n"}
