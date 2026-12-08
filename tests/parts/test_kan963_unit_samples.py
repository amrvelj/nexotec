"""KAN-963 (ruling 174; ADR-222; KAN-841's rule): a unit copied from Nexotec's starting set is
a **sample** until the manager changes or confirms it, and while it is one it follows the
Betrieb's default correspondence language.

The language tests start from Platform's real write (the manager's PATCH of the Betrieb) and
deliver its fact through the worker's own registration. Pinned: a sample is renamed into the
language as it now stands, the old name moving into the translations; it stays a sample; a
unit the Betrieb changed, confirmed or made itself is never touched; a name the list already
uses is left alone and named in the audit row; a redelivery and a late older fact change
nothing; the name key follows the rename."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.audit_model import AuditEvent
from app.core.i18n import SwissLanguage
from app.core.permissions import ModuleCode
from app.core.processed_event_model import ProcessedEvent
from app.core.text_fold import fold_name
from app.parts.consumers import SAMPLE_NAMES_CONSUMER_NAME
from app.parts.models.master_data import Unit
from app.parts.models.starting_set import StartingSet
from app.parts.services import master_data as lists
from app.parts.services import starting_units as units
from app.platform.organisation.models.dealership import Dealership
from tests import parts_support as p
from tests.parts.test_kan963_starting_units import _aftersales, _betrieb, _grant, _transport, _units
from tests.planning.test_kan841_sample_names_follow_the_language import _manager, _set_language, _updated_facts

FR, IT = SwissLanguage.FR, SwissLanguage.IT


def _with_units(client, db, engine) -> Dealership:
    dealership = _betrieb(client, db)
    _transport(engine).deliver(_aftersales(_grant(db, dealership, {ModuleCode.AFTERSALES})))
    db.expire_all()
    return db.get(Dealership, dealership.id)


def _renamed_rows(db, dealership_id) -> list[AuditEvent]:
    """The units' renamings (the article groups' samples are renamed under a row of their own)."""

    return [
        row
        for row in db.scalars(
            select(AuditEvent).where(
                AuditEvent.tenant_id == dealership_id,
                AuditEvent.entity_type == "parts_starting_set",
                AuditEvent.action == "starting_set_renamed",
            )
        )
        if row.after["set"] == "units"
    ]


# --- a copied unit is a sample --------------------------------------------------------------------


def test_the_copied_units_are_samples_and_a_unit_the_betrieb_made_is_not(client, db_session, engine):
    dealership = _with_units(client, db_session, engine)
    own = lists.create_entry(
        db_session, lists.UNITS, dealership_id=dealership.id, actor_id=uuid.uuid4(), name="Dose", sort_order=9
    )
    db_session.commit()

    rows = _units(db_session, dealership.id)
    assert [(row.seed_code is not None, row.is_sample) for row in rows] == [(True, True)] * 5 + [(False, False)]
    assert rows[-1].id == own.id


def test_only_a_unit_of_the_set_can_be_a_sample(client, db_session, engine):
    """The table's own rule: a sample names the entry of the set it came from."""

    dealership = _betrieb(client, db_session)
    db_session.add(Unit(tenant_id=dealership.id, name="Dose", is_sample=True))
    with pytest.raises(IntegrityError, match="ck_parts_unit_sample_has_seed"):
        db_session.flush()
    db_session.rollback()


# --- the samples follow the language --------------------------------------------------------------


def test_the_untouched_samples_take_the_new_language_the_old_name_moving_to_the_translations(
    client, db_session, engine
):
    dealership = _with_units(client, db_session, engine)
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200
    [fact] = _updated_facts(db_session, dealership.id)

    _transport(engine).deliver(fact)

    rows = _units(db_session, dealership.id)
    assert [(row.seed_code, row.name) for row in rows] == [(seed.code, seed.names[FR]) for seed in units.UNITS_OF_THE_SET]
    for row, seed in zip(rows, units.UNITS_OF_THE_SET, strict=True):
        assert row.is_sample is True and row.version == 2 and row.updated_by is None
        assert row.name_translations == {lang.value: name for lang, name in seed.names.items() if lang != FR}
        assert row.name_key == fold_name(seed.names[FR])
    [audit] = _renamed_rows(db_session, dealership.id)
    marker = db_session.scalars(
        select(StartingSet).where(StartingSet.tenant_id == dealership.id, StartingSet.set_code == "units")
    ).one()
    assert audit.actor_id is None and audit.entity_id == marker.id
    assert audit.after["language"] == "fr" and audit.after["sourceEventId"] == str(fact.id)
    assert audit.after["units"][0] == {
        "id": str(rows[0].id), "seedCode": "unit.piece", "from": "Stück", "name": "Pièce",
    }
    assert len(audit.after["units"]) == 5 and audit.after["skipped"] == []


def test_the_name_key_follows_the_rename(client, db_session, engine):
    """The name a sample left is free again; the one it took is taken — whatever the case."""

    dealership = _with_units(client, db_session, engine)
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200
    _transport(engine).deliver(_updated_facts(db_session, dealership.id)[-1])
    boss = p.headers(client, db_session, dealership.id, manager=True)
    path = f"{p.base(dealership.id)}/units"

    taken = client.post(path, json={"name": "PIÈCE"}, headers=boss)
    assert taken.status_code == 409, taken.text
    assert client.post(path, json={"name": "Stück"}, headers=boss).status_code == 201


def test_a_changed_a_confirmed_and_an_own_unit_never_change(client, db_session, engine):
    dealership = _with_units(client, db_session, engine)
    by_code = {row.seed_code: row for row in _units(db_session, dealership.id)}
    actor = uuid.uuid4()
    lists.change_entry(
        db_session, lists.UNITS, dealership_id=dealership.id, entry_id=by_code["unit.piece"].id,
        expected_version=1, actor_id=actor, changes={"name": "Stk"},
    )
    lists.confirm_entry(
        db_session, lists.UNITS, dealership_id=dealership.id, entry_id=by_code["unit.set"].id,
        expected_version=1, actor_id=actor,
    )
    lists.create_entry(
        db_session, lists.UNITS, dealership_id=dealership.id, actor_id=actor, name="Dose",
        name_translations={"it": "Barattolo"}, sort_order=9,
    )
    db_session.commit()
    assert _set_language(client, db_session, dealership.id, "it").status_code == 200

    _transport(engine).deliver(_updated_facts(db_session, dealership.id)[-1])

    assert [(row.seed_code, row.name, row.is_sample, row.version) for row in _units(db_session, dealership.id)] == [
        ("unit.piece", "Stk", False, 2),
        ("unit.set", "Satz", False, 2),
        ("unit.litre", "Litro", True, 2),
        ("unit.metre", "Metro", True, 2),
        ("unit.gram", "Grammo", True, 2),
        (None, "Dose", False, 1),
    ]
    [audit] = _renamed_rows(db_session, dealership.id)
    assert [entry["seedCode"] for entry in audit.after["units"]] == ["unit.litre", "unit.metre", "unit.gram"]


def test_a_name_the_list_already_uses_is_left_alone_and_named_in_the_audit(client, db_session, engine):
    dealership = _with_units(client, db_session, engine)
    lists.create_entry(db_session, lists.UNITS, dealership_id=dealership.id, actor_id=uuid.uuid4(), name="LITRE")
    db_session.commit()
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200

    _transport(engine).deliver(_updated_facts(db_session, dealership.id)[-1])

    rows = {row.seed_code: row for row in _units(db_session, dealership.id)}
    assert (rows["unit.litre"].name, rows["unit.litre"].version, rows["unit.litre"].is_sample) == ("Liter", 1, True)
    assert rows["unit.metre"].name == "Mètre"
    [audit] = _renamed_rows(db_session, dealership.id)
    assert audit.after["skipped"] == ["unit.litre"]


def test_a_sample_whose_languages_do_not_say_which_its_name_is_in_is_left_alone(client, db_session, engine):
    dealership = _with_units(client, db_session, engine)
    piece = _units(db_session, dealership.id)[0]
    piece.name_translations = {"fr": "Pièce"}  # a writer past the service: two languages missing
    db_session.commit()
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200

    _transport(engine).deliver(_updated_facts(db_session, dealership.id)[-1])

    rows = _units(db_session, dealership.id)
    assert (rows[0].name, rows[0].version) == ("Stück", 1) and rows[1].name == "Jeu"
    assert _renamed_rows(db_session, dealership.id)[0].after["skipped"] == ["unit.piece"]


def test_a_redelivery_renames_nothing_also_with_the_processed_event_row_lost(client, db_session, engine):
    dealership = _with_units(client, db_session, engine)
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200
    [fact] = _updated_facts(db_session, dealership.id)
    transport = _transport(engine)
    transport.deliver(fact)
    transport.deliver(fact)
    db_session.query(ProcessedEvent).filter(
        ProcessedEvent.event_id == fact.id, ProcessedEvent.consumer_name == SAMPLE_NAMES_CONSUMER_NAME
    ).delete()
    db_session.commit()
    transport.deliver(fact)

    assert all(row.version == 2 for row in _units(db_session, dealership.id))
    assert len(_renamed_rows(db_session, dealership.id)) == 1


def test_a_late_older_fact_follows_the_language_as_it_now_stands(client, db_session, engine):
    """Delivery is unordered: the fact for FR arriving after the one for IT leaves the samples
    in IT, the language the Betrieb has now."""

    dealership = _with_units(client, db_session, engine)
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200
    assert _set_language(client, db_session, dealership.id, "it").status_code == 200
    to_fr, to_it = _updated_facts(db_session, dealership.id)
    transport = _transport(engine)

    transport.deliver(to_it)
    transport.deliver(to_fr)

    rows = _units(db_session, dealership.id)
    assert [row.name for row in rows] == [seed.names[IT] for seed in units.UNITS_OF_THE_SET]
    assert all(row.version == 2 for row in rows)
    assert len(_renamed_rows(db_session, dealership.id)) == 1


def test_another_change_of_the_betrieb_renames_nothing(client, db_session, engine):
    dealership = _with_units(client, db_session, engine)
    response = client.patch(
        f"/v1/dealerships/{dealership.id}",
        json={"website": "www.garage-kan963.example"},
        headers={**_manager(dealership.id), "If-Match": str(dealership.version)},
    )
    assert response.status_code == 200, response.text
    [fact] = _updated_facts(db_session, dealership.id)
    assert fact.payload["changedFields"] == ["website"]

    _transport(engine).deliver(fact)

    assert all(row.version == 1 for row in _units(db_session, dealership.id))
    assert _renamed_rows(db_session, dealership.id) == []


def test_a_betrieb_without_samples_gets_no_audit_row(client, db_session, engine):
    dealership = _betrieb(client, db_session)
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200

    _transport(engine).deliver(_updated_facts(db_session, dealership.id)[-1])

    assert _units(db_session, dealership.id) == [] and _renamed_rows(db_session, dealership.id) == []
