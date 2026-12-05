"""KAN-963 (ADR-257; Aftersales build slice 2, section 10, decision 92): Parts never reads the
order.

Aftersales calls `parts.public` to search, hold, release, order, book out and take back. Parts
keeps what a hold, a purchase or a booking is for **as it was given** — an opaque purpose
reference, the order number, a label with the plate — and never looks the order up. What changes
on the order reaches Parts as an Aftersales event, whose name the composition root
`app/worker.py` hands to Parts' consumer (as it does for `planning`).

`test_context_dependency_direction.py` already refuses an import up the layers, but it exempts
every context's `reconciliation.py` (ADR-107). **For this pair the exemption is closed:**
integrity between the two is checked from Aftersales' reconciliation, which reads down.

The scan reads every file under `app/parts` as Python (no import of the code under test) and
fails on:

- an import of `app.aftersales` in any form — `import app.aftersales…`, `from app.aftersales… import`,
  `from app import aftersales`, a relative `from ..aftersales import …` / `from .. import aftersales`,
  at any depth (an import inside a function counts), `reconciliation.py` included;
- a string that names an Aftersales table (raw SQL, `text("… FROM service_order …")`,
  `sa.table("service_order")`) — the table names are read from Aftersales' own mapped classes;
- a string that names something of Aftersales by its dotted name: an event
  (`aftersales.service_order_job.accepted`) or a setting (`aftersales.addition_limit_amount`).

Table names are matched whatever their case (Postgres folds an unquoted name). A module named in
a string — `importlib.import_module("app.aftersales.public")`, `import_module("app.aftersales")`,
`import_module(".aftersales", "app")` — is caught as a string that names the package.

Docstrings are prose and are not judged. Not seen (stated, not hidden): a name built at run
time; `import app` followed by `app.aftersales.…` as an attribute chain; a mapped class looked up
by its class name in a string (`registry["ServiceOrder"]`); and the bare prefix `"aftersales."`
with nothing after it. Each needs a second step that an import or a table name would show — and
the import-linter's layer contract refuses the import itself.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PARTS_ROOT = _REPO_ROOT / "app" / "parts"
# `aftersales.x` (an event, a setting, a module path) or `.aftersales` (the package itself, as
# `app.aftersales` or as a relative name handed to importlib). The module code `"aftersales"`
# alone is Parts' own to say.
_DOTTED_NAME = re.compile(r"\baftersales\.[a-z_]|\.aftersales\b", re.IGNORECASE)


def _aftersales_tables() -> frozenset[str]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return frozenset(
        mapper.local_table.name
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("app.aftersales.")
    )


def _docstrings(tree: ast.AST) -> set[int]:
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def _imports_aftersales(node: ast.AST, *, package: tuple[str, ...]) -> bool:
    """`package` is the dotted package the module lives in (`("app", "parts", "services")`)."""

    if isinstance(node, ast.Import):
        return any(alias.name == "app.aftersales" or alias.name.startswith("app.aftersales.") for alias in node.names)
    if not isinstance(node, ast.ImportFrom):
        return False
    if node.level:
        base = package[: len(package) - (node.level - 1)]
        module = (*base, *(node.module.split(".") if node.module else ()))
    else:
        module = tuple((node.module or "").split("."))
    if module[:2] == ("app", "aftersales"):
        return True
    return module == ("app",) and any(alias.name == "aftersales" for alias in node.names)


def offences(sources: dict[str, str], *, tables: frozenset[str]) -> list[str]:
    """Every place in `sources` ({path relative to the repository: source}) where Parts reads the order."""

    table_names = (
        re.compile(r"\b(" + "|".join(sorted(map(re.escape, tables))) + r")\b", re.IGNORECASE) if tables else None
    )
    found: list[tuple[str, int, int, str]] = []
    for name, source in sorted(sources.items()):
        tree = ast.parse(source, filename=name)
        package = tuple(Path(name).with_suffix("").parts[:-1])
        prose = _docstrings(tree)
        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)
            what = None
            if _imports_aftersales(node, package=package):
                what = "imports app.aftersales"
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
                if _DOTTED_NAME.search(node.value):
                    what = f"names something of Aftersales ({node.value!r})"
                elif table_names is not None and (match := table_names.search(node.value)):
                    what = f"names the Aftersales table {match.group(1).lower()!r}"
            if what is not None:
                found.append((name, line, len(found), f"{name}:{line}: {what}"))
    # In reading order: file, then line.
    return [message for _name, _line, _order, message in sorted(found)]


def _parts_sources() -> dict[str, str]:
    return {
        str(path.relative_to(_REPO_ROOT)): path.read_text(encoding="utf-8")
        for path in sorted(_PARTS_ROOT.rglob("*.py"))
        if "__pycache__" not in path.parts
    }


def test_nothing_under_app_parts_reads_the_order():
    tables = _aftersales_tables()
    assert "service_order" in tables and len(tables) >= 5, f"Aftersales' tables were not found: {sorted(tables)}"
    sources = _parts_sources()
    assert "app/parts/ownership.py" in sources, "the scan saw no file of app/parts"

    found = offences(sources, tables=tables)

    assert not found, (
        "Parts never reads the order (ADR-257, decision 92): keep what the caller gave "
        "(purpose reference, order number, label) and take changes from an event whose name "
        "app/worker.py hands in.\n" + "\n".join(found)
    )


# --- the scan on the shapes it must judge ------------------------------------------


def test_the_scan_refuses_every_form_of_reading_the_order():
    tables = frozenset({"service_order", "service_order_position"})
    found = offences(
        {
            "app/parts/services/holds.py": (
                '"""A docstring may speak of the service_order and of aftersales.public freely."""\n'
                "import app.aftersales.public\n"
                "from app.aftersales.public import order_label\n"
                "from app import aftersales\n"
                "from ...aftersales import public\n"
                "from ... import aftersales as a\n"
                "def f(db):\n"
                "    from app.aftersales.services import positions\n"
                "    db.execute(text('SELECT id FROM service_order_position WHERE x'))\n"
                "    db.execute(text('SELECT 1 FROM SERVICE_ORDER'))\n"
                "    importlib.import_module('app.aftersales.public')\n"
                "    importlib.import_module('app.aftersales')\n"
                "    importlib.import_module('.aftersales', 'app')\n"
            ),
            "app/parts/reconciliation.py": "from app.aftersales.models.service_order import ServiceOrder\n",
            "app/parts/consumers.py": "JOB_ACCEPTED = 'aftersales.service_order_job.accepted'\n",
            "app/parts/services/limit.py": "KEY = 'aftersales.addition_limit_amount'\n",
        },
        tables=tables,
    )

    assert found == [
        "app/parts/consumers.py:1: names something of Aftersales ('aftersales.service_order_job.accepted')",
        "app/parts/reconciliation.py:1: imports app.aftersales",
        "app/parts/services/holds.py:2: imports app.aftersales",
        "app/parts/services/holds.py:3: imports app.aftersales",
        "app/parts/services/holds.py:4: imports app.aftersales",
        "app/parts/services/holds.py:5: imports app.aftersales",
        "app/parts/services/holds.py:6: imports app.aftersales",
        "app/parts/services/holds.py:8: imports app.aftersales",
        "app/parts/services/holds.py:9: names the Aftersales table 'service_order_position'",
        "app/parts/services/holds.py:10: names the Aftersales table 'service_order'",
        "app/parts/services/holds.py:11: names something of Aftersales ('app.aftersales.public')",
        "app/parts/services/holds.py:12: names something of Aftersales ('app.aftersales')",
        "app/parts/services/holds.py:13: names something of Aftersales ('.aftersales')",
        "app/parts/services/limit.py:1: names something of Aftersales ('aftersales.addition_limit_amount')",
    ]


def test_the_scan_lets_parts_own_words_and_what_it_was_given_through():
    """Parts' own names, the module code and a purpose kept as given are not a read."""

    found = offences(
        {
            "app/parts/models/hold.py": (
                "from app.parts.models.article import Article\n"
                "from . import article\n"
                "from ..services import units\n"
                "MODULE = 'aftersales'\n"
                "purpose_number = 'the order number, as given'\n"
                "TABLE = 'parts_hold'\n"
            ),
        },
        tables=frozenset({"service_order"}),
    )

    assert found == []
