"""KAN-1639: «Alle bestätigen» — a manager confirms every open sample of a planner list in one change,
one audit row per entry; a row gone or changed meanwhile is refused alone and the others are kept."""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.planning.models.lists import TechnicianType, WorkplaceType
from tests.planning.test_kan808_resources_api import _base, _betrieb, _headers, _sample


@pytest.fixture()
def betrieb(client, db_session):
    dealership_id = _betrieb(client, db_session)
    return dealership_id, _headers(client, db_session, dealership_id, manager=True)


def _confirm_all(client, path: str, entries, headers, status: int = 200):
    response = client.post(path, json={"entries": entries}, headers=headers)
    assert response.status_code == status, response.text
    return response.json()


def _audits(db, entry_id) -> list[str]:
    return list(db.scalars(select(AuditEvent.action).where(AuditEvent.entity_id == entry_id)))


def test_every_open_sample_is_confirmed_in_one_change_with_one_audit_row_each(client, db_session, betrieb):
    dealership_id, boss = betrieb
    ids = [
        _sample(db_session, WorkplaceType, dealership_id, name=name, seed_code=code)
        for name, code in (("Hebebühne", "lift"), ("Waschplatz", "wash"), ("Prüfstand", "test_bench"))
    ]

    answer = _confirm_all(
        client, f"{_base(dealership_id)}/workplace-types/confirmations",
        [{"id": str(entry_id), "version": 1} for entry_id in ids], boss,
    )

    assert {(row["id"], row["isSample"], row["version"]) for row in answer["confirmed"]} == {
        (str(entry_id), False, 2) for entry_id in ids
    }
    assert answer["refused"] == []
    db_session.expire_all()
    assert not any(db_session.get(WorkplaceType, entry_id).is_sample for entry_id in ids)
    assert [_audits(db_session, entry_id) for entry_id in ids] == [["confirm"], ["confirm"], ["confirm"]]


def test_a_row_changed_or_gone_meanwhile_is_refused_alone_and_the_others_are_kept(client, db_session, betrieb):
    dealership_id, boss = betrieb
    base = _base(dealership_id)
    kept = _sample(db_session, TechnicianType, dealership_id, name="Werkstattchef", seed_code="foreman")
    changed = _sample(db_session, TechnicianType, dealership_id, name="Mechatroniker", seed_code="mechatronic")
    renamed = client.patch(
        f"{base}/technician-types/{changed}", json={"name": "Mechatroniker EFZ"}, headers={**boss, "If-Match": "1"}
    )
    assert renamed.status_code == 200, renamed.text
    gone = uuid.uuid4()

    answer = _confirm_all(
        client, f"{base}/technician-types/confirmations",
        [{"id": str(kept), "version": 1}, {"id": str(changed), "version": 1}, {"id": str(gone), "version": 1}],
        boss,
    )

    assert [row["id"] for row in answer["confirmed"]] == [str(kept)]
    assert answer["refused"] == [
        {"id": str(changed), "reason": "stale_version", "currentVersion": 2},
        {"id": str(gone), "reason": "not_found", "currentVersion": None},
    ]
    db_session.expire_all()
    assert db_session.get(TechnicianType, kept).is_sample is False
    assert _audits(db_session, kept) == ["confirm"]
    assert _audits(db_session, changed) == ["update"], "the refused row keeps its own history only"


def test_an_entry_already_confirmed_or_named_twice_changes_nothing_twice(client, db_session, betrieb):
    dealership_id, boss = betrieb
    entry_id = _sample(db_session, WorkplaceType, dealership_id, name="Hebebühne", seed_code="lift")
    path = f"{_base(dealership_id)}/workplace-types/confirmations"

    first = _confirm_all(client, path, [{"id": str(entry_id), "version": 1}, {"id": str(entry_id), "version": 1}], boss)
    again = _confirm_all(client, path, [{"id": str(entry_id), "version": 2}], boss)

    assert [row["version"] for row in first["confirmed"]] == [2]
    assert [row["version"] for row in again["confirmed"]] == [2], "no sample any more: nothing to confirm"
    assert _audits(db_session, entry_id) == ["confirm"]


def test_another_betriebs_entry_is_not_found_and_a_reader_may_not_confirm(client, db_session, betrieb):
    dealership_id, boss = betrieb
    other_id = _betrieb(client, db_session)
    theirs = _sample(db_session, WorkplaceType, other_id, name="Hebebühne", seed_code="lift")
    path = f"{_base(dealership_id)}/workplace-types/confirmations"

    answer = _confirm_all(client, path, [{"id": str(theirs), "version": 1}], boss)
    assert answer["refused"] == [{"id": str(theirs), "reason": "not_found", "currentVersion": None}]
    db_session.expire_all()
    assert db_session.get(WorkplaceType, theirs).is_sample is True

    ours = _sample(db_session, WorkplaceType, dealership_id, name="Waschplatz", seed_code="wash")
    reader = _headers(client, db_session, dealership_id, roles=frozenset({AccessRole.AFTERSALES}))
    _confirm_all(client, path, [{"id": str(ours), "version": 1}], reader, status=403)
    assert db_session.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.entity_id == ours)) == 0


def test_an_empty_or_too_long_list_or_an_unknown_field_is_refused(client, db_session, betrieb):
    dealership_id, boss = betrieb
    path = f"{_base(dealership_id)}/workplace-types/confirmations"
    entry_id = _sample(db_session, WorkplaceType, dealership_id, name="Hebebühne", seed_code="lift")
    one = {"id": str(entry_id), "version": 1}
    assert client.post(path, json={"entries": []}, headers=boss).status_code == 422
    assert client.post(path, json={"entries": [one] * 201}, headers=boss).status_code == 422
    # An unknown field is a schema 422, never silently dropped (KAN-808 review): beside the list and in an entry.
    assert client.post(path, json={"entries": [one], "all": True}, headers=boss).status_code == 422
    assert client.post(path, json={"entries": [{**one, "isSample": False}]}, headers=boss).status_code == 422
    db_session.expire_all()
    assert db_session.get(WorkplaceType, entry_id).is_sample is True
    assert client.post(path, json={"entries": [one] * 200}, headers=boss).status_code == 200
