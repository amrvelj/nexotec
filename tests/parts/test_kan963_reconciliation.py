"""KAN-963: Parts' nightly reconciliation (rule 10, ADR-107) — the platform ids its rows hold.
Clean data finds nothing; a row of a Betrieb that does not exist and an actor naming no user
are each reported, never repaired."""

import uuid

import pytest

from app.core.reconciliation import ReconciliationAlarm
from app.parts import reconciliation
from app.parts.models.master_data import PartsReasonKind
from app.parts.models.starting_set import StartingSet
from app.parts.services import master_data as lists
from tests import setup_checklist_support as s
from tests.identity_support import create_dealership


@pytest.fixture()
def stocked(client, db_session):
    """A Betrieb with a unit, an article group and a reason, written by a real user."""

    dealership_id = uuid.UUID(create_dealership(client))
    boss = uuid.UUID(s.manager(client, db_session, dealership_id)["id"])
    unit = lists.create_entry(db_session, lists.UNITS, dealership_id=dealership_id, actor_id=boss, name="Stück")
    group = lists.create_entry(
        db_session, lists.ARTICLE_GROUPS, dealership_id=dealership_id, actor_id=boss, name="Bremsen"
    )
    reason = lists.create_entry(
        db_session, lists.REASONS, dealership_id=dealership_id, actor_id=boss, name="Falsch geliefert",
        kind=PartsReasonKind.RETURN,
    )
    db_session.add(StartingSet(tenant_id=dealership_id, set_code="units", edition="test", source_event_id=None))
    db_session.commit()
    return dealership_id, unit.id, group.id, reason.id


def _findings(db_session) -> set[tuple[str, uuid.UUID]]:
    with pytest.raises(ReconciliationAlarm) as alarm:
        reconciliation.run(db_session)
    return {(orphan.check_label, orphan.source_row_id) for orphan in alarm.value.orphans}


def test_clean_data_finds_nothing(db_session, stocked):
    run = reconciliation.run(db_session)
    assert (run.context, run.orphans_found) == ("parts", 0)
    assert run.checks_run == len(reconciliation.CHECKS)


def test_a_row_of_a_betrieb_that_does_not_exist_is_reported(db_session, stocked):
    nowhere = uuid.uuid4()
    unit = lists.create_entry(db_session, lists.UNITS, dealership_id=nowhere, actor_id=None, name="X")
    group = lists.create_entry(db_session, lists.ARTICLE_GROUPS, dealership_id=nowhere, actor_id=None, name="X")
    reason = lists.create_entry(
        db_session, lists.REASONS, dealership_id=nowhere, actor_id=None, name="X", kind=PartsReasonKind.WRITE_OFF
    )
    marker = StartingSet(tenant_id=nowhere, set_code="units", edition="test", source_event_id=None)
    db_session.add(marker)
    db_session.commit()
    assert _findings(db_session) == {
        ("parts_unit.tenant_id -> dealership.id", unit.id),
        ("parts_article_group.tenant_id -> dealership.id", group.id),
        ("parts_reason.tenant_id -> dealership.id", reason.id),
        ("parts_starting_set.tenant_id -> dealership.id", marker.id),
    }


def test_an_actor_naming_no_user_is_reported(db_session, stocked):
    _, unit_id, group_id, reason_id = stocked
    db_session.get(lists.UNITS.model, unit_id).updated_by = uuid.uuid4()
    db_session.get(lists.ARTICLE_GROUPS.model, group_id).created_by = uuid.uuid4()
    db_session.get(lists.REASONS.model, reason_id).updated_by = uuid.uuid4()
    db_session.commit()
    assert _findings(db_session) == {
        ("parts_unit.updated_by -> user.id", unit_id),
        ("parts_article_group.created_by -> user.id", group_id),
        ("parts_reason.updated_by -> user.id", reason_id),
    }


def test_a_supplier_row_naming_no_contact_is_reported(db_session, stocked):
    """ADR-267: `parts_supplier` is the one place in Parts that holds a contact's id."""

    from app.core.base import utcnow
    from app.parts.models.supplier import Supplier
    from tests.stock_support import supplier_contact

    dealership_id = stocked[0]
    known = Supplier(
        tenant_id=dealership_id,
        contact_id=supplier_contact(db_session, tenant_id=dealership_id, name="Teile Muster AG", business=True),
        contact_label="Teile Muster AG",
        contact_label_refreshed_at=utcnow(),
    )
    lost = Supplier(
        tenant_id=dealership_id, contact_id=uuid.uuid4(), contact_label="Weg AG", contact_label_refreshed_at=utcnow()
    )
    db_session.add_all([known, lost])
    db_session.commit()

    assert _findings(db_session) == {("parts_supplier.contact_id -> contact.id", lost.id)}


def test_an_article_and_its_supplier_number_are_checked_like_every_parts_row(db_session, stocked):
    """Their Betrieb and their actors; a supplier number names Parts' own supplier row, which a
    foreign key holds — nothing of another context."""

    from app.core.base import utcnow
    from app.parts.models.article import Article, ArticleSupplierNumber
    from app.parts.models.supplier import Supplier
    from tests.stock_support import supplier_contact

    dealership_id, unit_id, group_id, _reason_id = stocked
    supplier = Supplier(
        tenant_id=dealership_id,
        contact_id=supplier_contact(db_session, tenant_id=dealership_id, name="Teile Muster AG", business=True),
        contact_label="Teile Muster AG",
        contact_label_refreshed_at=utcnow(),
    )
    article = Article(tenant_id=dealership_id, number="BB-V-1182", name="Bremsbeläge", article_group_id=group_id, unit_id=unit_id)
    db_session.add_all([supplier, article])
    db_session.flush()
    number = ArticleSupplierNumber(tenant_id=dealership_id, article_id=article.id, supplier_id=supplier.id, number="K-1")
    db_session.add(number)
    db_session.commit()
    assert reconciliation.run(db_session).orphans_found == 0

    article.updated_by = uuid.uuid4()
    number.created_by = uuid.uuid4()
    db_session.commit()

    assert _findings(db_session) == {
        ("parts_article.updated_by -> user.id", article.id),
        ("parts_article_supplier_number.created_by -> user.id", number.id),
    }

