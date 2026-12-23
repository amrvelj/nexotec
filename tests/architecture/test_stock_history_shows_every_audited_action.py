"""KAN-1265 PR 8 (Anto, 23.12.2026, ruling (3); ADR-411): the car's «Verlauf» shows every change Stock
audits on the car — but reservations, Wagenbuch lines and listing-text edits. So every `action` Stock
writes with `entity_type="stock_item"` is either shown (`stock_history.SHOWN`) or excluded here with
its reason; a new audited write fails this test until it is worded or excluded.

The scan reads `app/inventory`'s source for `record_audit_event(...)` calls. An `action` passed
through a parameter of the enclosing function (`not_for_listing._clear`) is followed to that
function's calls in the same module; anything the scan cannot read to a literal fails by name, so
an indirection never hides a write (by keyword or by position).
"""

from __future__ import annotations

import ast
import pathlib

from app.inventory.services.stock_history import SHOWN

_INVENTORY = pathlib.Path(__file__).resolve().parents[2] / "app" / "inventory"

EXCLUDED: dict[str, str] = {
    "invoicing_gate_alarm": "an internal alarm that Sales' invoicing gate was passed, not a change to the car (Anto, 23.12.2026)",
}


def _callee(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _keyword(node: ast.Call, name: str) -> ast.expr | None:
    return next((kw.value for kw in node.keywords if kw.arg == name), None)


def _argument(node: ast.Call, fn: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> ast.expr | None:
    """The argument `node` (a call of `fn`) passes for `fn`'s parameter `name`, by keyword or position."""

    passed = _keyword(node, name)
    if passed is not None:
        return passed
    positional = [a.arg for a in (*fn.args.posonlyargs, *fn.args.args)]
    index = positional.index(name) if name in positional else len(node.args)
    return node.args[index] if index < len(node.args) else None


def _enclosing(tree: ast.Module) -> dict[ast.AST, ast.FunctionDef | ast.AsyncFunctionDef]:
    owner: dict[ast.AST, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            for inner in ast.walk(fn):
                owner[inner] = fn  # the innermost wins: ast.walk visits outer functions first
    return owner


def audited_stock_item_actions() -> tuple[dict[str, list[str]], list[str]]:
    """Each action written on `stock_item`, with where; and what the scan could not read."""

    found: dict[str, list[str]] = {}
    unreadable: list[str] = []
    for path in sorted(_INVENTORY.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner = _enclosing(tree)
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        for call in calls:
            if _callee(call) != "record_audit_event":
                continue
            where = f"{path.relative_to(_INVENTORY.parents[1])}:{call.lineno}"
            entity = _keyword(call, "entity_type")
            if not (isinstance(entity, ast.Constant) and isinstance(entity.value, str)):
                unreadable.append(f"{where}: entity_type is not a literal")
                continue
            if entity.value != "stock_item":
                continue
            action = _keyword(call, "action")
            if isinstance(action, ast.Constant) and isinstance(action.value, str):
                found.setdefault(action.value, []).append(where)
                continue
            fn = owner.get(call)
            params = {a.arg for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)} if fn else set()
            if not (isinstance(action, ast.Name) and fn is not None and action.id in params):
                unreadable.append(f"{where}: action is neither a literal nor a parameter of its function")
                continue
            passed = [_argument(c, fn, action.id) for c in calls if _callee(c) == fn.name]
            if not passed or not all(isinstance(v, ast.Constant) and isinstance(v.value, str) for v in passed):
                unreadable.append(f"{where}: {fn.name}() is not always called with a literal {action.id}")
                continue
            for value in passed:
                assert isinstance(value, ast.Constant)
                found.setdefault(value.value, []).append(where)
    return found, unreadable


def test_the_scan_reads_every_audit_write_and_finds_the_known_ones():
    found, unreadable = audited_stock_item_actions()
    assert unreadable == []
    # The scan follows `_clear(action=…)` to its two callers, and reads the plain literals.
    assert {"not_for_listing_undone", "not_for_listing_cleared", "purchase_booked", "invoicing_gate_alarm"} <= found.keys()


def test_every_action_stock_audits_on_the_car_is_shown_or_excluded_with_its_reason():
    found, _ = audited_stock_item_actions()
    unclassified = {action: where for action, where in found.items() if action not in SHOWN and action not in EXCLUDED}
    assert unclassified == {}, "word it in stock_history (a Kind, SHOWN) or add it to EXCLUDED with its reason"


def test_shown_and_excluded_are_apart_and_name_only_what_stock_writes():
    found, _ = audited_stock_item_actions()
    assert SHOWN.isdisjoint(EXCLUDED)
    assert set(EXCLUDED) <= found.keys()
    # Every audited kind the Verlauf words is one Stock writes (the intake is the car's own stamp).
    assert SHOWN <= found.keys()
