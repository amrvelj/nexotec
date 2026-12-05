"""KAN-963 criterion 2 (ADR-260): each tally «is kept by the test itself and not read from
Nexotec's movements».

The tallies and their reader see Nexotec as a user and as a caller of `app.parts.public` do. A
tally that read the movement table would agree with whatever the code under test wrote. So,
for every file under `tests/parts/tally/` (sub-packages included):

- no import of Parts' models, services or reconciliation — in any form, at any depth;
- no way around the import: no `sqlalchemy`, no `app.db`, no `importlib`; no `.execute(…)`
  and no `.metadata` (raw SQL, `Base.metadata.tables[…]`); no string that names a module of
  Parts' models or services or a table of Parts (`parts_…`).

And a **reader** — a class that answers both `places` and `averages` — lives in that package
and nowhere else under `tests/`, so that none escapes these rules.

Docstrings are prose and are not judged. Not seen (stated, not hidden): a name built at run
time, and what a function of `app.parts.public` itself reads — what `public` may hand out is
KAN-965's to decide, with ADR-260's rule in hand.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_TESTS = _PACKAGE.parents[1]
_FORBIDDEN = ("app.parts.models", "app.parts.services", "app.parts.reconciliation", "sqlalchemy", "app.db", "importlib")
_FORBIDDEN_ATTRIBUTES = ("execute", "metadata")
_FORBIDDEN_TEXT = re.compile(r"app\.parts\.(models|services|reconciliation)\b|\bparts_[a-z]", re.IGNORECASE)


def _docstrings(tree: ast.AST) -> set[int]:
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def offences(sources: dict[str, str]) -> list[str]:
    found: list[tuple[str, int, int, str]] = []
    for name, source in sorted(sources.items()):
        tree = ast.parse(source, filename=name)
        prose = _docstrings(tree)
        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)

            def say(what: str, name: str = name, line: int = line) -> None:
                found.append((name, line, len(found), f"{name}:{line}: {what}"))

            if isinstance(node, ast.Import | ast.ImportFrom):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif node.level:
                    continue
                else:
                    module = node.module or ""
                    modules = [module, *(f"{module}.{alias.name}" for alias in node.names)]
                for module in modules:
                    if any(module == bad or module.startswith(bad + ".") for bad in _FORBIDDEN):
                        say(f"imports {module}")
            elif isinstance(node, ast.Attribute) and node.attr in _FORBIDDEN_ATTRIBUTES:
                say(f"reaches for .{node.attr}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
                if match := _FORBIDDEN_TEXT.search(node.value):
                    say(f"names {match.group(0)!r} in a string")
    return [message for _name, _line, _order, message in sorted(found)]


def readers_outside_the_package(sources: dict[str, str]) -> list[str]:
    """`sources` is {path relative to tests/: source}; a reader is a class with `places` and `averages`."""

    found: list[str] = []
    for name, source in sorted(sources.items()):
        if name.startswith("parts/tally/"):
            continue
        for node in ast.walk(ast.parse(source, filename=name)):
            if isinstance(node, ast.ClassDef):
                methods = {item.name for item in node.body if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)}
                if {"places", "averages"} <= methods:
                    found.append(f"{name}:{node.lineno}: the reader {node.name} lives outside tests/parts/tally/")
    return found


def _sources(root: Path, *, relative_to: Path) -> dict[str, str]:
    return {
        path.relative_to(relative_to).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.py"))
        if "__pycache__" not in path.parts
    }


def test_the_tally_package_reads_no_model_no_service_and_no_table_of_parts():
    sources = _sources(_PACKAGE, relative_to=_PACKAGE)
    assert {"pieces.py", "average_price.py", "runner.py", "reference_shelf.py"} <= set(sources)
    # This file names what it forbids.
    del sources[Path(__file__).name]

    assert offences(sources) == []


def test_every_reader_lives_in_the_tally_package():
    sources = _sources(_TESTS, relative_to=_TESTS)
    assert len(sources) > 300, "the scan saw almost none of tests/"
    assert "parts/tally/reference_shelf.py" in sources

    assert readers_outside_the_package(sources) == []


def test_a_tally_that_read_the_movements_would_fail():
    found = offences(
        {
            "reader.py": (
                '"""A docstring may speak of app.parts.models and of parts_stock_movement."""\n'
                "from app.parts import public\n"
                "from app.parts.public import article_levels\n"
                "from app.parts.models.movement import StockMovement\n"
                "from app.parts import services\n"
                "def f(db, Base):\n"
                "    import app.parts.services.stock\n"
                "    import importlib\n"
                "    importlib.import_module('app.parts.models.movement')\n"
                "    db.execute(text('SELECT quantity FROM PARTS_STOCK_MOVEMENT'))\n"
                "    return Base.metadata.tables['parts_stock_movement']\n"
            ),
            "sub/deep.py": "from sqlalchemy import text\nfrom app.db import Base\n",
        }
    )

    assert found == [
        "reader.py:4: imports app.parts.models.movement",
        "reader.py:4: imports app.parts.models.movement.StockMovement",
        "reader.py:5: imports app.parts.services",
        "reader.py:7: imports app.parts.services.stock",
        "reader.py:8: imports importlib",
        "reader.py:9: names 'app.parts.models' in a string",
        "reader.py:10: reaches for .execute",
        "reader.py:10: names 'PARTS_S' in a string",
        "reader.py:11: names 'parts_s' in a string",
        "reader.py:11: reaches for .metadata",
        "sub/deep.py:1: imports sqlalchemy",
        "sub/deep.py:1: imports sqlalchemy.text",
        "sub/deep.py:2: imports app.db",
        "sub/deep.py:2: imports app.db.Base",
    ]


def test_a_reader_kept_elsewhere_would_fail():
    reader = "class Shelf:\n    def places(self): ...\n    def averages(self): ...\n"

    assert readers_outside_the_package(
        {
            "parts/tally/nexotec.py": reader,
            "parts/test_kan965_stock.py": "import x\n\n" + reader,
            "aftersales/test_positions.py": "class Half:\n    def places(self): ...\n",
        }
    ) == ["parts/test_kan965_stock.py:3: the reader Shelf lives outside tests/parts/tally/"]
