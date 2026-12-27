"""KAN-1683 — the mark «Keine Werbung» on a contact.

The person objected to advertising. The mark belongs to the contact, so the
whole dealer group shares it, like «Nicht kontaktieren»; it is set and removed
by hand on the contact's page. The server keeps the day it was set and who set
it (ADR-464) — neither is accepted from the client — because a yes
older than the mark does not count (KAN-1546, check 1252). It refuses every
marketing send with a reason of its own and leaves a transactional send alone.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import create_engine, insert, inspect, select, update
from sqlalchemy.orm import sessionmaker

from app.contact import public
from app.contact.models.contact import (
    Contact,
    ContactEmail,
    ContactLifecycleStatus,
    ContactPhone,
    ContactType,
    Language,
)
from app.contact.reconciliation import CHECKS
from app.contact.schemas.contact import ContactUpdate
from app.contact.services import contact_common as contact_common_service
from app.contact.services.contact import update_contact
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReferenceCheck
from app.platform.public import MessageChannel, MessagePurpose
from tests.contact.test_contact_vehicle_party_close_rule import _postgres_only
from tests.contact.test_kan843_merge_carries_blocks import _audit, _customer, _gesperrt, _merge, _reloaded
from tests.membership_support import bearer, create_dealership, create_user, token
from tests.migration_support import migrated_copy, run_alembic

_MARK = ("noAdvertising", "noAdvertisingAt", "noAdvertisingById", "noAdvertisingByLabel")


def _as(dealership: str, role: AccessRole | None = None, *, user_id: str | None = None) -> dict[str, str]:
    return bearer(token(role, tenant_id=dealership, user_id=user_id, is_dealer_manager=role is None))


def _created(client, headers, **fields) -> dict:
    payload = {
        "firstName": "Anna",
        "lastName": "Muster",
        "language": "de",
        "emails": [{"emailType": "personal", "emailAddress": f"anna-{uuid.uuid4().hex[:8]}@example.ch"}],
        "phones": [{"phoneType": "mobile", "phoneE164": "+41791234567"}],
        **fields,
    }
    response = client.post("/v1/contacts", json=payload, headers={**headers, "Idempotency-Key": str(uuid.uuid4())})
    assert response.status_code == 201, response.text
    return response.json()


def _patch(client, headers, contact: dict, **body):
    return client.patch(
        f"/v1/contacts/{contact['id']}", json=body, headers={**headers, "If-Match": str(contact["version"])}
    )


def _set(client, headers, contact: dict, marked: bool) -> dict:
    response = _patch(client, headers, contact, noAdvertising=marked)
    assert response.status_code == 200, response.text
    return response.json()


def _mark(db, contact: Contact, at: dt.datetime, by: uuid.UUID | None = None) -> uuid.UUID:
    """The mark placed at a chosen time (the API only ever says «now»)."""

    by = by or uuid.uuid4()
    db.execute(
        update(Contact).where(Contact.id == contact.id).values(no_advertising_at=at, no_advertising_by_id=by)
    )
    db.commit()
    return by


# --- set, removed, set again ------------------------------------------------------------------


def test_a_new_contact_carries_no_mark(client):
    created = _created(client, _as(create_dealership(client)))
    assert {key: created[key] for key in _MARK} == {
        "noAdvertising": False, "noAdvertisingAt": None, "noAdvertisingById": None, "noAdvertisingByLabel": None,
    }


def test_set_removed_and_set_again_keeps_the_day_and_who(client, db_session):
    dealership = create_dealership(client)
    first = create_user(client, dealership, firstName="Rita", lastName="Berger")
    second = create_user(client, dealership, firstName="Luca", lastName="Rossi")
    contact = _created(client, _as(dealership))

    before = utcnow()
    marked = _set(client, _as(dealership, user_id=first["id"]), contact, True)
    assert marked["noAdvertising"] is True
    assert before <= dt.datetime.fromisoformat(marked["noAdvertisingAt"]) <= utcnow()
    assert (marked["noAdvertisingById"], marked["noAdvertisingByLabel"]) == (first["id"], "Rita Berger")
    read = client.get(f"/v1/contacts/{contact['id']}", headers=_as(dealership)).json()
    assert {key: read[key] for key in _MARK} == {key: marked[key] for key in _MARK}

    removed = _set(client, _as(dealership, user_id=second["id"]), marked, False)
    assert [removed[key] for key in _MARK] == [False, None, None, None]

    again = _set(client, _as(dealership, user_id=second["id"]), removed, True)
    assert again["noAdvertising"] is True
    assert again["noAdvertisingAt"] > marked["noAdvertisingAt"]
    assert (again["noAdvertisingById"], again["noAdvertisingByLabel"]) == (second["id"], "Luca Rossi")

    # The audit keeps every day and person, the removed mark's too.
    rows = _audit(db_session, uuid.UUID(contact["id"]), "update")
    assert [row.actor_id for row in rows] == [uuid.UUID(u["id"]) for u in (first, second, second)]
    placed, lifted, replaced = rows
    assert placed.before == {"no_advertising": False, "no_advertising_at": None, "no_advertising_by_id": None}
    assert placed.after["no_advertising"] is True and placed.after["no_advertising_by_id"] == first["id"]
    assert dt.datetime.fromisoformat(placed.after["no_advertising_at"]) == dt.datetime.fromisoformat(marked["noAdvertisingAt"])
    assert lifted.before == placed.after
    assert lifted.after == placed.before
    assert replaced.after["no_advertising_by_id"] == second["id"]


def test_a_contact_created_with_the_mark_carries_its_day_and_who(client, db_session):
    """The create form is the edit form (KAN-951): somebody who objects at the
    counter is marked in the same step."""

    dealership = create_dealership(client)
    who = create_user(client, dealership, firstName="Rita", lastName="Berger")
    created = _created(client, _as(dealership, user_id=who["id"]), noAdvertising=True)
    assert created["noAdvertising"] is True and created["noAdvertisingAt"] is not None
    assert (created["noAdvertisingById"], created["noAdvertisingByLabel"]) == (who["id"], "Rita Berger")
    [row] = _audit(db_session, uuid.UUID(created["id"]), "create")
    assert row.after["no_advertising"] is True and row.after["no_advertising_by_id"] == who["id"]
    [plain] = _audit(db_session, uuid.UUID(_created(client, _as(dealership))["id"]), "create")
    assert "no_advertising" not in plain.after


def test_the_history_names_who_set_a_mark_that_was_removed(client):
    dealership = create_dealership(client)
    who = create_user(client, dealership, firstName="Rita", lastName="Berger")
    contact = _created(client, _as(dealership))
    marked = _set(client, _as(dealership, user_id=who["id"]), contact, True)
    _set(client, _as(dealership), marked, False)
    page = client.get(f"/v1/contacts/{contact['id']}/audit-log", headers=_as(dealership)).json()
    assert page["labels"][who["id"]] == "Rita Berger"


def test_a_mark_already_set_keeps_its_day_and_its_person(client, db_session):
    dealership = create_dealership(client)
    headers = _as(dealership)
    marked = _set(client, headers, _created(client, headers), True)
    second = _set(client, _as(dealership), marked, True)
    assert {key: second[key] for key in _MARK} == {key: marked[key] for key in _MARK}
    assert len(_audit(db_session, uuid.UUID(marked["id"]), "update")) == 1


@pytest.mark.parametrize("smuggled", ["noAdvertisingAt", "noAdvertisingById", "noAdvertisingByLabel"])
def test_the_day_and_the_person_are_never_taken_from_the_client(client, smuggled):
    headers = _as(create_dealership(client))
    contact = _created(client, headers)
    foreign = {"noAdvertisingAt": "2020-01-01T00:00:00Z", "noAdvertisingById": str(uuid.uuid4()),
               "noAdvertisingByLabel": "Jemand"}[smuggled]
    response = _patch(client, headers, contact, noAdvertising=True, **{smuggled: foreign})
    assert response.status_code == 200, response.text
    assert response.json()["noAdvertising"] is True
    assert response.json()[smuggled] != foreign
    alone = _patch(client, headers, response.json(), **{smuggled: foreign})
    assert alone.json()[smuggled] == response.json()[smuggled]
    created = _created(client, headers, noAdvertising=True, **{smuggled: foreign})
    assert created["noAdvertising"] is True and created[smuggled] != foreign


def test_a_null_mark_is_422_naming_the_field_and_writes_nothing(client):
    headers = _as(create_dealership(client))
    marked = _set(client, headers, _created(client, headers), True)
    response = _patch(client, headers, marked, noAdvertising=None, notes="x")
    assert response.status_code == 422, response.text
    assert [error["loc"] for error in response.json()["error"]["details"]["errors"]] == [["body", "noAdvertising"]]
    unchanged = client.get(f"/v1/contacts/{marked['id']}", headers=headers).json()
    assert (unchanged["noAdvertising"], unchanged["version"], unchanged["notes"]) == (True, marked["version"], None)


def test_the_change_is_published(client, db_session):
    headers = _as(create_dealership(client))
    contact = _created(client, headers)
    _set(client, headers, contact, True)
    events = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "contact.updated", OutboxMessage.aggregate_id == uuid.UUID(contact["id"])
        )
    ).all()
    assert len(events) == 1


# --- who, and the group's border --------------------------------------------------------------


def test_every_role_that_writes_contacts_sets_it_on_every_contact(client):
    """Consent is no customer-role data (KAN-464 Q1): purchasing, which may not
    write that role, sets the mark on a customer and on a supplier."""

    dealership = create_dealership(client)
    for roles in (["customer"], ["supplier"], []):
        contact = _created(client, _as(dealership), roles=roles)
        for role in (AccessRole.SALES, AccessRole.INVENTORY):
            contact = _set(client, _as(dealership, role), contact, not contact["noAdvertising"])
        assert contact["noAdvertising"] is False


def test_a_role_that_may_not_write_contacts_is_refused(client):
    dealership = create_dealership(client)
    contact = _created(client, _as(dealership))
    assert _patch(client, _as(dealership, AccessRole.TECHNICIAN), contact, noAdvertising=True).status_code == 403


def test_another_group_gets_404_and_a_sister_shares_the_mark(client, db_session):
    home = create_dealership(client)
    sister = create_dealership(client, "Garage Schwester AG", group_of=home)
    stranger = create_dealership(client, "Garage Fremd AG")
    who = create_user(client, home, firstName="Rita", lastName="Berger")
    contact = _set(client, _as(home, user_id=who["id"]), _created(client, _as(home)), True)

    assert _patch(client, _as(stranger), contact, noAdvertising=False).status_code == 404
    assert client.get(f"/v1/contacts/{contact['id']}", headers=_as(stranger)).status_code == 404

    shared = client.get(f"/v1/contacts/{contact['id']}", headers=_as(sister)).json()
    assert (shared["noAdvertising"], shared["noAdvertisingAt"]) == (True, contact["noAdvertisingAt"])
    # ADR-093: a sister's user is named only while the group's read is enabled (ADR-030).
    assert shared["noAdvertisingByLabel"] is None


def test_the_list_carries_the_mark_and_filters_by_it(client):
    dealership = create_dealership(client)
    who = create_user(client, dealership, firstName="Rita", lastName="Berger")
    headers = _as(dealership)
    marked = _set(client, _as(dealership, user_id=who["id"]), _created(client, headers), True)
    plain = _created(client, headers, firstName="Beat")
    items = client.get("/v1/contacts", params={"filter": "noAdvertising:is:true"}, headers=headers).json()["items"]
    assert [item["id"] for item in items] == [marked["id"]]
    assert {key: items[0][key] for key in _MARK} == {key: marked[key] for key in _MARK}
    without = client.get("/v1/contacts", params={"filter": "noAdvertising:is:false"}, headers=headers).json()["items"]
    assert [item["id"] for item in without] == [plain["id"]]


# --- what it refuses --------------------------------------------------------------------------


def _open_every_gate(db, contact_id: uuid.UUID) -> None:
    db.execute(update(Contact).where(Contact.id == contact_id).values(marketing_consent=True, newsletter=True))
    for channel in (ContactEmail, ContactPhone):
        db.execute(
            update(channel).where(channel.contact_id == contact_id).values(consent_granted=True, consent_scope="marketing")
        )
    db.commit()


@pytest.mark.parametrize("channel", list(MessageChannel))
def test_a_marketing_send_is_refused_and_a_transactional_one_unchanged(client, db_session, channel):
    headers = _as(create_dealership(client))
    contact = _created(client, headers)
    contact_id = uuid.UUID(contact["id"])
    _open_every_gate(db_session, contact_id)
    group_id = uuid.UUID(contact["groupId"])

    def verdict(purpose):
        db_session.expire_all()
        return public.message_recipient(
            db_session, group_id=group_id, contact_id=contact_id, channel=channel, purpose=purpose
        )

    transactional = verdict(MessagePurpose.TRANSACTIONAL)
    assert transactional.allowed and verdict(MessagePurpose.MARKETING).allowed
    marked = _set(client, headers, client.get(f"/v1/contacts/{contact_id}", headers=headers).json(), True)

    refused = verdict(MessagePurpose.MARKETING)
    assert (refused.allowed, refused.refusal) == (False, "contact_no_advertising")
    after = verdict(MessagePurpose.TRANSACTIONAL)
    assert (after.allowed, after.refusal, after.address) == (True, None, transactional.address)

    _set(client, headers, marked, False)
    assert verdict(MessagePurpose.MARKETING).allowed


def test_nicht_kontaktieren_keeps_its_own_reason(client, db_session):
    headers = _as(create_dealership(client))
    contact = _set(client, headers, _created(client, headers), True)
    db_session.execute(
        update(Contact)
        .where(Contact.id == uuid.UUID(contact["id"]))
        .values(lifecycle_status=ContactLifecycleStatus.DO_NOT_CONTACT)
    )
    db_session.commit()
    verdict = public.message_recipient(
        db_session, group_id=uuid.UUID(contact["groupId"]), contact_id=uuid.UUID(contact["id"]),
        channel=MessageChannel.EMAIL, purpose=MessagePurpose.MARKETING,
    )
    assert verdict.refusal == "contact_do_not_contact"


def test_contact_public_gives_the_mark_and_its_day(client, db_session):
    headers = _as(create_dealership(client))
    contact = _created(client, headers)
    group_id, contact_id = uuid.UUID(contact["groupId"]), uuid.UUID(contact["id"])
    plain = public.get_contact_or_404(db_session, group_id, contact_id)
    assert (plain.no_advertising, plain.no_advertising_at) == (False, None)
    marked = _set(client, headers, contact, True)
    db_session.expire_all()
    ref = public.get_contact_or_404(db_session, group_id, contact_id)
    assert ref.no_advertising is True
    assert ref.no_advertising_at == dt.datetime.fromisoformat(marked["noAdvertisingAt"])


# --- the merge --------------------------------------------------------------------------------


_MARCH = dt.datetime(2026, 3, 4, 9, 30, tzinfo=dt.UTC)
_JUNE = dt.datetime(2026, 6, 1, 14, 0, tzinfo=dt.UTC)


def test_a_merge_carries_the_duplicates_mark_onto_the_survivor(db_session):
    group_id = uuid.uuid4()
    duplicate, survivor = _customer(db_session, group_id, "Dora"), _customer(db_session, group_id, "Sven")
    who = _mark(db_session, duplicate, _MARCH)
    version = _reloaded(db_session, survivor.id).version

    _merge(db_session, duplicate.id, survivor.id, group_id)

    kept = _reloaded(db_session, survivor.id)
    assert (kept.no_advertising, kept.no_advertising_at, kept.no_advertising_by_id) == (True, _MARCH, who)
    assert kept.version == version + 1
    [row] = _audit(db_session, survivor.id, "update")
    assert row.reason == "contact_merged"
    assert row.before == {"no_advertising": False, "no_advertising_at": None, "no_advertising_by_id": None}
    assert row.after == {
        "no_advertising": True, "no_advertising_at": _MARCH.isoformat(), "no_advertising_by_id": str(who),
    }
    assert _audit(db_session, duplicate.id, "merge")[-1].after["noAdvertisingCarried"] is True
    # The tombstone keeps its own mark (history).
    assert _reloaded(db_session, duplicate.id).no_advertising_at == _MARCH


@pytest.mark.parametrize("later_side", ["duplicate", "survivor"])
def test_when_both_carry_it_the_later_day_and_its_person_stay(db_session, later_side):
    """A yes older than the mark does not count (check 1252), so the later day
    protects more: keeping March would let a yes of April pass an objection of June."""

    group_id = uuid.uuid4()
    duplicate, survivor = _customer(db_session, group_id, "Dora"), _customer(db_session, group_id, "Sven")
    later, earlier = (duplicate, survivor) if later_side == "duplicate" else (survivor, duplicate)
    who = _mark(db_session, later, _JUNE)
    _mark(db_session, earlier, _MARCH)
    version = _reloaded(db_session, survivor.id).version

    _merge(db_session, duplicate.id, survivor.id, group_id)

    kept = _reloaded(db_session, survivor.id)
    assert (kept.no_advertising_at, kept.no_advertising_by_id) == (_JUNE, who)
    moved = later_side == "duplicate"
    assert kept.version == version + (1 if moved else 0)
    assert len(_audit(db_session, survivor.id, "update")) == (1 if moved else 0)
    assert _audit(db_session, duplicate.id, "merge")[-1].after["noAdvertisingCarried"] is True


def test_a_merge_leaves_the_survivors_own_mark_and_names_nothing_carried(db_session):
    group_id = uuid.uuid4()
    duplicate, survivor = _customer(db_session, group_id, "Dora"), _customer(db_session, group_id, "Sven")
    who = _mark(db_session, survivor, _MARCH)

    _merge(db_session, duplicate.id, survivor.id, group_id)

    kept = _reloaded(db_session, survivor.id)
    assert (kept.no_advertising_at, kept.no_advertising_by_id) == (_MARCH, who)
    assert "noAdvertisingCarried" not in _audit(db_session, duplicate.id, "merge")[-1].after


def test_a_merge_that_carries_a_block_and_the_mark_audits_each(db_session):
    group_id = uuid.uuid4()
    duplicate, survivor = _customer(db_session, group_id, "Dora"), _customer(db_session, group_id, "Sven")
    _gesperrt(db_session, duplicate, "Hausverbot")
    _mark(db_session, duplicate, _MARCH)

    _merge(db_session, duplicate.id, survivor.id, group_id)

    kept = _reloaded(db_session, survivor.id)
    assert (kept.blocked, kept.no_advertising) == (True, True)
    assert len(_audit(db_session, survivor.id, "block_changed")) == len(_audit(db_session, survivor.id, "update")) == 1


def test_a_removal_read_before_the_merge_is_refused_not_an_overwrite(engine, db_session):
    """The survivor's own mark was read, then a merge carried a later one onto
    it: removing what was read must not silently drop the objection of the merge."""

    group_id = uuid.uuid4()
    duplicate, survivor = _customer(db_session, group_id, "Dora"), _customer(db_session, group_id, "Sven")
    _mark(db_session, survivor, _MARCH)
    _mark(db_session, duplicate, _JUNE)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as reader:
        stale = contact_common_service.get_contact_or_404(reader, group_id, survivor.id)
        with factory() as merger:
            _merge(merger, duplicate.id, survivor.id, group_id)
        with pytest.raises(ConflictError):
            update_contact(
                reader, contact=stale, data=ContactUpdate(no_advertising=False), actor_id=uuid.uuid4(),
                acting_dealership_id=None, dealership_id=uuid.uuid4(),
            )
        reader.rollback()
    assert _reloaded(db_session, survivor.id).no_advertising_at == _JUNE


# --- monitored (rule 10) ----------------------------------------------------------------------


def test_the_person_is_reconciled_against_platforms_users():
    [check] = [c for c in CHECKS if c.label == "contact.no_advertising_by_id -> user.id"]
    assert isinstance(check, ReferenceCheck) and check.nullable
    assert check.source_fk_column.key == "no_advertising_by_id"


def test_the_audit_row_carries_the_acting_betrieb(client, db_session):
    """KAN-722: an entry without it stays in a leaver's history."""

    dealership = create_dealership(client)
    contact = _set(client, _as(dealership), _created(client, _as(dealership)), True)
    row = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == uuid.UUID(contact["id"]), AuditEvent.action == "update")
    ).one()
    assert row.acting_dealership_id == uuid.UUID(dealership)


# --- the migration ----------------------------------------------------------------------------


def test_the_migration_goes_down_and_up_again_and_keeps_every_contact(engine):
    """The downgrade refuses while a contact carries the mark: without it advertising would reach a person who
    objected. Else it drops the two columns and no row, and the way up leaves every contact unmarked."""

    _postgres_only(engine)
    columns = {"no_advertising_at", "no_advertising_by_id"}

    def present(scratch) -> set[str]:
        return columns & {column["name"] for column in inspect(scratch).get_columns("contact")}

    with migrated_copy() as url:
        scratch = create_engine(url)
        try:
            assert present(scratch) == columns
            with scratch.begin() as connection:
                connection.execute(insert(Contact), [
                    {"id": uuid.uuid4(), "group_id": uuid.uuid4(), "contact_number": f"K-00000{n}",
                     "contact_type": ContactType.INDIVIDUAL, "language": Language.DE, "last_name": "Muster",
                     "no_advertising_at": at, "no_advertising_by_id": uuid.uuid4() if at else None}
                    for n, at in enumerate((None, _MARCH))
                ])
            refused = run_alembic(url, "downgrade", "c4e8a2f6d1b7")
            assert refused.returncode != 0 and "1 contact(s) objected to advertising" in refused.output
            assert present(scratch) == columns
            with scratch.begin() as connection:
                connection.execute(update(Contact).values(no_advertising_at=None, no_advertising_by_id=None))
            run_alembic(url, "downgrade", "c4e8a2f6d1b7").expect_ok()
            assert present(scratch) == set()
            run_alembic(url, "upgrade", "heads").expect_ok()
            assert present(scratch) == columns
            with scratch.connect() as connection:
                marks = connection.execute(select(Contact.no_advertising_at, Contact.no_advertising_by_id)).all()
        finally:
            scratch.dispose()
    assert [tuple(row) for row in marks] == [(None, None), (None, None)]
