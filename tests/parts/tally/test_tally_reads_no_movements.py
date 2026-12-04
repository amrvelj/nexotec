"""KAN-963 criterion 2 (ADR-260): each tally «is kept by the test itself and not read from
Nexotec's movements».

Nothing in `tests/parts/tally/` imports Parts' models or services: the tallies and their reader
see Nexotec as a user and as a caller of `app.parts.public` do. A tally that read the movement
table would agree with whatever the code under test wrote.
"""

from __future__ import annotations

import ast
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_FORBIDDEN = ("app.parts.models", "app.parts.services", "app.parts.reconciliation")


def forbidden_imports(sources: dict[str, str]) -> list[str]:
    found: list[str] = []
    for name, source in sorted(sources.items()):
        for node in ast.walk(ast.parse(source, filename=name)):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                module = node.module or ""
                modules = [module, *(f"{module}.{alias.name}" for alias in node.names)]
            else:
                continue
            found.extend(
                f"{name}:{node.lineno}: imports {module}"
                for module in modules
                if any(module == bad or module.startswith(bad + ".") for bad in _FORBIDDEN)
            )
    return found


def test_the_tally_package_imports_no_model_and_no_service_of_parts():
    sources = {path.name: path.read_text(encoding="utf-8") for path in sorted(_PACKAGE.glob("*.py"))}
    assert {"pieces.py", "average_price.py", "runner.py"} <= set(sources)

    assert forbidden_imports(sources) == []


def test_a_tally_that_read_the_movements_would_fail():
    found = forbidden_imports(
        {
            "reader.py": (
                "from app.parts import public\n"
                "from app.parts.public import article_levels\n"
                "from app.parts.models.movement import StockMovement\n"
                "from app.parts import services\n"
                "def f():\n"
                "    import app.parts.services.stock\n"
            )
        }
    )

    assert found == [
        "reader.py:3: imports app.parts.models.movement",
        "reader.py:3: imports app.parts.models.movement.StockMovement",
        "reader.py:4: imports app.parts.services",
        "reader.py:6: imports app.parts.services.stock",
    ]
