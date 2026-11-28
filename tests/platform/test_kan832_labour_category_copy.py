"""KAN-832 — «Copy configuration from a sister Betrieb» copies the Betrieb's
labour-rate categories (KAN-220's subset; D-A-19; the Aftersales PRD's 8.1):
each active category's name and translations, matched by name with case
ignored (one the target already has is left as it is), an inactive one not
copied; never a rate, an agreement or an allocation (ruling 178); the dry run
lists exactly what the commit does, with one `configuration_copied` row."""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.audit_model import AuditEvent
from app.core.money import PriceEntry
from app.core.permissions import ModuleCode
from app.platform.administration.services.configuration_copy import SUMMARY_ACTION
from app.platform.identity.models.user import User
from app.platform.identity.models.user_labour_category import UserLabourCategory
from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.labour_rate import (
    LabourRate,
    LabourRateAgreement,
    LabourRateAgreementKind,
    LabourRateCategory,
)
from app.platform.organisation.services import labour_rates as rates
from app.platform.organisation.services import setting_store as store
from app.platform.organisation.services.labour_rate_settings import RATES_ENTERED_KEY
from tests.platform.test_configuration_copy import _copy, _entitle, _pair, _rows

SUBSET = "labour_rate_categories"


def _session(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def _category(engine, dealership, name, translations=None, *, active=True):
    db = _session(engine)
    try:
        category = rates.create_category(
            db, dealership_id=uuid.UUID(dealership), name=name, name_translations=translations, actor_id=None
        )
        if not active:
            category.is_active = False
        db.commit()
        return category.id
    finally:
        db.close()


def _priced(engine, dealership, category_id):
    """A rate at the seat, an agreement and a person in the category: what is never copied."""

    db = _session(engine)
    try:
        dealership_id = uuid.UUID(dealership)
        slot = store.get_slot(db, dealership_id=dealership_id, location_id=None, key=RATES_ENTERED_KEY)
        store.change_setting(
            db,
            dealership_id=dealership_id,
            location_id=None,
            key=RATES_ENTERED_KEY,
            value="net",
            expected_version=slot.version,
            actor_id=None,
        )
        today = rates.today()
        seat = db.scalar(select(Location.id).where(Location.tenant_id == dealership_id))
        rates.create_rate(
            db,
            dealership_id=dealership_id,
            category_id=category_id,
            location_id=seat,
            valid_from=today,
            amount=Decimal("150.00"),
            entered=PriceEntry.NET,
            actor_id=None,
            on=today,
        )
        rates.create_agreement(
            db,
            dealership_id=dealership_id,
            contact=rates.AgreementContact(id=uuid.uuid4(), label="Helvetia Versicherungen"),
            category_id=category_id,
            kind=LabourRateAgreementKind.RATE,
            valid_from=today,
            amount=Decimal("120.00"),
            entered=PriceEntry.NET,
            actor_id=None,
            on=today,
        )
        person = db.scalar(select(User.id).where(User.tenant_id == dealership_id).limit(1))
        db.add(UserLabourCategory(dealership_id=dealership_id, user_id=person, category_id=category_id))
        db.commit()
    finally:
        db.close()


def _aftersales_pair(client, engine):
    source, target, _user, in_target, _in_source = _pair(client, engine)
    _entitle(engine, source, target, modules=(ModuleCode.AFTERSALES,))
    return source, target, in_target


def _categories(engine, dealership):
    return sorted(
        (
            (c.name, c.name_translations, c.is_active)
            for c in _rows(engine, LabourRateCategory, dealership_id=uuid.UUID(dealership))
        ),
        key=lambda row: row[0],
    )


def test_active_categories_are_copied_by_name_never_rates_or_agreements(client, engine):
    source, target, in_target = _aftersales_pair(client, engine)
    mechanics = _category(engine, source, "Mechanik", {"fr": "Mécanique", "it": "Meccanica", "en": "Mechanics"})
    _category(engine, source, "Karosserie")
    _category(engine, source, "Lackierung", active=False)
    _category(engine, target, "karosserie", {"en": "Bodywork"})
    _priced(engine, source, mechanics)

    response = _copy(client, target, in_target, source, dry_run=False, subsets=(SUBSET,))

    assert response.status_code == 200, response.text
    outcomes = {(item["key"], item["outcome"]) for item in response.json()["items"]}
    assert outcomes == {("Mechanik", "created"), ("Karosserie", "unchanged")}
    assert _categories(engine, target) == [
        ("Mechanik", {"en": "Mechanics", "fr": "Mécanique", "it": "Meccanica"}, True),
        ("karosserie", {"en": "Bodywork"}, True),
    ]
    assert _rows(engine, LabourRate, dealership_id=uuid.UUID(target)) == []
    assert _rows(engine, LabourRateAgreement, dealership_id=uuid.UUID(target)) == []
    # Nor the people in a category (allocations): the source's allocation stays the source's.
    assert _rows(engine, UserLabourCategory, dealership_id=uuid.UUID(target)) == []
    assert len(_rows(engine, UserLabourCategory, dealership_id=uuid.UUID(source))) == 1


def test_an_inactive_category_of_the_target_still_counts_as_the_same_name(client, engine):
    source, target, in_target = _aftersales_pair(client, engine)
    _category(engine, source, "Diagnose")
    _category(engine, target, "DIAGNOSE", active=False)

    response = _copy(client, target, in_target, source, dry_run=False, subsets=(SUBSET,))

    assert [(i["key"], i["outcome"]) for i in response.json()["items"]] == [("Diagnose", "unchanged")]
    assert _categories(engine, target) == [("DIAGNOSE", None, False)]


def test_the_dry_run_lists_exactly_what_the_commit_does_and_one_summary_row_is_written(client, engine):
    source, target, in_target = _aftersales_pair(client, engine)
    _category(engine, source, "Mechanik")
    _category(engine, source, "Reifen")
    _category(engine, target, "Reifen")
    audit_before = {row.id for row in _rows(engine, AuditEvent, tenant_id=uuid.UUID(target))}

    preview = _copy(client, target, in_target, source, dry_run=True, subsets=(SUBSET,))
    assert preview.status_code == 200, preview.text
    assert _categories(engine, target) == [("Reifen", None, True)]
    assert {row.id for row in _rows(engine, AuditEvent, tenant_id=uuid.UUID(target))} == audit_before

    committed = _copy(client, target, in_target, source, dry_run=False, subsets=(SUBSET,))
    strip = lambda body: {k: v for k, v in body.items() if k != "dryRun"}
    assert strip(committed.json()) == strip(preview.json())
    assert [name for name, *_ in _categories(engine, target)] == ["Mechanik", "Reifen"]

    new_rows = [row for row in _rows(engine, AuditEvent, tenant_id=uuid.UUID(target)) if row.id not in audit_before]
    summaries = [row for row in new_rows if row.action == SUMMARY_ACTION]
    assert len(summaries) == 1
    assert summaries[0].after["subsets"] == [SUBSET]
    assert summaries[0].after["counts"] == {"created": 1, "overwritten": 0, "unchanged": 1, "skipped": 0}
    # The category itself went through its own write path, audited as a create.
    assert [row.action for row in new_rows if row.entity_type == "labour_rate_category"] == ["create"]


def test_without_aftersales_in_both_betriebe_the_subset_is_one_skipped_item(client, engine):
    source, target, _user, in_target, _in_source = _pair(client, engine)
    _entitle(engine, source, modules=(ModuleCode.AFTERSALES,))
    _category(engine, source, "Mechanik")

    response = _copy(client, target, in_target, source, dry_run=False, subsets=(SUBSET,))

    assert response.status_code == 200, response.text
    assert [(i["key"], i["outcome"], i["reason"]) for i in response.json()["items"]] == [
        (SUBSET, "skipped", "module_not_held")
    ]
    assert _categories(engine, target) == []
