"""KAN-963 (ruling 196, check 201): a Betrieb that first holds Aftersales gets Nexotec's five
units — Stück, Satz, Liter, Meter, Gramm — once ever.

Each test starts from Platform's real fact (`set_entitlements`) and delivers it through the
worker's own registration. Pinned: the name in the Betrieb's default correspondence language
and the other three as translations; names and «takes decimals», nothing else; a redelivery,
a re-grant and a restatement copy nothing, so a unit the Betrieb removed or renamed never
comes back; the switch «Parts» alone copies nothing (ADR-258); a name the Betrieb already
uses is left alone; two copies racing end in one. What a sample is and how it follows the
Betrieb's language: `test_kan963_unit_samples.py`."""

import threading
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit_model import AuditEvent
from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.core.outbox_transport import InProcessTransport
from app.core.permissions import ModuleCode
from app.core.processed_event_model import ProcessedEvent
from app.core.text_fold import fold_name
from app.parts.models.master_data import NAME_LENGTH, Unit
from app.parts.models.starting_set import StartingSet
from app.parts.services import master_data as lists
from app.parts.services import starting_units as units
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.services import entitlement
from app.platform.organisation.services.entitlement_facts import (
    MODULE_ENTITLEMENT_GRANTED_EVENT,
    restate_module_granted,
)
from app.worker import register_handlers
from tests.identity_support import create_dealership
from tests.postgres_only import ROW_LOCKS
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock

# Ruling 196, in Anto's order, with «takes decimals» (decision 189).
ANTO_UNITS = [("Stück", False), ("Satz", False), ("Liter", True), ("Meter", True), ("Gramm", True)]


def _factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _transport(engine) -> InProcessTransport:
    transport = InProcessTransport(_factory(engine))
    register_handlers(transport)
    return transport


def _betrieb(client, db: Session, *, language: SwissLanguage = SwissLanguage.DE) -> Dealership:
    dealership = db.get(Dealership, uuid.UUID(create_dealership(client)))
    dealership.default_correspondence_language = language
    db.commit()
    return dealership


def _grant(db: Session, dealership: Dealership, modules: set[ModuleCode]) -> list[OutboxMessage]:
    """Platform's real write; returns the facts it stated."""

    before = set(db.scalars(select(OutboxMessage.id)))
    entitlement.set_entitlements(db, dealership=dealership, modules=modules, actor_id=uuid.uuid4())
    return [
        message
        for message in db.scalars(
            select(OutboxMessage).where(OutboxMessage.event_type == MODULE_ENTITLEMENT_GRANTED_EVENT)
        )
        if message.id not in before
    ]


def _aftersales(messages: list[OutboxMessage]) -> OutboxMessage:
    [message] = [m for m in messages if m.payload["module"] == "aftersales"]
    return message


def _units(db: Session, dealership_id) -> list[Unit]:
    db.expire_all()
    return list(db.scalars(select(Unit).where(Unit.tenant_id == dealership_id).order_by(Unit.sort_order)))


def _markers(db: Session, dealership_id) -> int:
    """The units' markers of the Betrieb (the article groups have a marker of their own)."""

    return db.scalar(
        select(func.count())
        .select_from(StartingSet)
        .where(StartingSet.tenant_id == dealership_id, StartingSet.set_code == units.THE_SET.code)
    )


# --- the content -------------------------------------------------------------------------------


def test_the_set_is_antos_five_units_in_four_languages_with_stable_codes():
    assert [(seed.names[SwissLanguage.DE], seed.takes_decimals) for seed in units.UNITS_OF_THE_SET] == ANTO_UNITS
    codes = [seed.code for seed in units.UNITS_OF_THE_SET]
    assert len(set(codes)) == len(codes) and all(code.startswith("unit.") for code in codes)
    for seed in units.UNITS_OF_THE_SET:
        assert set(seed.names) == set(SwissLanguage)
        assert all(name and name == lists.clean_name(name) and len(name) <= NAME_LENGTH for name in seed.names.values())
    for language in SwissLanguage:
        # Unique per language, case ignored — or a copy would refuse its own entry.
        names = [fold_name(seed.names[language]) for seed in units.UNITS_OF_THE_SET]
        assert len(set(names)) == len(names), language


def test_an_entry_of_the_set_has_names_and_takes_decimals_and_nothing_else():
    """Nexotec ships no figure (section 5)."""

    for seed in units.UNITS_OF_THE_SET:
        assert set(vars(seed)) == {"code", "names", "fields"}
        assert set(seed.fields) == {"takes_decimals"}


# --- the copy ----------------------------------------------------------------------------------


@pytest.mark.parametrize("language", [SwissLanguage.DE, SwissLanguage.IT])
def test_the_copy_arrives_in_four_languages_named_in_the_betriebs_language(client, db_session, engine, language):
    dealership = _betrieb(client, db_session, language=language)
    message = _aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES}))

    _transport(engine).deliver(message)

    rows = _units(db_session, dealership.id)
    assert [(row.seed_code, row.name, row.takes_decimals) for row in rows] == [
        (seed.code, seed.names[language], seed.takes_decimals) for seed in units.UNITS_OF_THE_SET
    ]
    for row, seed in zip(rows, units.UNITS_OF_THE_SET, strict=True):
        assert row.name_translations == {lang.value: name for lang, name in seed.names.items() if lang != language}
        assert row.version == 1 and row.created_by is None
        # Ruling 174: a sample until the manager changes or confirms it.
        assert row.is_sample is True
    marker = db_session.scalars(
        select(StartingSet).where(StartingSet.tenant_id == dealership.id, StartingSet.set_code == "units")
    ).one()
    assert (marker.edition, marker.source_event_id) == (units.EDITION, message.id)


def test_the_copy_is_audited_once_as_the_systems(client, db_session, engine):
    dealership = _betrieb(client, db_session)
    message = _aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES}))
    _transport(engine).deliver(message)

    [row] = [
        row
        for row in db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.tenant_id == dealership.id,
                AuditEvent.entity_type == "parts_starting_set",
                AuditEvent.action == "starting_set_copied",
            )
        )
        if row.after["set"] == units.THE_SET.code
    ]
    assert row.actor_id is None and row.entity_type == "parts_starting_set"
    assert (row.after["edition"], row.after["language"]) == (units.EDITION, "de")
    assert row.after["sourceEventId"] == str(message.id)
    assert [(entry["seedCode"], entry["takesDecimals"]) for entry in row.after["units"]] == [
        (seed.code, seed.takes_decimals) for seed in units.UNITS_OF_THE_SET
    ]
    assert row.after["skipped"] == []


# --- once per Betrieb, ever (check 201) ----------------------------------------------------------


def test_a_redelivery_copies_nothing(client, db_session, engine):
    dealership = _betrieb(client, db_session)
    message = _aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES}))
    transport = _transport(engine)
    transport.deliver(message)
    transport.deliver(message)

    assert len(_units(db_session, dealership.id)) == len(units.UNITS_OF_THE_SET)
    assert _markers(db_session, dealership.id) == 1


def test_a_lost_processed_event_row_still_copies_nothing_twice(client, db_session, engine):
    """The marker, not only the harness."""

    dealership = _betrieb(client, db_session)
    message = _aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES}))
    transport = _transport(engine)
    transport.deliver(message)
    db_session.query(ProcessedEvent).filter(
        ProcessedEvent.event_id == message.id, ProcessedEvent.consumer_name == "parts.starting_units_on_module_granted"
    ).delete()
    db_session.commit()
    transport.deliver(message)

    assert len(_units(db_session, dealership.id)) == len(units.UNITS_OF_THE_SET)
    assert _markers(db_session, dealership.id) == 1


def test_check_201_a_unit_removed_or_renamed_does_not_come_back(client, db_session, engine):
    """Check 201: the Betrieb removes «Satz» and renames «Stück»; a later re-grant and a
    restatement of the fact bring neither back."""

    dealership = _betrieb(client, db_session)
    transport = _transport(engine)
    transport.deliver(_aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES})))
    by_code = {row.seed_code: row for row in _units(db_session, dealership.id)}
    actor = uuid.uuid4()
    lists.delete_entry(
        db_session, lists.UNITS, dealership_id=dealership.id, entry_id=by_code["unit.set"].id,
        expected_version=by_code["unit.set"].version, actor_id=actor,
    )
    lists.change_entry(
        db_session, lists.UNITS, dealership_id=dealership.id, entry_id=by_code["unit.piece"].id,
        expected_version=by_code["unit.piece"].version, actor_id=actor, changes={"name": "Stk"},
    )
    db_session.commit()

    _grant(db_session, dealership, set())  # withdrawn
    transport.deliver(_aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES})))
    before = set(db_session.scalars(select(OutboxMessage.id)))
    restate_module_granted(db_session, module=ModuleCode.AFTERSALES)
    db_session.commit()
    [restated] = [
        message
        for message in db_session.scalars(select(OutboxMessage).where(OutboxMessage.tenant_id == dealership.id))
        if message.id not in before
    ]
    transport.deliver(restated)

    assert [(row.seed_code, row.name) for row in _units(db_session, dealership.id)] == [
        ("unit.piece", "Stk"), ("unit.litre", "Liter"), ("unit.metre", "Meter"), ("unit.gram", "Gramm"),
    ]
    assert _markers(db_session, dealership.id) == 1


def test_the_switch_parts_alone_copies_nothing(client, db_session, engine):
    """ADR-258: the area is Aftersales'; the switch «Parts» is not it."""

    dealership = _betrieb(client, db_session)
    messages = _grant(db_session, dealership, {ModuleCode.SALES, ModuleCode.PARTS})
    assert {m.payload["module"] for m in messages} == {"sales", "parts"}
    transport = _transport(engine)
    for message in messages:
        transport.deliver(message)

    assert _units(db_session, dealership.id) == []
    assert _markers(db_session, dealership.id) == 0


@ROW_LOCKS
def test_two_copies_racing_for_one_betrieb_end_in_one(client, db_session, engine):
    dealership = _betrieb(client, db_session)
    factory = _factory(engine)
    first = factory()
    results: list[bool] = []
    try:
        assert units.copy_starting_units(first, dealership_id=dealership.id, source_event_id=None) is True

        def second() -> None:
            session = factory()
            try:
                results.append(units.copy_starting_units(session, dealership_id=dealership.id, source_event_id=None))
                session.commit()
            finally:
                session.close()

        thread = threading.Thread(target=second)
        thread.start()
        wait_until_a_backend_waits_on_a_lock(engine)
        first.commit()
        thread.join(LOCK_WAIT_SECONDS)
    finally:
        first.close()

    assert results == [False]
    assert len(_units(db_session, dealership.id)) == len(units.UNITS_OF_THE_SET)
    assert _markers(db_session, dealership.id) == 1


# --- the Betrieb's own units ---------------------------------------------------------------------


def test_a_name_the_betrieb_already_uses_is_left_alone(client, db_session, engine):
    dealership = _betrieb(client, db_session)
    own = lists.create_entry(
        db_session, lists.UNITS, dealership_id=dealership.id, actor_id=uuid.uuid4(), name="liter", sort_order=4,
    )
    db_session.commit()

    _transport(engine).deliver(_aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES})))

    rows = _units(db_session, dealership.id)
    assert rows[0].id == own.id
    # The Betrieb's unit stays its own: its name, its «takes decimals», no seed code.
    assert (rows[0].name, rows[0].takes_decimals, rows[0].seed_code, rows[0].version) == ("liter", False, None, 1)
    assert rows[0].is_sample is False
    assert [(row.seed_code, row.sort_order) for row in rows[1:]] == [
        (seed.code, 5 + i) for i, seed in enumerate(s for s in units.UNITS_OF_THE_SET if s.code != "unit.litre")
    ]
    [audit] = [
        row
        for row in db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.tenant_id == dealership.id,
                AuditEvent.entity_type == "parts_starting_set",
                AuditEvent.action == "starting_set_copied",
            )
        )
        if row.after["set"] == units.THE_SET.code
    ]
    assert audit.after["skipped"] == ["unit.litre"]
