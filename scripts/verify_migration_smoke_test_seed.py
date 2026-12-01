"""Companion to scripts/seed_migration_smoke_test.py (PR-3, CI only):
confirms the seeded rows survived an alembic upgrade untouched — same
values, same relationships, no duplicates, nothing silently dropped.

Looks everything up by the seed's fixed, known values (dealer legal name,
contact number, Typenschein number) rather than by ID passed between CI steps —
keeps this script self-contained, no state to thread through the workflow.

Always runs AFTER `alembic upgrade heads` (this PR's own migrations) — see
seed_migration_smoke_test.py's own docstring for why *that* script has to
juggle two schema states and this one doesn't: by the time this runs, the
schema always matches this PR's current ORM classes (Dealership, not
Dealer; Contact.group_id, not tenant_id).

Since KAN-79 the seed carries no legacy vehicle, transaction or custody row
(its docstring says why). KAN-697: it runs only in the upgrade-from-main job,
whose seed (`--upgrade-from-main`) writes one vehicle-mdm record and one
`vehicle_party` row on it; both are checked here.

Usage: DMS_DATABASE_URL=... DMS_TAX_ID_ENCRYPTION_KEY=... python scripts/verify_migration_smoke_test_seed.py
"""

import datetime as dt
import importlib.util
import sys
from pathlib import Path
from typing import NoReturn

from migration_smoke_test_catalogue import SMOKE_TEST_VEHICLE_NUMBER, SMOKE_TEST_VEHICLE_VIN
from migration_smoke_test_vehicle_party import SMOKE_TEST_PARTY_EFFECTIVE_FROM, SMOKE_TEST_PARTY_ROLE
from sqlalchemy import select

from app.contact.models.contact import (
    Contact,
    ContactEmail,
    ContactExternalId,
    ContactNumberSequence,
    ContactPhone,
    ContactRoleAssignment,
)
from app.contact.models.vehicle_party import VehicleParty
from app.core.blind_index import uid_search_key
from app.db import SessionLocal
from app.platform.identity.models.user import User
from app.platform.organisation.models.dealership import Dealership, DealershipKind
from app.vehicle.models.catalogue import ModelVariant, TypeApproval, VariantTypeApproval
from app.vehicle.models.provider import ProviderCodeMap
from app.vehicle.models.vehicle_mdm import VehicleMdm

# The seeded dealer Betriebe; the platform tenant (KAN-221) is counted on its own below.
_EXPECTED_ROW_COUNTS = {
    Dealership: 2,
    User: 1,
    Contact: 1,
    ContactNumberSequence: 1,
    ContactPhone: 1,
    ContactEmail: 1,
    ContactExternalId: 1,
    ModelVariant: 1,
    TypeApproval: 1,
    # The m2m migration's backfill (or the new-schema seed) makes exactly
    # one link for the one seeded (variant, Typenschein) pair.
    VariantTypeApproval: 1,
    # KAN-697: the upgrade-from-main seed's car and its one owner.
    VehicleMdm: 1,
    VehicleParty: 1,
}

_CATALOGUE_TYPE_APPROVAL_NUMBER = "SMK001"
_CATALOGUE_VARIANT_NAME = "Smoke Variant 1.4 TB"
_CATALOGUE_FIRST_REGISTRATION_FROM = dt.date(2015, 6, 1)


def fail(message: str) -> NoReturn:
    print(f"FAIL: {message}")
    sys.exit(1)


def _load_vehicle_migration(pattern: str, name: str):
    versions = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "vehicle"
    (path,) = sorted(versions.glob(pattern))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_code_map_seed_migration():
    return _load_vehicle_migration("7c4e9a2b6d13_*.py", "kan38_pr2c_code_map_seed")


def _verify_auto_i_dat_code_map(db) -> None:
    """KAN-38 PR 2c — after a real `alembic upgrade heads` every seeded
    auto_i_dat mapping is present with the seeded target (the row counts above
    prove execution, not content). The R-C-5 invariant — 112 is a stroke
    count, never a drivetrain — is asserted where it is defined:
    tests/vehicle/test_provider_code_map_seed.py.
    """

    seed = _load_code_map_seed_migration()
    rows = db.scalars(select(ProviderCodeMap).where(ProviderCodeMap.provider == seed.PROVIDER)).all()
    by_key = {(r.vehicle_kind, r.code_group, r.provider_code): (r.canonical_list_code, r.canonical_value_code) for r in rows}

    missing = [
        (kind, code_group, code)
        for kind, code_group, code, list_code, value_code in seed.SEED_ROWS
        if by_key.get((kind, code_group, code)) != (list_code, value_code)
    ]
    if missing:
        fail(f"auto_i_dat code map: {len(missing)} seeded mapping(s) missing or re-pointed after the upgrade, e.g. {missing[:3]}")

    # KAN-587 — the identAPI's six size classes (`category` 1-6, passenger cars), seeded by `8e2b6c4f1a97`.
    size_classes = _load_vehicle_migration("8e2b6c4f1a97_*.py", "kan587_size_class_code_map")
    missing_size_classes = [
        category
        for category, size_class in size_classes.SIZE_CLASS_BY_CATEGORY.items()
        if by_key.get((size_classes.PASSENGER_CAR_KIND, size_classes.CODE_GROUP, category))
        != (size_classes.CODE_GROUP, size_class)
    ]
    if missing_size_classes:
        fail(f"auto_i_dat code map: size class(es) not seeded for category {missing_size_classes} (KAN-587)")


def _verify_vehicle_party(db, *, contact_id) -> None:
    """KAN-697: the party row seeded on main's schema still names the seeded
    contact and vehicle-mdm record, as a current owner, with its label."""

    vehicle = db.scalar(select(VehicleMdm).where(VehicleMdm.vin == SMOKE_TEST_VEHICLE_VIN))
    if vehicle is None:
        fail("seeded vehicle-mdm record not found")
    if vehicle.vehicle_number != SMOKE_TEST_VEHICLE_NUMBER:
        fail(f"vehicle_mdm.vehicle_number round-tripped wrong: {vehicle.vehicle_number!r}")
    party = db.scalar(select(VehicleParty).where(VehicleParty.vehicle_id == vehicle.id))
    if party is None:
        fail("seeded vehicle_party row not found on the seeded vehicle")
    if party.contact_id != contact_id:
        fail("vehicle_party.contact_id no longer names the seeded contact")
    if party.role != SMOKE_TEST_PARTY_ROLE or party.effective_to is not None:
        fail(f"vehicle_party should be a current {SMOKE_TEST_PARTY_ROLE.value}: {party.role!r}, {party.effective_to!r}")
    if party.effective_from != SMOKE_TEST_PARTY_EFFECTIVE_FROM:
        fail(f"vehicle_party.effective_from round-tripped wrong: {party.effective_from!r}")
    if (party.vehicle_vin, party.vehicle_number) != (SMOKE_TEST_VEHICLE_VIN, SMOKE_TEST_VEHICLE_NUMBER):
        fail(f"vehicle_party's vehicle label round-tripped wrong: {party.vehicle_vin!r}, {party.vehicle_number!r}")
    if party.merged_into_contact_id is not None or party.merged_into_vehicle_id is not None:
        fail("vehicle_party gained a merge mark in the upgrade")


def _load_smoke_seed_script():
    """scripts/seed_migration_smoke_test.py, loaded by path (scripts/ is not a
    package): the UID constants both scripts agree on live there."""

    path = Path(__file__).with_name("seed_migration_smoke_test.py")
    spec = importlib.util.spec_from_file_location("seed_migration_smoke_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    smoke_seed = _load_smoke_seed_script()
    db = SessionLocal()
    try:
        for model, expected in _EXPECTED_ROW_COUNTS.items():
            stmt = select(model).where(Dealership.kind == DealershipKind.DEALER) if model is Dealership else select(model)
            actual = len(db.scalars(stmt).all())
            if actual != expected:
                fail(f"{model.__tablename__}: expected {expected} row(s), found {actual}")
        # KAN-221 PR-1: the platform migration creates the one platform tenant.
        platforms = db.scalars(select(Dealership).where(Dealership.kind == DealershipKind.PLATFORM)).all()
        if len(platforms) != 1:
            fail(f"dealership: expected the one platform tenant, found {len(platforms)}")

        dealership = db.scalar(select(Dealership).where(Dealership.legal_name == "Migration Smoke Test AG"))
        if dealership is None:
            fail("seeded dealership not found")
        # KAN-197: the valid old tax_id was converted into the public uid; the
        # one that fails the check digit was reported and left NULL (seeded
        # that way on the new schema, converted that way from main's).
        if dealership.uid != smoke_seed.SMOKE_TEST_UID:
            fail(f"dealership.uid round-tripped wrong: {dealership.uid!r} (expected {smoke_seed.SMOKE_TEST_UID})")
        invalid = db.scalar(
            select(Dealership).where(Dealership.legal_name == smoke_seed.SMOKE_TEST_INVALID_UID_LEGAL_NAME)
        )
        if invalid is None:
            fail("seeded invalid-UID dealership not found")
        if invalid.uid is not None:
            fail(f"dealership with an invalid old tax_id should have uid NULL, found {invalid.uid!r}")

        contact = db.scalar(select(Contact).where(Contact.contact_number == "K-000001"))
        if contact is None:
            fail("seeded contact not found")
        if contact.group_id != dealership.dealer_group_id:
            fail("contact.group_id no longer points at the seeded dealership's group")
        # KAN-464: seeded on main's schema (backfilled by the migration) or on
        # the branch's (seeded with it), the contact holds exactly the
        # customer role.
        open_roles = db.scalars(
            select(ContactRoleAssignment.role).where(ContactRoleAssignment.contact_id == contact.id, ContactRoleAssignment.valid_to.is_(None))
        ).all()
        if [role.value for role in open_roles] != ["customer"]:
            fail(f"seeded contact should hold the customer role once, holds {[r.value for r in open_roles]}")
        # KAN-819: the encrypted UID survived, and its search key was
        # backfilled (from main's schema) or seeded (on the branch's) equal to
        # the application's. The UID is a fixture, not a real one.
        if contact.tax_id != smoke_seed.SMOKE_TEST_CONTACT_UID:
            fail("seeded contact's tax_id did not round-trip")
        if contact.tax_id_search_key != uid_search_key(smoke_seed.SMOKE_TEST_CONTACT_UID):
            fail(f"contact.tax_id_search_key not backfilled: {contact.tax_id_search_key!r}")

        approval = db.scalar(
            select(TypeApproval).where(TypeApproval.type_approval_number == _CATALOGUE_TYPE_APPROVAL_NUMBER)
        )
        if approval is None:
            fail("seeded type approval not found — number did not survive the m2m migration")
        variant = db.scalar(select(ModelVariant).where(ModelVariant.name == _CATALOGUE_VARIANT_NAME))
        if variant is None:
            fail("seeded model variant not found")
        links = approval.variant_links
        if len(links) != 1:
            fail(f"expected exactly one variant link on the seeded Typenschein, found {len(links)}")
        if links[0].model_variant_id != variant.id:
            fail("the backfilled link does not point at the seeded model variant")
        if links[0].first_registration_from != _CATALOGUE_FIRST_REGISTRATION_FROM:
            fail(
                "first_registration_from did not migrate onto the link: "
                f"{links[0].first_registration_from!r}"
            )

        _verify_vehicle_party(db, contact_id=contact.id)
        _verify_auto_i_dat_code_map(db)

        print("OK: all seeded rows survived the upgrade untouched.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
