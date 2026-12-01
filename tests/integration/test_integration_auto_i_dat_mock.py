"""MockAutoIDatAdapter — the invariants a consumer would otherwise get wrong
(the demo provider's fixtures are demo data; asserting that a fixture returns
what was just written into it pins nothing).

Since KAN-550 the mock speaks the identAPI only: a Wechselschild is several
Vehicle Build rows, and the demo variants carry auto-i's own codes as the
identAPI sends them, so the code map seeded for `auto_i_dat` (copied to the
demo provider by `scripts/seed_demo_provider_code_map.py`) resolves every
coded field — the SOAP-era vehicle kind `1` and gearbox `A`/`M` left with the
SOAP shapes.
"""

import importlib.util
from pathlib import Path

import pytest

from app.integration.adapters.auto_i_dat_mock import MockAutoIDatAdapter

_DEMO_FZ_KEYS = ("FZ100001", "FZ100002", "FZ100003")
# VariantMasterData attribute -> the code map's code_group (catalogue_sync's keying).
_CODED_FIELDS = {
    "fuel_type_code": "fuel_type",
    "body_style_code": "body_style",
    "drivetrain_code": "drivetrain",
    "transmission_code": "transmission",
    "consumption_norm_code": "consumption_norm",
}
# The same fields as the identAPI's caption groups name them.
_CAPTION_GROUPS = {
    "vehicle_kind_code": "type",
    "fuel_type_code": "fuel",
    "body_style_code": "body",
    "drivetrain_code": "drive",
    "transmission_code": "gearbox",
}


def _seeded_code_map() -> set[tuple[str, str, str]]:
    versions = Path(__file__).resolve().parent.parent.parent / "alembic" / "versions" / "vehicle"
    (path,) = sorted(versions.glob("7c4e9a2b6d13_*.py"))
    spec = importlib.util.spec_from_file_location("kan38_pr2c_code_map_seed", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {(kind, code_group, code) for kind, code_group, code, _list, _value in module.SEED_ROWS}


def _demo_variants():
    adapter = MockAutoIDatAdapter()
    variants = [adapter.fetch_variant(fz_key) for fz_key in _DEMO_FZ_KEYS]
    assert all(v is not None for v in variants)
    return variants


def test_a_wechselschild_plate_is_two_built_vehicles():
    """A plate can name more than one vehicle (Wechselschild), so the answer
    is a list and a caller must never assume one row."""

    adapter = MockAutoIDatAdapter()
    assert len(adapter.identify_by_plate("ZH123456")) == 1

    wechselschild = adapter.identify_by_plate("ZH999999")
    assert len(wechselschild) == 2
    assert {p.brand_name for p in wechselschild} == {"Alfa Romeo", "Volkswagen"}


def test_every_demo_code_resolves_through_the_seeded_code_map():
    seeded = _seeded_code_map()
    unmapped = []
    for variant in _demo_variants():
        kind = variant.vehicle_kind_code
        if (kind, "vehicle_kind", kind) not in seeded:
            unmapped.append((variant.fz_key, "vehicle_kind", kind))
        for attribute, code_group in _CODED_FIELDS.items():
            code = getattr(variant, attribute)
            if code is not None and (kind, code_group, code) not in seeded:
                unmapped.append((variant.fz_key, code_group, code))
    assert unmapped == []


def test_every_demo_code_has_a_caption():
    captions = {(c.group, c.code) for c in MockAutoIDatAdapter().fetch_captions("de")}
    missing = [
        (variant.fz_key, group, getattr(variant, attribute))
        for variant in _demo_variants()
        for attribute, group in _CAPTION_GROUPS.items()
        if getattr(variant, attribute) is not None and (group, getattr(variant, attribute)) not in captions
    ]
    assert missing == []


def test_the_demo_brand_tree_is_one_brand_of_one_kind_under_the_model_groups_the_browse_lists():
    """KAN-892: the demo provider serves the brand tree's shape, so the demo
    and the staging seed browse from it; its model-group keys are the ones the
    model-group list names, its codes the variants' own."""

    adapter = MockAutoIDatAdapter()
    tree = adapter.fetch_catalogue_tree(vehicle_kind_code="01", brand=" volkswagen ")
    assert tree.brand == "Volkswagen"
    (version,) = tree.versions
    master = adapter.fetch_variant(version.fz_key)
    assert master is not None and master.brand_display_name == "Volkswagen"
    groups = adapter.list_catalogue_model_groups(vehicle_kind_code="01", brand="Volkswagen")
    assert version.model_group_key in {g.model_group_key for g in groups}
    assert (version.fuel_code, version.gearbox_code, version.kw) == (master.fuel_type_code, master.transmission_code, master.kw)
    assert (version.vehicle_type, version.vehicle_type_nr) == ("passenger", "01"), "the type as the identAPI delivers it"
    assert adapter.fetch_catalogue_tree(vehicle_kind_code="03", brand="Volkswagen").versions == [], "one vehicle type"
    assert adapter.fetch_catalogue_tree(vehicle_kind_code="01", brand="Nichtmarke").versions == []
    with pytest.raises(KeyError):
        adapter.fetch_catalogue_tree(vehicle_kind_code="09", brand="Volkswagen")
