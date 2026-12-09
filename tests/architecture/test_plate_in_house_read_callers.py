"""KAN-814 part 4a (ADR-085 amended, Anto, 2026-11-30) and KAN-964 (amended again, Anto,
2026-12-09, D4 = A): the plate reads not counted toward the per-user limit —
`vehicle.public.current_plates_in_house` (the workshop's phone) and
`vehicle.public.current_plate_for_billing_package` (the one car of an order, at «Rechnungsbereit») —
have a closed list of callers.

They trust their caller that the cars they name are the caller's own (in its house, or the car
of its order); the limit (ADR-085: nobody browses the Kontrollschild register) holds only while
no other module names cars to them. What this proves, by reading the source (`ast`, no
database): no module under `app/` or `scripts/` names them (or Vehicle's
`read_current_plates_in_house`) except Vehicle's own door (`public.py`) and the workshop's
reads below. A new caller is an
amendment of ADR-085, then an entry here — never an entry alone.
"""

import ast
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_UNCOUNTED_READS = {"current_plates_in_house", "current_plate_for_billing_package", "read_current_plates_in_house"}
_CALLERS = {
    # Vehicle's door, which hands the guard's read out.
    "app/vehicle/public.py",
    # The technician's phone: P1 and the search over the cars in the house.
    "app/aftersales/services/technician_day.py",
    # The technician's phone: P2, the job (`job_read(with_plate=True)`).
    "app/aftersales/services/workshop_read.py",
    # KAN-964 D4 = A (Anto, 2026-12-09; ADR-327): the billing package names its order's one car's plate.
    "app/aftersales/services/billing.py",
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


def _callers(root: Path) -> set[str]:
    found: set[str] = set()
    for top in ("app", "scripts"):
        for path in sorted((root / top).rglob("*.py")):
            if _UNCOUNTED_READS & _names_used(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
                found.add(path.relative_to(root).as_posix())
    return found


def test_only_the_workshops_reads_name_plates_uncounted() -> None:
    assert _callers(_ROOT) == _CALLERS


def test_self_test_a_new_caller_is_reported(tmp_path: Path) -> None:
    for where, text in {
        "app/sales/browse.py": "from app.vehicle.public import current_plates_in_house\n",
        "app/vehicle/api/plates.py": "from app.vehicle.services import plate_read_guard\nplate_read_guard.read_current_plates_in_house\n",
        "scripts/export.py": "import app.vehicle.public as v\nv.current_plates_in_house\n",
        "app/vehicle/services/plate_read_guard.py": "def read_current_plates_in_house(): ...\n",
    }.items():
        (tmp_path / where).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / where).write_text(text, encoding="utf-8")
    assert _callers(tmp_path) == {"app/sales/browse.py", "app/vehicle/api/plates.py", "scripts/export.py"}
