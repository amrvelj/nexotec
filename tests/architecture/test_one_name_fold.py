"""KAN-985 criterion 4, KAN-1029: how a list compares two names «ignoring case» is one function,
`app/core/text_fold.py::fold_name`. No other module of `app/` defines a `fold_name` of its own —
a second copy drifts from the first (say, one starts ignoring accents and the other does not).
Use the core function; a different comparison is a different name and an ADR."""

import ast
from pathlib import Path

_APP = Path(__file__).resolve().parents[2] / "app"
_THE_ONE = _APP / "core" / "text_fold.py"


def _definitions_of_fold_name(root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == "fold_name" or isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "fold_name" for target in node.targets
            ):
                found.append(f"{path.relative_to(root.parent)}:{node.lineno}")
    return found


def test_fold_name_is_defined_once_in_app_core():
    assert _definitions_of_fold_name(_APP) == [f"app/core/text_fold.py:{_line_of_the_one()}"]


def _line_of_the_one() -> int:
    tree = ast.parse(_THE_ONE.read_text(encoding="utf-8"))
    return next(node.lineno for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "fold_name")


def test_the_guard_finds_a_second_copy(tmp_path):
    (tmp_path / "app" / "core").mkdir(parents=True)
    (tmp_path / "app" / "core" / "text_fold.py").write_text("def fold_name(name):\n    return name\n")
    (tmp_path / "app" / "parts").mkdir()
    (tmp_path / "app" / "parts" / "models.py").write_text("def fold_name(name):\n    return name.casefold()\n")
    (tmp_path / "app" / "parts" / "other.py").write_text("fold_name = str.casefold\n")

    assert _definitions_of_fold_name(tmp_path / "app") == [
        "app/core/text_fold.py:1",
        "app/parts/models.py:1",
        "app/parts/other.py:1",
    ]
