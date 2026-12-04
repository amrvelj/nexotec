"""KAN-963 criterion 2 (ADR-260): each tally «is kept by the test itself and not read from
Nexotec's movements».

The tallies and their reader see Nexotec as a user and as a caller of `app.parts.public` do. A
tally that read the movement table would agree with whatever the code under test wrote. So,
for every file under `tests/parts/tally/` (sub-packages included):

- **imports are an allow-list**: the standard library, `pytest`, this package itself, and
  `app.parts.public` — nothing else. Not Parts' models, services or reconciliation; not
  `app.parts` as a package to walk down from; not `sqlalchemy` or `app.db`; not a helper
  elsewhere under `tests/` that could do the reading for it; not `importlib`;
- no `.execute(…)`, `.query(…)`, `.scalars(…)`, `.scalar(…)` and no `.metadata` — a session is
  passed on to `public`, never asked directly;
- no string that names a module of Parts' models or services or a table of Parts (`parts_…`).

And a **reader** — a class that answers both `places` and `averages` — lives in that package
and nowhere else under `tests/`.

Docstrings are prose and are not judged. Not seen (stated, not hidden): a name built at run
time; an object handed in from outside the package and asked with a method not listed above
(`session.get(cls, id)` on a mapped class a test passed in); a reader whose two answers are
split over two classes or assigned instead of defined; and what a function of
`app.parts.public` itself reads — what `public` may hand out is KAN-965's to decide, with
ADR-260's rule in hand.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_TESTS = _PACKAGE.parents[1]
_OWN = ("tests", "parts", "tally")
_ALLOWED_ROOTS = frozenset(sys.stdlib_module_names) - {"importlib"} | {"pytest"}
_PUBLIC = ("app", "parts", "public")
_FORBIDDEN_ATTRIBUTES = ("execute", "query", "scalars", "scalar", "metadata")
_FORBIDDEN_TEXT = re.compile(r"app\.parts\.(models|services|reconciliation)\b|\bparts_[a-z]", re.IGNORECASE)


def _docstrings(tree: ast.AST) -> set[int]:
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def _allowed(module: tuple[str, ...]) -> bool:
    if module[: len(_OWN)] == _OWN:
        return True
    if module[:3] == _PUBLIC:
        return True
    return bool(module) and module[0] in _ALLOWED_ROOTS


def _imported(node: ast.Import | ast.ImportFrom, *, package: tuple[str, ...]) -> list[tuple[str, ...]]:
    """Every module the statement brings in, relative names resolved against `package`."""

    if isinstance(node, ast.Import):
        return [tuple(alias.name.split(".")) for alias in node.names]
    if node.level:
        base = package[: len(package) - (node.level - 1)]
    else:
        base = ()
    module = (*base, *((node.module or "").split(".") if node.module else ()))
    # `from app.parts import public` brings in app.parts.public; `from x import name` a name of x.
    return [module] if _allowed(module) else [(*module, alias.name) for alias in node.names]


def offences(sources: dict[str, str]) -> list[str]:
    """`sources` is {path relative to the tally package: source}."""

    found: list[tuple[str, int, int, str]] = []
    for name, source in sorted(sources.items()):
        tree = ast.parse(source, filename=name)
        prose = _docstrings(tree)
        package = (*_OWN, *Path(name).with_suffix("").parts[:-1])
        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)

            def say(what: str, name: str = name, line: int = line) -> None:
                found.append((name, line, len(found), f"{name}:{line}: {what}"))

            if isinstance(node, ast.Import | ast.ImportFrom):
                for module in _imported(node, package=package):
                    if not _allowed(module):
                        say(f"imports {'.'.join(module)}")
            elif isinstance(node, ast.Attribute) and node.attr in _FORBIDDEN_ATTRIBUTES:
                say(f"reaches for .{node.attr}")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in prose
                and (match := _FORBIDDEN_TEXT.search(node.value))
            ):
                say(f"names {match.group(0)!r} in a string")
    # In reading order: file, then line; within a line, by what it says.
    return [
        message for _name, _line, _order, message in sorted(found, key=lambda entry: (entry[0], entry[1], entry[3]))
    ]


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
                "import random\n"
                "from decimal import Decimal\n"
                "import pytest\n"
                "from app.parts import public\n"
                "from app.parts.public import article_levels\n"
                "from tests.parts.tally.pieces import Place\n"
                "from . import runner\n"
                "from app.parts.models.movement import StockMovement\n"
                "from app.parts import services\n"
                "from app import parts\n"
                "import app.parts\n"
                "from tests.parts.support import movement_rows\n"
                "from .. import support\n"
                "def f(db, Base, cls):\n"
                "    import app.parts.services.stock\n"
                "    import importlib\n"
                "    importlib.import_module('app.parts.models.movement')\n"
                "    db.execute(text('SELECT quantity FROM PARTS_STOCK_MOVEMENT'))\n"
                "    db.query(cls).all(); db.scalars(cls); db.scalar(cls)\n"
                "    return Base.metadata.tables['parts_stock_movement']\n"
            ),
            "sub/deep.py": "from sqlalchemy import text\nfrom app.db import Base\nfrom .. import pieces\nfrom ... import support\n",
        }
    )

    assert found == [
        "reader.py:9: imports app.parts.models.movement.StockMovement",
        "reader.py:10: imports app.parts.services",
        "reader.py:11: imports app.parts",
        "reader.py:12: imports app.parts",
        "reader.py:13: imports tests.parts.support.movement_rows",
        "reader.py:14: imports tests.parts.support",
        "reader.py:16: imports app.parts.services.stock",
        "reader.py:17: imports importlib",
        "reader.py:18: names 'app.parts.models' in a string",
        "reader.py:19: names 'PARTS_S' in a string",
        "reader.py:19: reaches for .execute",
        "reader.py:20: reaches for .query",
        "reader.py:20: reaches for .scalar",
        "reader.py:20: reaches for .scalars",
        "reader.py:21: names 'parts_s' in a string",
        "reader.py:21: reaches for .metadata",
        "sub/deep.py:1: imports sqlalchemy.text",
        "sub/deep.py:2: imports app.db.Base",
        "sub/deep.py:4: imports tests.parts.support",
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
