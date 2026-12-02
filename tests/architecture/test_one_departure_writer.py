"""KAN-817 (criterion 1; ADR-213, Decision C; decision 318): every departure of a car is one
service function. `app/aftersales/services/departure.py::_depart` is the only code in `app/`
that writes a stay's end; every screen that lets a car go calls it through the one gate.

The scan reads the source of `app/` as Python and fails on any other write of `departed_at`
— an attribute assigned (`stay.departed_at = …`), a keyword argument (`ServiceStay(…,
departed_at=…)`, `update(ServiceStay).values(departed_at=…)`), a dict key handed to an update
(`{"departed_at": …}`, `{ServiceStay.departed_at: …}`) or a `setattr(…, "departed_at", …)`.
Reading the column (filters, comparisons, `stay.departed_at is None`) is not a write.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
WRITER = ("app/aftersales/services/departure.py", "_depart")
COLUMN = "departed_at"
# The calls whose keywords write a row: the model's constructor, an UPDATE's values, a bulk
# update, a mapping of the row's attributes.
_WRITING_CALLS = frozenset({"ServiceStay", "values", "update", "update_mappings", "bulk_update_mappings"})


def _writes(tree: ast.AST) -> list[tuple[int, str | None]]:
    """(line, enclosing function) of every write of `departed_at` in the module."""

    found: list[tuple[int, str | None]] = []

    def visit(node: ast.AST, function: str | None) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function = node.name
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
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if (isinstance(key, ast.Constant) and key.value == COLUMN) or (
                    isinstance(key, ast.Attribute) and key.attr == COLUMN
                ):
                    found.append((node.lineno, function))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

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
def g(db):
    db.execute(update(ServiceStay).where(ServiceStay.id == 1).values(departed_at=now))
def f(stay):
    StayRead(departed_at=stay.departed_at)
    return stay.departed_at is None and select(ServiceStay).where(ServiceStay.departed_at.is_(None))
"""
    found = _writes(ast.parse(planted))
    assert [function for _, function in found] == ["a", "b", "c", "d", "e", "g"]
