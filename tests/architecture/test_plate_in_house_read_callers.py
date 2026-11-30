"""KAN-814 part 4a (ADR-085 amended, Anto, 2026-11-30): the one plate read not counted toward
the per-user limit, `vehicle.public.current_plates_in_house`, has a closed list of callers.

It trusts its caller that the cars it names are in the caller's house; the limit (ADR-085:
nobody browses the Kontrollschild register) holds only while no other module names cars to
it. What this proves, by reading the source (`ast`, no database): no module under `app/`
outside the vehicle context names `current_plates_in_house` (or Vehicle's
`read_current_plates_in_house`) except the workshop's phone reads below. A new caller is an
amendment of ADR-085, then an entry here — never an entry alone.
"""

import ast
from pathlib import Path

_APP = Path(__file__).resolve().parent.parent.parent / "app"
_UNCOUNTED_READS = {"current_plates_in_house", "read_current_plates_in_house"}
_CALLERS = {
    # The technician's phone: P1 and the search over the cars in the house.
    "app/aftersales/services/technician_day.py",
    # The technician's phone: P2, the job (`job_read(with_plate=True)`).
    "app/aftersales/services/workshop_read.py",
}


def _names_used(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.name for alias in node.names)
    return names


def _callers(app: Path) -> set[str]:
    found: set[str] = set()
    for path in sorted(app.rglob("*.py")):
        relative = path.relative_to(app)
        if relative.parts[0] == "vehicle":
            continue
        if _UNCOUNTED_READS & _names_used(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            found.add(f"app/{relative.as_posix()}")
    return found


def test_only_the_workshops_phone_reads_plates_uncounted() -> None:
    assert _callers(_APP) == _CALLERS


def test_self_test_a_new_caller_is_reported(tmp_path: Path) -> None:
    (tmp_path / "sales").mkdir()
    (tmp_path / "sales" / "browse.py").write_text(
        "from app.vehicle.public import current_plates_in_house\n", encoding="utf-8"
    )
    (tmp_path / "vehicle").mkdir()
    (tmp_path / "vehicle" / "public.py").write_text("def current_plates_in_house(): ...\n", encoding="utf-8")
    assert _callers(tmp_path) == {"app/sales/browse.py"}
