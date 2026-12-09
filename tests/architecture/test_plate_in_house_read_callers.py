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
_PHONE = frozenset({"current_plates_in_house"})
_BILLING = frozenset({"current_plate_for_billing_package"})
# Each caller and the uncounted reads it may name — per name, so a caller admitted for one read
# cannot take up another (the phone's multi-car read is not the package's one car, and back).
_CALLERS: dict[str, frozenset[str]] = {
    # Vehicle's door, which hands the guard's read out.
    "app/vehicle/public.py": frozenset(_UNCOUNTED_READS),
    # The technician's phone: P1 and the search over the cars in the house.
    "app/aftersales/services/technician_day.py": _PHONE,
    # The technician's phone: P2, the job (`job_read(with_plate=True)`).
    "app/aftersales/services/workshop_read.py": _PHONE,
    # KAN-964 D4 = A (Anto, 2026-12-09; ADR-327): the billing package names its order's one car's plate.
    "app/aftersales/services/billing.py": _BILLING,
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


def _callers(root: Path) -> dict[str, set[str]]:
    """Each module naming an uncounted read, with the reads it names."""

    found: dict[str, set[str]] = {}
    for top in ("app", "scripts"):
        for path in sorted((root / top).rglob("*.py")):
            named = _UNCOUNTED_READS & _names_used(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
            if named:
                found[path.relative_to(root).as_posix()] = named
    return found


def _outside_the_list(found: dict[str, set[str]]) -> dict[str, set[str]]:
    return {path: names - _CALLERS.get(path, frozenset()) for path, names in found.items()
            if names - _CALLERS.get(path, frozenset())}


def test_only_the_workshops_reads_name_plates_uncounted() -> None:
    found = _callers(_ROOT)
    assert set(found) == set(_CALLERS)
    assert _outside_the_list(found) == {}


def test_self_test_a_new_caller_is_reported(tmp_path: Path) -> None:
    for where, text in {
        "app/sales/browse.py": "from app.vehicle.public import current_plates_in_house\n",
        "app/vehicle/api/plates.py": "from app.vehicle.services import plate_read_guard\nplate_read_guard.read_current_plates_in_house\n",
        "scripts/export.py": "import app.vehicle.public as v\nv.current_plates_in_house\n",
        "app/vehicle/services/plate_read_guard.py": "def read_current_plates_in_house(): ...\n",
        "app/sales/invoice.py": "from app.vehicle.public import current_plate_for_billing_package\n",
        # A listed caller naming a read it is not admitted for (KAN-964 review: per name, not per file).
        "app/aftersales/services/billing.py": "from app.vehicle.public import current_plates_in_house\n",
        "app/aftersales/services/workshop_read.py": "import app.vehicle.public as v\nv.current_plate_for_billing_package\n",
    }.items():
        (tmp_path / where).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / where).write_text(text, encoding="utf-8")
    found = _callers(tmp_path)
    assert set(found) == {"app/sales/browse.py", "app/vehicle/api/plates.py", "scripts/export.py", "app/sales/invoice.py",
                          "app/aftersales/services/billing.py", "app/aftersales/services/workshop_read.py"}
    assert _outside_the_list(found) == {
        "app/sales/browse.py": {"current_plates_in_house"},
        "app/vehicle/api/plates.py": {"read_current_plates_in_house"},
        "scripts/export.py": {"current_plates_in_house"},
        "app/sales/invoice.py": {"current_plate_for_billing_package"},
        "app/aftersales/services/billing.py": {"current_plates_in_house"},
        "app/aftersales/services/workshop_read.py": {"current_plate_for_billing_package"},
    }
