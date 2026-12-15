"""KAN-962 PR-6 (Anto's D2 = A, 2026-12-05; ADR-310 as amended): `dealership.is_test_dealership`
marks Nexotec's own test Betrieb, whose manager may then deliver events on demand on staging
(`platform.public.on_demand_delivery`). The mark widens who may start a platform-wide step, so it
has exactly one writer: the test Betrieb's seed, `scripts/seed_test_betrieb.py::_mark_as_test`,
which acts only on the Betrieb it created. No screen and no request can set it: no OpenAPI schema
carries it.

The guard does not try to tell a write from a read. It pins every statement in `app/`, `scripts/`
and `alembic/` that spells the column, and every one that names the writer (`_PLACES`, by file and
the function or class around it, in order): a statement spelling either anywhere else, or any change
to one listed (a read turned into a write, a default turned true, a second call of the writer),
fails until a review has read it and listed it. Every file there is read: each Python file whole
(`.py`, or a script whose first line runs python), and any other file whose text holds the column's
name must be listed with its content's hash (`_TEXT_FILES`; none is). A string or bytes holds the
name in any case and width (SQL folds unquoted names to lower case); a string in an expression
statement (a docstring) is prose and does not count.

Not caught, and left to the review: what is around a listed statement - the guard pins statements, not
their context, so a loop around the writer's assignment or its call, or a name re-bound before it so
that it acts on another Betrieb, passes unseen; a write that never spells the column, with its name
built at run time (`"is_test_" + "dealership"`), or a statement copying every column of a Betrieb
(`INSERT … SELECT *`, a copy of all its attributes), which a reset must therefore never do (KAN-962
PR-7's reset copies nothing: the seed makes the new Betrieb from nothing); a Python file read
as text (neither `.py` nor a python first line) that spells the name with escapes, a file in another
encoding, and SQL's own escapes (`U&"…"`); and anything outside those three folders. A name read from
a request cannot reach the column, since no schema carries it. Tests may mark a Betrieb; they are
not scanned.
"""

from __future__ import annotations

import ast
import hashlib
import unicodedata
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
    # Reads it: the one question the delivery on demand and the reset ask of the Betrieb (KAN-962 PR-7
    # moved it here from the delivery's rule).
    ("app/platform/organisation/services/marked_test_dealership.py", "is_active_test_dealership"): (
        (
            "return dealership is not None and dealership.is_test_dealership and "
            "(dealership.status == DealershipStatus.ACTIVE)"
        ),
    ),
    # Reads it: staff lists hide an archived test Betrieb and its group (KAN-962 PR-7, D1 = A).
    ("app/platform/organisation/services/dealer_dealerships.py", "_archived_test_dealership"): (
        "return and_(Dealership.is_test_dealership, Dealership.status == DealershipStatus.OFFBOARDED)",
    ),
    # Reads it: the seed's archive takes only a marked Betrieb (KAN-962 PR-7); the mark stays.
    ("app/platform/administration/services/dealership_reset.py", "archive_test_dealership"): (
        (
            "if not dealership.is_test_dealership:\n    raise ConflictError(\"Only Nexotec's own test business "
            "is reset.\", details={'reason': 'not_a_test_dealership'})"
        ),
    ),
    # The writer's one call: the seed's run, on the Betrieb `_ensure_dealership` accepted.
    (_SEED, "main"): ("_mark_as_test(db, dealership)",),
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
# Files other than Python whose text holds the column's name: path and the sha256 of the content
# a review read.
_TEXT_FILES: dict[str, str] = {}
_NAMES = (COLUMN, WRITER[1])


def _holds(text: str | bytes) -> bool:
    """Whether a text holds the column's name, in any case and width."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    return COLUMN in unicodedata.normalize("NFKC", text).casefold()


def _spells(node: ast.AST, prose: set[int]) -> bool:
    """Whether a node spells the column or names the writer. Python normalises identifiers (NFKC)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str | bytes):
        held = _holds(node.value) or (isinstance(node.value, str) and WRITER[1] in node.value)
        return held and id(node) not in prose
    if isinstance(node, ast.Attribute):
        return node.attr in _NAMES
    if isinstance(node, ast.Name):
        return node.id in _NAMES
    if isinstance(node, ast.keyword | ast.arg):
        return node.arg in _NAMES
    if isinstance(node, ast.alias):
        return bool({node.name, node.asname} & set(_NAMES))
    if isinstance(node, ast.MatchClass):
        return COLUMN in node.kwd_attrs
    if isinstance(node, ast.Global | ast.Nonlocal):
        return bool(set(node.names) & set(_NAMES))
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return node.name == COLUMN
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


def _problems(root: Path, places: _Places, text_files: dict[str, str]) -> list[str]:
    problems: list[str] = []
    seen: set[tuple[str, str | None]] = set()
    for folder in _FOLDERS:
        for file in sorted((root / folder).rglob("*")):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            path = file.relative_to(root).as_posix()
            content = file.read_bytes()
            text = content.decode("utf-8", errors="replace")
            found: dict[str | None, tuple[str, ...]] | None = None
            if _is_python(file, text):
                try:
                    found = _statements(text)
                except SyntaxError:
                    found = None  # read as text, below
            if found is None:
                if _holds(text) and text_files.get(path) != hashlib.sha256(content).hexdigest():
                    problems.append(f"{path} holds the mark's name and is not listed, as it is now, in _TEXT_FILES")
                continue
            for place, statements in found.items():
                seen.add((path, place))
                listed = places.get((path, place), ())
                if statements == listed:
                    continue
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
                if set(statements) == set(listed):
                    problems.append(
                        f"{path} ({place or 'module'}) holds the listed statements in another order or count"
                    )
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
    assert _problems(_tree(tmp_path, _LISTED_FILE), _LISTED, {}) == []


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
        # Review of 796afee9: SQL folds unquoted names to lower case; bytes; a pattern; the writer reached.
        "scripts/mark-upper.sh": "psql -c 'UPDATE dealership SET IS_TEST_DEALERSHIP = true'\n",
        "scripts/reset_upper.py": 'def f(db):\n    db.execute(text("UPDATE dealership SET Is_Test_Dealership = true"))\n',
        "app/s.py": 'def f(cursor):\n    cursor.execute(b"UPDATE dealership SET is_test_dealership = true")\n',
        "app/t.py": "def f(d):\n    match d:\n        case Dealership(is_test_dealership=True):\n            return 1\n",
        "scripts/u.py": "from seed_test_betrieb import _mark_as_test\n",
        "scripts/v.py": "import seed_test_betrieb\ndef f(db, d):\n    seed_test_betrieb._mark_as_test(db, d)\n",
        "scripts/w.py": 'def f(m, db, d):\n    getattr(m, "_mark_as_test")(db, d)\n',
        "alembic/upper.sql": "UPDATE dealership SET \uff29S_TEST_DEALERSHIP = true;\n",
    }
    for name, text in writes.items():
        root = _tree(tmp_path / name.replace("/", "_"), {**_LISTED_FILE, name: text})
        problems = _problems(root, _LISTED, {})
        assert problems and all(name in problem for problem in problems), (name, problems)


def test_any_change_to_a_listed_statement_fails(tmp_path: Path):
    """A read turned into a write with the same spelling, or a default turned true, is a new statement."""

    changed = {
        "a read turned into a write": "def reads(d):\n    d.is_test_dealership = True\n",
        "a second mention": "def reads(d):\n    x = d.is_test_dealership\n    return d.is_test_dealership\n",
        "the reader gone": "def reads(d):\n    return None\n",
        "the listed statement twice": "def reads(d):\n    return d.is_test_dealership\n    return d.is_test_dealership\n",
    }
    for case, text in changed.items():
        assert _problems(_tree(tmp_path / case.replace(" ", "_"), {"app/reads.py": text}), _LISTED, {}), case
    declared = "class D:\n    is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default={})\n"
    listed: _Places = {
        ("app/model.py", "D"): ("is_test_dealership: Mapped[bool] = mapped_column(Boolean, server_default=false())",)
    }
    assert _problems(_tree(tmp_path / "false", {"app/model.py": declared.format("false()")}), listed, {}) == []
    for default in ("true()", "text('1')", '"true"'):
        root = _tree(tmp_path / default.strip("\"'()"), {"app/model.py": declared.format(default)})
        assert _problems(root, listed, {}), default
    splat = "class D:\n    is_test_dealership: Mapped[bool] = mapped_column(Boolean, **{'server_default': true()})\n"
    assert _problems(_tree(tmp_path / "splat", {"app/model.py": splat}), listed, {})


def test_a_text_file_is_listed_with_the_content_a_review_read(tmp_path: Path):
    text = "-- reads only: SELECT is_test_dealership FROM dealership;\n"
    listed = {"alembic/read.sql": hashlib.sha256(text.encode()).hexdigest()}
    assert _problems(_tree(tmp_path / "same", {"alembic/read.sql": text}), {}, listed) == []
    changed = text + "UPDATE dealership SET is_test_dealership = true;\n"
    assert _problems(_tree(tmp_path / "changed", {"alembic/read.sql": changed}), {}, listed)
