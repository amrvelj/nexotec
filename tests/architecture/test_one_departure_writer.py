"""KAN-817 (criterion 1; ADR-213, Decision C; decision 318): every departure of a car is one
service function. `app/aftersales/services/departure.py::_depart` is the only code in `app/`
that writes a stay's end; every screen that lets a car go calls it through the one gate.

The scan reads the source of `app/` as Python and fails on any other write of `departed_at`
— an attribute assigned (`stay.departed_at = …`), a keyword argument (`ServiceStay(…,
departed_at=…)`, `update(ServiceStay).values(departed_at=…)`), a dict key handed to an update
(`{"departed_at": …}`, `{ServiceStay.departed_at: …}`), a `setattr(…, "departed_at", …)` or one whose
name is not a literal, and raw SQL — an `UPDATE` or `INSERT` text that names the column.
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
# The calls whose keywords write a row: the model's constructor, an UPDATE's values, a bulk
# update, a mapping of the row's attributes.
_RAW_WRITE = re.compile(r"\b(UPDATE|INSERT)\b", re.IGNORECASE)
_WRITING_CALLS = frozenset({"ServiceStay", "values", "update", "update_mappings", "bulk_update_mappings"})


def _names_column(function_node: ast.AST) -> bool:
    return any(
        isinstance(part, ast.Constant) and part.value == COLUMN for part in ast.walk(function_node)
    )


def _writes(tree: ast.AST) -> list[tuple[int, str | None]]:
    """(line, enclosing function) of every write of `departed_at` in the module."""

    found: list[tuple[int, str | None]] = []

    def visit(node: ast.AST, function: str | None, function_node: ast.AST | None = None) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function, function_node = node.name, node
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AugAssign | ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        for target in targets:
            for part in ast.walk(target):
                if isinstance(part, ast.Attribute) and part.attr == COLUMN:
                    found.append((node.lineno, function))
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else None
            method = node.func.attr if isinstance(node.func, ast.Attribute) else None
            # A `setattr` whose attribute name is not a literal counts when its function names the
            # column in a string (`for column in ("departed_at", …): setattr(stay, column, …)`).
            if (
                name == "setattr"
                and len(node.args) >= 2
                and not isinstance(node.args[1], ast.Constant)
                and function_node is not None
                and _names_column(function_node)
            ):
                found.append((node.lineno, function))
            # A keyword writes the column when it builds the row or an UPDATE; a read model or an
            # input dataclass that carries the value (`StayRead(departed_at=…)`) writes nothing.
            if (name in _WRITING_CALLS or method in _WRITING_CALLS) and any(
                keyword.arg == COLUMN for keyword in node.keywords
            ):
                found.append((node.lineno, function))
            if name == "setattr" and len(node.args) >= 2:
                arg = node.args[1]
                if isinstance(arg, ast.Constant) and arg.value == COLUMN:
                    found.append((node.lineno, function))
        # Raw SQL that writes the column: an UPDATE or INSERT whose text names it.
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and COLUMN in node.value
            and _RAW_WRITE.search(node.value)
        ):
            found.append((node.lineno, function))
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if (isinstance(key, ast.Constant) and key.value == COLUMN) or (
                    isinstance(key, ast.Attribute) and key.attr == COLUMN
                ):
                    found.append((node.lineno, function))
        for child in ast.iter_child_nodes(node):
            visit(child, function, function_node)

    visit(tree, None)
    return found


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
        for lineno, function in _writes(ast.parse(source)):
            if (relative, function) == WRITER:
                writer_seen = True
                continue
            if _is_model_declaration(relative, lines[lineno - 1]):
                continue
            offenders.append(f"{relative}:{lineno} ({function or 'module'}): {lines[lineno - 1].strip()}")
    assert writer_seen, "departure._depart no longer writes departed_at — the scan is looking at the wrong writer"
    assert not offenders, (
        "A second write path to a stay's departure (KAN-817, decision 318): every departure goes "
        "through app/aftersales/services/departure.py's gate and `_depart`.\n" + "\n".join(offenders)
    )


def test_the_scan_finds_each_kind_of_write():
    """The guard proved red: each form of write in a planted module is found."""

    planted = """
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
def h(db):
    db.execute(text("UPDATE service_stay SET departed_at = now() WHERE id = :id"))
def i(stay):
    for column, value in (("departed_at", now),):
        setattr(stay, column, value)
def g(db):
    db.execute(update(ServiceStay).where(ServiceStay.id == 1).values(departed_at=now))
def f(stay):
    StayRead(departed_at=stay.departed_at)
    return stay.departed_at is None and select(ServiceStay).where(ServiceStay.departed_at.is_(None))
"""
    found = _writes(ast.parse(planted))
    assert [function for _, function in found] == ["a", "b", "c", "d", "e", "h", "i", "g"]
