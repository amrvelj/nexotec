"""Architecture test (KAN-1339, ADR-162): the checks and paged reads that name the vehicle record of
every Betrieb's rows are for Vehicle's nightly reconciliation and the fill of the cars a group knows
(`app/group_vehicle_fill.py`) alone.

Each reads one context's rows over ALL Betriebe (rule 10, ADR-107), out of
`test_no_cross_context_orm_query.py`'s sight, since the model is named inside its owner. In a request
it would be a cross-tenant read. A new caller is an ADR plus an entry here.
"""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_APP = _REPO_ROOT / "app"

# The name, and the context that owns it.
_OWNERS = {
    "vehicles_named_by_stock_items": "inventory",
    "vehicles_named_by_service_orders": "aftersales",
    "vehicles_named_by_valuations": "valuation",
    "vehicles_named_by_offers": "sales",
    "vehicles_named_by_contracts": "sales",
    "vehicles_named_by_vehicle_parties": "contact",
    "stock_item_vehicle_check": "inventory",
    "service_order_vehicle_check": "aftersales",
    "valuation_vehicle_check": "valuation",
    "offer_trade_in_vehicle_check": "sales",
    "contract_trade_in_vehicle_check": "sales",
    "vehicle_party_vehicle_check": "contact",
}
_FILL = "app/group_vehicle_fill.py"
_RECONCILIATION = "app/vehicle/reconciliation.py"


def _offenders(sources: dict[str, str]) -> list[str]:
    """«path: name» for every use outside the owner, the fill (reads) and Vehicle's reconciliation (checks)."""

    return [
        f"{path}: {name}"
        for path, text in sorted(sources.items())
        for name, owner in _OWNERS.items()
        if re.search(rf"\b{name}\b", text)
        and not path.startswith(f"app/{owner}/")
        and path != (_RECONCILIATION if name.endswith("_check") else _FILL)
    ]


def test_only_the_fill_and_the_reconciliation_read_the_cars_of_every_betrieb():
    sources = {str(path.relative_to(_REPO_ROOT)): path.read_text() for path in sorted(_APP.rglob("*.py"))}

    assert _offenders(sources) == []


def test_no_owner_uses_its_own_in_a_request():
    """Beyond their definition and `public.py`, not even the owning context names them."""

    uses = {
        name: [
            str(path.relative_to(_APP))
            for path in sorted((_APP / owner).rglob("*.py"))
            if re.search(rf"\b{name}\b", path.read_text())
        ]
        for name, owner in _OWNERS.items()
    }
    assert {name: files for name, files in uses.items() if len(files) != 2 or f"{_OWNERS[name]}/public.py" not in files} == {}


def test_every_name_is_still_used_where_it_is_meant_for():
    fill, reconciliation = (_REPO_ROOT / _FILL).read_text(), (_REPO_ROOT / _RECONCILIATION).read_text()
    assert [name for name in _OWNERS if name not in (reconciliation if name.endswith("_check") else fill)] == []


def test_the_guard_reports_a_caller_in_a_request():
    assert _offenders({
        "app/sales/services/offer.py": "from app.valuation.public import vehicles_named_by_valuations\n",
        "app/vehicle/services/search.py": "from app.inventory.public import stock_item_vehicle_check\n",
        "app/valuation/services/valuation_refs.py": "def vehicles_named_by_valuations(): ...\n",
        _FILL: "vehicles_named_by_valuations",
        _RECONCILIATION: "stock_item_vehicle_check",
    }) == [
        "app/sales/services/offer.py: vehicles_named_by_valuations",
        "app/vehicle/services/search.py: stock_item_vehicle_check",
    ]
