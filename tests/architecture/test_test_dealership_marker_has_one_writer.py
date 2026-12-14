"""KAN-962 PR-6 (Anto's D2 = A, 2026-12-05; ADR-310 as amended): `dealership.is_test_dealership`
marks Nexotec's own test Betrieb, whose manager may then deliver events on demand on staging
(`platform.public.on_demand_delivery`). The mark widens who may start a platform-wide step, so it
has exactly one writer: the test Betrieb's seed, `scripts/seed_test_betrieb.py::_mark_as_test`,
which acts only on the Betrieb it created. No screen and no request can set it: no OpenAPI schema
carries it.

The guard does not try to tell a write from a read. It pins every statement in `app/`, `scripts/`
and `alembic/` that spells the column (`_PLACES`, by file and the function or class around it):
a statement spelling it anywhere else, or any change to one listed (a read turned into a write, a
default turned true), fails until a review has read it and listed it. Every file there is read:
each Python file whole (`.py`, or a script whose first line runs python), and any other file whose
text holds the name must be listed whole (`_TEXT_FILES`; none is). A string in an expression
statement (a docstring) is prose and does not count.

Not caught: a write that never spells the column (its name built at run time, `"is_test_" +
"dealership"`), and nothing outside those three folders. A name read from a request cannot reach
it, since no schema carries it. The review keeps the rest out. Tests may mark a Betrieb; they are
not scanned.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
COLUMN = "is_test_dealership"
_FOLDERS = ("app", "scripts", "alembic")

_MIGRATION = "alembic/versions/platform/3cbb2f054b6b_kan962_test_dealership_marker.py"
_SEED = "scripts/seed_test_betrieb.py"
WRITER = (_SEED, "_mark_as_test")
_Places = dict[tuple[str, str | None], tuple[str, ...]]
# Every statement that spells the column, as `ast.unparse` writes it (layout and comments do not
# count), by file and the innermost function or class around it (None for the module). A change of
# Python that writes them otherwise fails here too: list them again as it writes them.
_PLACES: _Places = {
    # Adds the column, default false, and drops it again.
    (_MIGRATION, "upgrade"): (
        (
            "op.add_column('dealership', sa.Column('is_test_dealership', sa.Boolean(), nullable=False, "
            'server_default=sa.false(), comment="Nexotec\'s own test Betrieb (KAN-962), set by its seed alone."))'
        ),
    ),
    (_MIGRATION, "downgrade"): ("op.drop_column('dealership', 'is_test_dealership')",),
    # Declares it, default false.
    ("app/platform/organisation/models/dealership.py", "Dealership"): (
        (
            "is_test_dealership: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), "
            'comment="Nexotec\'s own test Betrieb (KAN-962), set by its seed alone.")'
        ),
    ),
    # Reads it: the rule's one question about the Betrieb.
    ("app/platform/identity/services/on_demand_delivery.py", "_is_active_test_dealership"): (
        (
            "return dealership is not None and dealership.is_test_dealership and "
            "(dealership.status == DealershipStatus.ACTIVE)"
        ),
    ),
    # The writer: leaves a marked Betrieb alone, audits before and after, sets it.
    WRITER: (
        "if dealership.is_test_dealership:\n    return",
        (
            "record_audit_event(db, entity_type='dealership', entity_id=dealership.id, tenant_id=dealership.id, "
            "action='test_dealership_marked', actor_id=None, before={'is_test_dealership': False}, "
            "after={'is_test_dealership': True}, reason=AUDIT_REASON)"
        ),
        "dealership.is_test_dealership = True",
    ),
}
# Files other than Python whose text holds the column's name, listed whole once reviewed.
_TEXT_FILES: frozenset[str] = frozenset()


def _spells(node: ast.AST, prose: set[int]) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and COLUMN in node.value:
        return id(node) not in prose
    if isinstance(node, ast.Attribute):
        return node.attr == COLUMN
    if isinstance(node, ast.Name):
        return node.id == COLUMN
    if isinstance(node, ast.keyword | ast.arg):
        return node.arg == COLUMN
    if isinstance(node, ast.alias):
        return COLUMN in (node.name, node.asname)
    return False


def _statements(source: str) -> dict[str | None, tuple[str, ...]]:
    """Per place (the innermost function or class, None for the module) the statements spelling
    the column, in their order, each as `ast.unparse` writes it."""
    tree = ast.parse(source)
    prose = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }
    found: dict[str | None, list[ast.stmt]] = {}

    def visit(node: ast.AST, place: str | None, statement: ast.stmt | None) -> None:
        if isinstance(node, ast.stmt):
            statement = node
        if statement is not None and _spells(node, prose):
            held = found.setdefault(place, [])
            if all(other is not statement for other in held):
                held.append(statement)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            place = node.name
        for child in ast.iter_child_nodes(node):
            visit(child, place, statement)

    visit(tree, None, None)
    return {place: tuple(ast.unparse(statement) for statement in held) for place, held in found.items()}


def _is_python(file: Path, text: str) -> bool:
    first = text.split("\n", 1)[0]
    return file.suffix == ".py" or (first.startswith("#!") and "python" in first)


def _problems(root: Path, places: _Places, text_files: frozenset[str]) -> list[str]:
    problems: list[str] = []
    seen: set[tuple[str, str | None]] = set()
    for folder in _FOLDERS:
        for file in sorted((root / folder).rglob("*")):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            path = file.relative_to(root).as_posix()
            text = file.read_bytes().decode("utf-8", errors="replace")
            found: dict[str | None, tuple[str, ...]] | None = None
            if _is_python(file, text):
                try:
                    found = _statements(text)
                except SyntaxError:
                    found = None  # read as text, below
            if found is None:
                if COLUMN in text and path not in text_files:
                    problems.append(f"{path} holds the mark's name and is not listed in _TEXT_FILES")
                continue
            for place, statements in found.items():
                seen.add((path, place))
                listed = places.get((path, place), ())
                problems += [
                    f"{path} ({place or 'module'}) spells the mark in a statement no review listed: {statement}"
                    for statement in statements
                    if statement not in listed
                ]
                problems += [
                    f"{path} ({place or 'module'}) no longer holds the listed statement: {statement}"
                    for statement in listed
                    if statement not in statements
                ]
    problems += [
        f"{path} ({place}) no longer spells the mark: remove it from _PLACES" for path, place in places.keys() - seen
    ]
    return problems


def test_only_the_reviewed_statements_spell_the_mark_and_only_the_seed_writes_it():
    problems = _problems(ROOT, _PLACES, _TEXT_FILES)
    assert not problems, (
        "The test Betrieb's mark (KAN-962 PR-6, ADR-310) is spelled where no review has listed it. Only the "
        "seed's _mark_as_test writes it; a read goes into _PLACES once reviewed.\n" + "\n".join(problems)
    )
    assert "dealership.is_test_dealership = True" in _PLACES[WRITER], "the writer still sets the mark"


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


_READER = "return d.is_test_dealership"


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for folder in _FOLDERS:
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


_LISTED: _Places = {("app/reads.py", "reads"): (_READER,)}
_LISTED_FILE = {
    "app/reads.py": '"""Reads `is_test_dealership`."""\ndef reads(d):\n    """is_test_dealership"""\n    return d.is_test_dealership\n'
}


def test_what_is_listed_passes_and_prose_does_not_count(tmp_path: Path):
    assert _problems(_tree(tmp_path, _LISTED_FILE), _LISTED, frozenset()) == []


def test_a_statement_no_review_listed_fails_wherever_it_sits(tmp_path: Path):
    """Every write the reviews of PR-6 found an earlier, pattern-based scan missing, through the walk."""

    writes = {
        "app/a.py": "def f(d):\n    d.is_test_dealership = True\n",
        "app/b.py": "def f(db):\n    db.add(Dealership(is_test_dealership=True))\n",
        "app/c.py": "def f(db):\n    db.execute(update(Dealership).values({Dealership.is_test_dealership: True}))\n",
        "app/d.py": 'def f(v):\n    v["is_test_dealership"] = True\n',
        "app/e.py": 'def f(v):\n    v["is_test_dealership"] |= True\n',
        "app/f.py": 'def f(v):\n    v.setdefault("is_test_dealership", True)\n',
        "app/g.py": 'C = "is_test_dealership"\ndef f(d):\n    setattr(d, C, True)\n',
        "app/h.py": "def f(q):\n    q.ordered_values((Dealership.is_test_dealership, True))\n",
        "app/i.py": 'def f(q):\n    q.values(dict([("is_test_dealership", True)]))\n',
        "app/j.py": 'def f(q):\n    insert(Dealership).from_select(["id", "is_test_dealership"], q)\n',
        "app/k.py": 'def f(db, t):\n    db.execute(t.update().values({t.c["is_test_dealership"]: True}))\n',
        "app/l.py": 'def f(db, m):\n    db.execute(text(f"UPDATE dealership SET is_test_dealership = {m}"))\n',
        "alembic/m.py": 'import alembic.op as o\nfor n in ("is_test_dealership",):\n    o.alter_column("dealership", n, server_default="1")\n',
        "app/n.py": "def f(is_test_dealership=True):\n    return is_test_dealership\n",
        "app/o.py": "from app.x import is_test_dealership\n",
        # Spellings a text search would miss: implicit concatenation, an escape, a fullwidth letter.
        "app/p.py": 'def f(v):\n    v["is_test_" "dealership"] = True\n',
        "app/q.py": 'def f(v):\n    v["is_test_\\x64ealership"] = True\n',
        "app/r.py": "def f(d):\n    d.\uff49s_test_dealership = True\n",
        # Python without a .py ending, and files that are not Python at all.
        "scripts/dev/staging-tool": "#!/usr/bin/env python3\ndef f(d):\n    d.is_test_dealership = True\n",
        "scripts/mark.sh": "#!/bin/bash\npsql -c 'UPDATE dealership SET is_test_dealership = true'\n",
        "alembic/mark.sql": "UPDATE dealership SET is_test_dealership = true;\n",
    }
    for name, text in writes.items():
        root = _tree(tmp_path / name.replace("/", "_"), {**_LISTED_FILE, name: text})
        problems = _problems(root, _LISTED, frozenset())
        assert problems and all(name in problem for problem in problems), (name, problems)


def test_any_change_to_a_listed_statement_fails(tmp_path: Path):
    """A read turned into a write with the same spelling, or a default turned true, is a new statement."""

    changed = {
        "a read turned into a write": "def reads(d):\n    d.is_test_dealership = True\n",
        "a second mention": "def reads(d):\n    x = d.is_test_dealership\n    return d.is_test_dealership\n",
        "the reader gone": "def reads(d):\n    return None\n",
    }
    for case, text in changed.items():
        assert _problems(_tree(tmp_path / case.replace(" ", "_"), {"app/reads.py": text}), _LISTED, frozenset()), case
    declared = "class D:\n    is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default={})\n"
    listed: _Places = {
        ("app/model.py", "D"): ("is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default=false())",)
    }
    assert _problems(_tree(tmp_path / "false", {"app/model.py": declared.format("false()")}), listed, frozenset()) == []
    for default in ("true()", "text('1')", '"true"'):
        root = _tree(tmp_path / default.strip("\"'()"), {"app/model.py": declared.format(default)})
        assert _problems(root, listed, frozenset()), default
    splat = "class D:\n    is_test_dealership: Mapped[bool] = mapped_column(Boolean, **{'server_default': true()})\n"
    assert _problems(_tree(tmp_path / "splat", {"app/model.py": splat}), listed, frozenset())
