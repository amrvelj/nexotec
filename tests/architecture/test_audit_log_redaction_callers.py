"""Architecture test (ADR-121, KAN-564; Anto, 2026-11-07): the audit log is
append-only with exactly one sanctioned rewrite.

`app.core.audit.redact_audit_values` blanks named personal keys in an
entity's own rows when that entity is deleted for retention (or as a
compensation removing what no host kept). What this test guards, over every
module in `app/` and `scripts/` but `app/core/audit.py` (under `scripts/`, the
extensionless Python scripts too):

- `redact_audit_values` and the vehicle context's wrapper
  `redact_personal_audit_values` are imported (under any alias) and called
  only from the allow-listed modules below; every listed module still calls
  them. A new caller is an ADR line plus an entry here.
- No SQL or ORM statement updates or deletes audit rows: `update(AuditEvent)`,
  `delete(AuditEvent)`, an `.update()`/`.delete()` called on a chain built from
  `query(AuditEvent)` (on one line or several),
  `AuditEvent.__table__.update()/.delete()`, or `UPDATE`/`DELETE FROM` on
  `audit_event`, quoted or not.
- Nothing assigns to an object's `before` or `after` attribute (`x.after = …`,
  `setattr(x, "after", …)`) or marks one modified (`flag_modified(x, "after")`,
  the step an in-place change of the payload needs) — the ways an audit row's
  payload is changed.
- The database's door for that rewrite (KAN-1012, ADR-364) is opened only by
  `redact_audit_values`: `door_opened` is used only in `app/core/audit.py`
  (and defined in `app/core/append_only.py`), `AUDIT_REDACTION_DOOR` only
  there and where `app/core/audit_model.py` declares it, and what sets the
  door by hand — `door_setting`, the `DOORS` registry (imported from, or reached on,
  `app.core.append_only`; any other `DOORS` is not it) and the setting's prefix
  `nexotec.door_` — only in `append_only.py`. This scan covers the migrations too, and
  the prefix is looked for in every file under `scripts/`, a shell script's `psql` line
  included (KAN-1160).
- What takes the refusal away instead of opening the door (KAN-1160): `allow_changes` /
  `allow_changes_sql` (they drop the trigger) are named only in `append_only.py` and the
  migrations (a downgrade); `DROP TRIGGER`, `DISABLE TRIGGER` and
  `session_replication_role` (which silences an ordinary trigger) are written only in
  `append_only.py` and the migrations, in Python and in every file under `scripts/`.

Not guarded — review is the guard there (KAN-1160):

- `db.delete(row)` where `row` happens to be an audit row, and a query stored in a
  variable before `.delete()`: they cannot be told apart statically from legitimate code.
- The door's setting name built at run time — `'nexotec.' || 'door_…'` in SQL, string
  concatenation or formatting in Python, `getattr` with a built name: a static scan sees
  no prefix and no name. The payload and raw-UPDATE guards above still stand behind it,
  and the trigger itself still refuses every DELETE.
- A trigger statement, `allow_changes` or the `DOORS` registry reached through a name
  built at run time (`getattr(module, name)`, `importlib`), or a statement split across
  adjacent string literals (`'DISABLE ' 'TRIGGER'`), the same way.
- A module that is not Python in `app/` or `alembic/` (a `.sql` file): none exists; under
  `scripts/` every file is read, the Python ones (extensionless scripts with a Python
  shebang included) parsed, the others scanned as text for the setting's prefix and the
  trigger statements.
"""

import ast
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCAN_ROOTS = [_REPO_ROOT / "app", _REPO_ROOT / "scripts"]

# module -> why it may call the function named in the key of _ALLOWED_CALLERS
_ALLOWED_CALLERS: dict[str, set[str]] = {
    # ADR-121: the vehicle context's wrapper (the keys a configuration's rows copy).
    "redact_audit_values": {"app/vehicle/services/configuration.py"},
    # ADR-121: the two deletions of a configuration — the discard of a host's
    # failed copy (KAN-188, in configuration.py) and the 30-day purge (KAN-270).
    "redact_personal_audit_values": {
        "app/vehicle/services/configuration.py",
        "app/vehicle/services/configuration_retention.py",
    },
}

_RAW_WRITE = re.compile(
    r"(update|delete)\(\s*AuditEvent\b"
    r"|query\(\s*AuditEvent\s*\)[^\n]*\.(update|delete)\("
    r"|AuditEvent\.__table__\.(update|delete)\("
    r"|\b(UPDATE|DELETE\s+FROM)\s+[\"`]?audit_event\b",
    re.IGNORECASE,
)
_PAYLOAD_ATTRIBUTES = {"before", "after"}


def _is_python_script(path: Path) -> bool:
    """An extensionless script whose shebang runs Python (`scripts/dev/check`, KAN-1160)."""

    if path.suffix or not path.is_file():
        return False
    with path.open("rb") as handle:
        first = handle.readline(200)
    return first.startswith(b"#!") and b"python" in first


def _python_files():
    """Every Python module of `app/` and `scripts/`, and the extensionless Python scripts under
    `scripts/` (KAN-1160): they are parsed like any module."""

    for root in _SCAN_ROOTS:
        for path in sorted(root.rglob("*")):
            if "__pycache__" in path.parts or not path.is_file():
                continue
            if path.suffix == ".py" or (root.name == "scripts" and _is_python_script(path)):
                yield path, path.relative_to(_REPO_ROOT).as_posix()


def _called_names(tree: ast.AST) -> set[str]:
    """Names called, and names imported (under any alias, `as` resolved to
    the imported name) — an aliased import is a use of the original."""

    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                names.add(func.id)
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
    return names


def _chain_has_audit_query(node: ast.AST) -> bool:
    """Whether a call chain (`a(...).b(...).c`) was built from `query(AuditEvent)`."""

    while True:
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
            if name == "query" and any(isinstance(arg, ast.Name) and arg.id == "AuditEvent" for arg in node.args):
                return True
            node = func
        elif isinstance(node, ast.Attribute):
            node = node.value
        else:
            return False


def _orm_writes(tree: ast.AST) -> list[int]:
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"update", "delete"}
        and _chain_has_audit_query(node.func.value)
    ]


def _payload_writes(tree: ast.AST) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"setattr", "flag_modified"}
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in _PAYLOAD_ATTRIBUTES
        ):
            lines.append(node.lineno)
        for target in targets:
            if isinstance(target, ast.Attribute) and target.attr in _PAYLOAD_ATTRIBUTES:
                lines.append(node.lineno)
    return lines


def test_only_the_allow_listed_modules_call_the_redaction():
    offenders = []
    for path, rel in _python_files():
        if rel == "app/core/audit.py":
            continue
        called = _called_names(ast.parse(path.read_text(encoding="utf-8")))
        for name, allowed in _ALLOWED_CALLERS.items():
            if name in called and rel not in allowed:
                offenders.append(f"{rel} calls {name}")
    assert offenders == [], offenders


def test_every_allow_listed_caller_still_calls_it():
    """An allow-list entry nobody uses is a door left open."""

    for name, allowed in _ALLOWED_CALLERS.items():
        for rel in allowed:
            called = _called_names(ast.parse((_REPO_ROOT / rel).read_text(encoding="utf-8")))
            assert name in called, f"{rel} no longer calls {name}: remove it from the allow-list"


def test_no_raw_update_or_delete_of_audit_rows():
    offenders = [
        rel
        for path, rel in _python_files()
        if rel != "app/core/audit.py" and _RAW_WRITE.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], offenders


def test_no_orm_update_or_delete_on_an_audit_query():
    offenders = []
    for path, rel in _python_files():
        if rel == "app/core/audit.py":
            continue
        for line in _orm_writes(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(f"{rel}:{line}")
    assert offenders == [], offenders


def test_nothing_assigns_to_a_before_or_after_attribute():
    offenders = []
    for path, rel in _python_files():
        if rel == "app/core/audit.py":
            continue
        for line in _payload_writes(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(f"{rel}:{line}")
    assert offenders == [], offenders


# name -> the modules of `app/`, `scripts/` and `alembic/` that may name it (KAN-1012, ADR-364)
_DOOR_NAMES: dict[str, set[str]] = {
    "door_opened": {"app/core/audit.py", "app/core/append_only.py"},
    "AUDIT_REDACTION_DOOR": {"app/core/audit.py", "app/core/audit_model.py"},
    # What sets the door by hand without door_opened: the setting's name, and the
    # registry that names a table's door.
    "door_setting": {"app/core/append_only.py"},
}
# `app.core.append_only.DOORS` (KAN-1160: only that `DOORS`, `_names_door_registry`).
_DOOR_REGISTRY_HOME = "app/core/append_only.py"
_DOOR_SETTING_PREFIX = "nexotec.door_"
_DOOR_SETTING_HOME = "app/core/append_only.py"


_APPEND_ONLY_MODULE = "app.core.append_only"


def _package_of(rel: str) -> str:
    """The package a module's relative imports resolve against (`app/core/x.py` → `app.core`)."""

    parts = rel.removesuffix(".py").split("/")
    return ".".join(parts[:-1])


def _imported_from(node: ast.ImportFrom, rel: str) -> str:
    """The absolute module an `ImportFrom` names, its `level` resolved against `rel`'s package."""

    if node.level == 0:
        return node.module or ""
    package = _package_of(rel).split(".")
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, *([node.module] if node.module else [])])


def _bindings(tree: ast.AST, rel: str) -> dict[str, str]:
    """Each local name an import binds → the absolute dotted name it stands for."""

    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bound[alias.asname] = alias.name
                else:
                    head = alias.name.split(".")[0]
                    bound[head] = head
        elif isinstance(node, ast.ImportFrom):
            source = _imported_from(node, rel)
            for alias in node.names:
                if alias.name != "*":
                    bound[alias.asname or alias.name] = f"{source}.{alias.name}"
    return bound


def _dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _names_door_registry(tree: ast.AST, rel: str) -> bool:
    """Whether a module reaches `app.core.append_only.DOORS` (KAN-1160): imported from it under any
    alias, absolutely or relatively (`from .append_only import DOORS`); a star import from it
    (which binds `DOORS`); or as an attribute of the module however it was bound
    (`append_only.DOORS`, `ao.DOORS`, `core.append_only.DOORS`, `app.core.append_only.DOORS`).
    A `DOORS` of its own (an enum member, a constant) is not the registry."""

    bound = _bindings(tree, rel)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and _imported_from(node, rel) == _APPEND_ONLY_MODULE:
            if any(alias.name in {"DOORS", "*"} for alias in node.names):
                return True
        elif isinstance(node, ast.Attribute) and node.attr == "DOORS":
            base = _dotted(node.value)
            if base is None:
                continue
            head, _, rest = base.partition(".")
            resolved = ".".join(filter(None, [bound.get(head, head), rest]))
            if resolved == _APPEND_ONLY_MODULE:
                return True
    return False


def _named(tree: ast.AST) -> set[str]:
    """Every name a module reads, imports (the original name, under any alias)
    or reaches as an attribute (`append_only.door_opened`)."""

    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
    return names


def _door_scan_files():
    """`app/`, `scripts/` and the migrations: a migration could open the door too."""

    yield from _python_files()
    for path in (_REPO_ROOT / "alembic").rglob("*.py"):
        if "__pycache__" not in path.parts:
            yield path, path.relative_to(_REPO_ROOT).as_posix()


def _non_python_script_files(root: Path = _REPO_ROOT):
    """Every text file under `scripts/` that is not Python — shell scripts above all (KAN-1160).
    The Python ones, extensionless scripts with a Python shebang included, are parsed by
    `_door_scan_files` already."""

    for path in sorted((root / "scripts").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".py" or _is_python_script(path):
            continue
        try:
            yield path.read_text(encoding="utf-8"), path.relative_to(root).as_posix()
        except UnicodeDecodeError:
            continue


def _door_offences(source: str, rel: str) -> list[str]:
    offenders = []
    tree = ast.parse(source)
    named = _named(tree)
    for name, allowed in _DOOR_NAMES.items():
        if name in named and rel not in allowed:
            offenders.append(f"{rel} names {name}")
    if rel != _DOOR_REGISTRY_HOME and _names_door_registry(tree, rel):
        offenders.append(f"{rel} names append_only.DOORS")
    return offenders


def _prefix_offences(source: str, rel: str) -> list[str]:
    if _DOOR_SETTING_PREFIX in source and rel != _DOOR_SETTING_HOME:
        return [f"{rel} spells the door's setting {_DOOR_SETTING_PREFIX}…"]
    return []


def test_only_the_redaction_opens_the_audit_door():
    offenders = []
    for path, rel in _door_scan_files():
        source = path.read_text(encoding="utf-8")
        offenders += _door_offences(source, rel) + _prefix_offences(source, rel)
    for source, rel in _non_python_script_files():
        offenders += _prefix_offences(source, rel)
    assert offenders == [], offenders


# KAN-1160: what drops or silences the refusal instead of opening the door. The helpers are
# named, and the statements written, only by append_only.py and the migrations (a downgrade).
_TRIGGER_HELPERS = {"allow_changes", "allow_changes_sql"}
_TRIGGER_BYPASS = re.compile(
    r"\bDROP\s+TRIGGER\b|\bDISABLE\s+TRIGGER\b|\bsession_replication_role\b", re.IGNORECASE
)


def _may_drop_the_refusal(rel: str) -> bool:
    return rel == "app/core/append_only.py" or rel.startswith("alembic/")


def _trigger_offences(source: str, rel: str, *, python: bool = True) -> list[str]:
    if _may_drop_the_refusal(rel):
        return []
    offenders = []
    if python:
        for name in sorted(_TRIGGER_HELPERS & _named(ast.parse(source))):
            offenders.append(f"{rel} names {name}")
    if _TRIGGER_BYPASS.search(source):
        offenders.append(f"{rel} drops or silences a trigger")
    return offenders


def test_only_append_only_and_the_migrations_take_the_refusal_away():
    offenders = []
    for path, rel in _door_scan_files():
        offenders += _trigger_offences(path.read_text(encoding="utf-8"), rel)
    for source, rel in _non_python_script_files():
        offenders += _trigger_offences(source, rel, python=False)
    assert offenders == [], offenders


def test_a_migration_still_uses_allow_changes():
    """The exemption is not wider than the use: a downgrade takes a refusal away through it."""

    users = [
        rel
        for path, rel in _door_scan_files()
        if rel.startswith("alembic/") and "allow_changes" in _named(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert users, "no migration names allow_changes any more: narrow _may_drop_the_refusal"


def test_the_trigger_guard_goes_red_on_each_way_round_the_refusal():
    """KAN-1160 probes: each new check is red on a module outside its homes."""

    rel = "app/sales/services/probe.py"
    assert _trigger_offences("from app.core.append_only import allow_changes\n", rel) == [f"{rel} names allow_changes"]
    assert _trigger_offences("import app.core.append_only as a\na.allow_changes_sql('audit_event')\n", rel) == [
        f"{rel} names allow_changes_sql"
    ]
    for statement in (
        "ALTER TABLE audit_event DISABLE TRIGGER trg_audit_event_refuse_change",
        "drop trigger if exists trg_audit_event_refuse_change on audit_event",
        "SET LOCAL session_replication_role = replica",
    ):
        assert _trigger_offences(f"db.execute(text({statement!r}))\n", rel) == [f"{rel} drops or silences a trigger"]
        assert _trigger_offences(f"psql -c '{statement}'\n", "scripts/probe.sh", python=False) == [
            "scripts/probe.sh drops or silences a trigger"
        ]
    # Its homes stay free to do it.
    assert _trigger_offences("allow_changes(op.get_bind(), 'audit_event')\n", "alembic/versions/core/x.py") == []
    assert _trigger_offences("x = 'DROP TRIGGER IF EXISTS t ON y'\n", "app/core/append_only.py") == []


def test_the_door_registry_is_matched_only_as_append_only_s():
    """KAN-1160 probe: `DOORS` counts only when it is `app.core.append_only.DOORS`."""

    rel = "app/vehicle/models/body.py"
    own = "import enum\nclass Body(enum.Enum):\n    DOORS = 'doors'\n\nx = Body.DOORS\nDOORS = 'doors'\n"
    assert _door_offences(own, rel) == []
    for source in (
        "from app.core.append_only import DOORS\n",
        "from app.core.append_only import DOORS as registry\n",
        "from app.core import append_only\nappend_only.DOORS['audit_event']\n",
        "from app.core import append_only as ao\nao.DOORS\n",
        "import app.core.append_only as ao\nao.DOORS\n",
        "import app.core.append_only\napp.core.append_only.DOORS\n",
        "from app import core\ncore.append_only.DOORS\n",
        "from app.core.append_only import *\n",
    ):
        assert _door_offences(source, rel) == [f"{rel} names append_only.DOORS"], source
    # Relative imports resolve against the module's own package.
    core_rel = "app/core/probe.py"
    for source in (
        "from .append_only import DOORS\n",
        "from . import append_only\nappend_only.DOORS\n",
        "from ..core.append_only import DOORS\n",
        "from .append_only import *\n",
    ):
        assert _door_offences(source, core_rel) == [f"{core_rel} names append_only.DOORS"], source
    # A relative import of another package's `append_only` is not it.
    assert _door_offences("from .append_only import DOORS\n", "app/sales/services/probe.py") == []


def test_the_prefix_check_reads_a_shell_script(tmp_path):
    """KAN-1160 probe: the door's setting spelled in a shell script under `scripts/` is found."""

    (tmp_path / "scripts" / "ops").mkdir(parents=True)
    (tmp_path / "scripts" / "ops" / "open-door.sh").write_text("psql -c \"SET LOCAL nexotec.door_audit_redaction = 'on'\"\n")
    (tmp_path / "scripts" / "fine.py").write_text("x = 1\n")
    (tmp_path / "scripts" / "tool").write_text("#!/usr/bin/env python3\nx = 1\n")
    found = [
        offence for source, rel in _non_python_script_files(tmp_path) for offence in _prefix_offences(source, rel)
    ]
    assert found == [f"scripts/ops/open-door.sh spells the door's setting {_DOOR_SETTING_PREFIX}…"]


def test_the_extensionless_python_scripts_are_parsed():
    """KAN-1160: `scripts/dev/check` and its Python siblings go through the AST guards, not only the
    text scan — were `_is_python_script` to stop seeing them, this fails."""

    parsed = {rel for _, rel in _python_files()}
    assert "scripts/dev/check" in parsed
    assert "scripts/dev/gate" not in parsed  # a bash script: scanned as text


def test_the_redaction_still_opens_the_door():
    """The allow-list is not wider than the use: audit.py opens it, by name."""

    named = _named(ast.parse((_REPO_ROOT / "app/core/audit.py").read_text(encoding="utf-8")))
    assert {"door_opened", "AUDIT_REDACTION_DOOR"} <= named


def test_the_door_guard_sees_an_alias_and_an_attribute():
    tree = ast.parse(
        "from app.core.append_only import door_opened as let_in\n"
        "import app.core.append_only as a\n"
        "with a.door_opened(db, audit_model.AUDIT_REDACTION_DOOR):\n    pass\n"
    )
    assert {"door_opened", "AUDIT_REDACTION_DOOR"} <= _named(tree)
    by_hand = ast.parse(
        "from app.core.append_only import DOORS, door_setting\n"
        "db.execute(statement, {'n': door_setting(DOORS['audit_event'])})\n"
    )
    assert "door_setting" in _named(by_hand)
    assert _names_door_registry(by_hand, "app/sales/services/probe.py")


def test_the_guard_sees_a_raw_update():
    """The pattern is not blind (tests.md: prove a guard goes red)."""

    assert _RAW_WRITE.search("db.execute(update(AuditEvent).where(...))")
    assert _RAW_WRITE.search('db.execute(text("UPDATE audit_event SET after = NULL"))')
    assert _RAW_WRITE.search("delete(AuditEvent)")
    assert _RAW_WRITE.search("db.query(AuditEvent).filter(x).update({...})")
    assert _RAW_WRITE.search("db.query(AuditEvent).delete()")
    assert _RAW_WRITE.search("db.execute(AuditEvent.__table__.update().values(after=None))")
    assert _RAW_WRITE.search('db.execute(text(\'DELETE FROM "audit_event"\'))')
    assert not _RAW_WRITE.search("record_audit_event(db, ...)")


def test_the_guard_sees_an_aliased_import_and_a_payload_write():
    tree = ast.parse(
        "from app.core.audit import redact_audit_values as scrub\n"
        "row.after = {}\n"
        "event.before += {}\n"
        "setattr(row, 'after', {})\n"
        "flag_modified(row, 'before')\n"
        "(\n    db.query(AuditEvent)\n    .filter(x)\n    .delete()\n)\n"
    )
    assert "redact_audit_values" in _called_names(tree)
    assert _payload_writes(tree) == [2, 3, 4, 5]
    assert len(_orm_writes(tree)) == 1
    assert _orm_writes(ast.parse("db.query(Contact).filter(x).delete()")) == []
