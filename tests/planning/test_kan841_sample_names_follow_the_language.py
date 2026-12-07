"""KAN-841 (Anto, 2026-11-26 and 2026-11-27, option A): a Betrieb sets its
correspondence language on the Betrieb screen in Dealer Administration (the
manager's PATCH `defaultCorrespondenceLanguage`, audited); platform states
`platform.dealership.updated` with the field in the same transaction; planning
renames the entries that are still samples into that language — the old name
moves into the translations — and never touches one the Betrieb changed or
confirmed.

Also pinned here (the ticket's criteria 2 and 4): the restatement's dry run
refuses a commit, and a Betrieb that holds Aftersales but never received the
fact gets its sets from a restated one."""

import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.planning.models.lists import TechnicianType, WorkplaceType
from app.planning.models.starting_set import StartingSet
from app.planning.services import lists
from app.planning.services import starting_sets as sets
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.services.dealership_facts import DEALERSHIP_UPDATED_EVENT
from scripts import restate_module_entitlements as restate
from tests.planning.test_kan808_starting_sets import _aftersales, _betrieb, _entries, _grant, _transport
from tests.platform.test_dealership import _bearer, _token


def _manager(dealership_id: uuid.UUID) -> dict[str, str]:
    return _bearer(_token(tenant_id=dealership_id, is_dealer_manager=True))


def _with_sets(client, db, engine) -> Dealership:
    dealership = _betrieb(client, db)
    _transport(engine).deliver(_aftersales(_grant(db, dealership, {ModuleCode.AFTERSALES})))
    db.expire_all()
    return db.get(Dealership, dealership.id)


def _set_language(client, db, dealership_id: uuid.UUID, language: str):
    db.expire_all()
    version = db.get(Dealership, dealership_id).version
    return client.patch(
        f"/v1/dealerships/{dealership_id}",
        json={"defaultCorrespondenceLanguage": language},
        headers={**_manager(dealership_id), "If-Match": str(version)},
    )


def _updated_facts(db, dealership_id: uuid.UUID) -> list[OutboxMessage]:
    db.expire_all()
    return list(
        db.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.event_type == DEALERSHIP_UPDATED_EVENT, OutboxMessage.aggregate_id == dealership_id)
            .order_by(OutboxMessage.id)
        )
    )


# --- platform: the field, its audit and its fact ----------------------------------


def test_the_manager_sets_the_language_and_platform_states_it_with_the_change(client, db_session, engine):
    dealership = _betrieb(client, db_session)

    response = _set_language(client, db_session, dealership.id, "fr")

    assert response.status_code == 200, response.text
    assert response.json()["defaultCorrespondenceLanguage"] == "fr"
    [fact] = _updated_facts(db_session, dealership.id)
    assert fact.payload["changedFields"] == ["defaultCorrespondenceLanguage"]
    assert fact.payload["dealership"]["defaultCorrespondenceLanguage"] == "fr"
    assert fact.payload["version"] == response.json()["version"]
    [audit] = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_type == "dealership", AuditEvent.entity_id == dealership.id, AuditEvent.action == "update"
        )
    ).all()
    assert audit.before == {"default_correspondence_language": "de"}
    assert audit.after == {"default_correspondence_language": "fr"}


def test_the_same_language_again_states_nothing_and_null_is_refused(client, db_session):
    dealership = _betrieb(client, db_session)

    assert _set_language(client, db_session, dealership.id, "de").status_code == 200
    assert _updated_facts(db_session, dealership.id) == []
    refused = _set_language(client, db_session, dealership.id, None)
    assert refused.status_code == 422, refused.text
    assert _set_language(client, db_session, dealership.id, "rm").status_code == 422


def test_a_website_change_alone_renames_nothing(client, db_session, engine):
    dealership = _with_sets(client, db_session, engine)
    response = client.patch(
        f"/v1/dealerships/{dealership.id}",
        json={"website": "www.garage-kan841.example"},
        headers={**_manager(dealership.id), "If-Match": str(dealership.version)},
    )
    assert response.status_code == 200, response.text
    [fact] = _updated_facts(db_session, dealership.id)
    assert fact.payload["changedFields"] == ["website"]

    _transport(engine).deliver(fact)

    rows = _entries(db_session, WorkplaceType, dealership.id)
    assert [row.name for row in rows] == [entry.names[SwissLanguage.DE] for entry in sets.WORKPLACE_TYPES]
    assert all(row.version == 1 for row in rows)


# --- planning: the samples follow ---------------------------------------------------


def test_the_untouched_samples_take_the_new_language_the_old_name_moving_to_the_translations(
    client, db_session, engine
):
    dealership = _with_sets(client, db_session, engine)
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200
    [fact] = _updated_facts(db_session, dealership.id)

    _transport(engine).deliver(fact)

    for model, entries in ((TechnicianType, sets.TECHNICIAN_TYPES), (WorkplaceType, sets.WORKPLACE_TYPES)):
        rows = _entries(db_session, model, dealership.id)
        assert [(row.seed_code, row.name) for row in rows] == [(e.code, e.names[SwissLanguage.FR]) for e in entries]
        for row, entry in zip(rows, entries, strict=True):
            assert row.is_sample is True and row.version == 2 and row.updated_by is None
            assert row.name_translations == {
                lang.value: name for lang, name in entry.names.items() if lang != SwissLanguage.FR
            }
    [audit] = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.tenant_id == dealership.id,
            # Planning's own row: Parts renames its unit samples on the same fact (KAN-963).
            AuditEvent.entity_type == "planning_starting_set",
            AuditEvent.action == "starting_set_renamed",
        )
    ).all()
    marker = db_session.scalars(select(StartingSet).where(StartingSet.tenant_id == dealership.id)).one()
    assert audit.actor_id is None and audit.entity_id == marker.id
    assert audit.after["language"] == "fr" and audit.after["sourceEventId"] == str(fact.id)
    assert audit.after["technicianTypes"][0] == {
        "id": audit.after["technicianTypes"][0]["id"],
        "seedCode": "technician.apprentice",
        "from": "Lernender",
        "name": "Apprenti",
    }
    assert audit.after["skipped"] == {"technicianTypes": [], "workplaceTypes": []}


def test_a_changed_or_confirmed_entry_never_changes(client, db_session, engine):
    dealership = _with_sets(client, db_session, engine)
    lift, bay, *_rest = _entries(db_session, WorkplaceType, dealership.id)
    lists.change_entry(
        db_session,
        lists.WORKPLACE_TYPES,
        dealership_id=dealership.id,
        entry_id=lift.id,
        expected_version=lift.version,
        changes={"name": "Grosse Hebebühne"},
        actor_id=uuid.uuid4(),
    )
    lists.confirm_entry(
        db_session,
        lists.WORKPLACE_TYPES,
        dealership_id=dealership.id,
        entry_id=bay.id,
        expected_version=bay.version,
        actor_id=uuid.uuid4(),
    )
    db_session.commit()
    assert _set_language(client, db_session, dealership.id, "it").status_code == 200

    _transport(engine).deliver(_updated_facts(db_session, dealership.id)[-1])

    rows = {row.seed_code: row for row in _entries(db_session, WorkplaceType, dealership.id)}
    assert rows["workplace.lift"].name == "Grosse Hebebühne"
    assert rows["workplace.bay_without_lift"].name == "Arbeitsplatz ohne Hebebühne"
    assert rows["workplace.diagnosis"].name == "Postazione di diagnosi"


def test_a_name_the_list_already_uses_is_left_alone_and_named_in_the_audit(client, db_session, engine):
    dealership = _with_sets(client, db_session, engine)
    lists.create_entry(
        db_session,
        lists.WORKPLACE_TYPES,
        dealership_id=dealership.id,
        name="wash bay",
        actor_id=uuid.uuid4(),
    )
    db_session.commit()
    assert _set_language(client, db_session, dealership.id, "en").status_code == 200

    _transport(engine).deliver(_updated_facts(db_session, dealership.id)[-1])

    rows = {row.seed_code: row for row in _entries(db_session, WorkplaceType, dealership.id)}
    assert rows["workplace.wash_bay"].name == "Waschplatz" and rows["workplace.wash_bay"].version == 1
    assert rows["workplace.lift"].name == "Lift"
    [audit] = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.tenant_id == dealership.id,
            # Planning's own row: Parts renames its unit samples on the same fact (KAN-963).
            AuditEvent.entity_type == "planning_starting_set",
            AuditEvent.action == "starting_set_renamed",
        )
    ).all()
    assert audit.after["skipped"] == {"technicianTypes": [], "workplaceTypes": ["workplace.wash_bay"]}


def test_a_late_older_fact_follows_the_language_as_it_now_stands(client, db_session, engine):
    """Delivery is unordered: the fact for FR arriving after the one for IT
    leaves the samples in IT, the language the Betrieb has now."""

    dealership = _with_sets(client, db_session, engine)
    assert _set_language(client, db_session, dealership.id, "fr").status_code == 200
    assert _set_language(client, db_session, dealership.id, "it").status_code == 200
    to_fr, to_it = _updated_facts(db_session, dealership.id)
    transport = _transport(engine)

    transport.deliver(to_it)
    transport.deliver(to_fr)

    rows = _entries(db_session, TechnicianType, dealership.id)
    assert [row.name for row in rows] == [entry.names[SwissLanguage.IT] for entry in sets.TECHNICIAN_TYPES]
    assert all(row.version == 2 for row in rows)


def test_back_to_the_first_language_restores_the_first_names(client, db_session, engine):
    dealership = _with_sets(client, db_session, engine)
    transport = _transport(engine)
    for language in ("en", "de"):
        assert _set_language(client, db_session, dealership.id, language).status_code == 200
        transport.deliver(_updated_facts(db_session, dealership.id)[-1])

    for row, entry in zip(_entries(db_session, TechnicianType, dealership.id), sets.TECHNICIAN_TYPES, strict=True):
        assert row.name == entry.names[SwissLanguage.DE]
        assert row.name_translations == {
            lang.value: name for lang, name in entry.names.items() if lang != SwissLanguage.DE
        }


# --- the restatement (criteria 2 and 4) --------------------------------------------


def test_the_dry_run_refuses_a_commit(client, db_session, monkeypatch):
    def committing(db, *, module):
        db.commit()
        return []

    monkeypatch.setattr(restate, "restate_module_granted", committing)

    with pytest.raises(RuntimeError, match="dry run"):
        restate.run(db_session, module=ModuleCode.AFTERSALES, commit=False)
    db_session.rollback()
    # The listener is gone afterwards: the session commits again.
    db_session.commit()


def test_a_betrieb_holding_aftersales_without_a_marker_gets_its_sets_from_a_restated_fact(
    client, db_session, engine
):
    dealership = _betrieb(client, db_session, language=SwissLanguage.IT)
    original = _aftersales(_grant(db_session, dealership, {ModuleCode.AFTERSALES}))
    db_session.commit()
    # The original fact never reached planning (the Betrieb held the module before it existed).
    assert db_session.scalar(select(StartingSet.id).where(StartingSet.tenant_id == dealership.id)) is None

    _correlation, restated = restate.run(db_session, module=ModuleCode.AFTERSALES, commit=True)
    assert [grant.dealership_id for grant in restated] == [dealership.id]
    [fact] = [
        message
        for message in db_session.scalars(
            select(OutboxMessage).where(
                OutboxMessage.event_type == original.event_type, OutboxMessage.tenant_id == dealership.id
            )
        )
        if message.id != original.id
    ]

    _transport(engine).deliver(fact)

    rows = _entries(db_session, TechnicianType, dealership.id)
    assert [row.name for row in rows] == [entry.names[SwissLanguage.IT] for entry in sets.TECHNICIAN_TYPES]
    marker = db_session.scalars(select(StartingSet).where(StartingSet.tenant_id == dealership.id)).one()
    assert marker.source_event_id == fact.id
