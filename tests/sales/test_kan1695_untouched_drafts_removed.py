"""KAN-1695 (Anto, 27.12.2026; ADR-NEW-1695-b): an untouched draft is deleted for good after 30 days.

`sales.drafts.purge_untouched` takes the offer, its lines, its previews with their versions and its deal
row. «Untouched» is the last change somebody made to the offer, its lines or its trade-in. Never an offer
that was generated, cancelled or deleted, nor a draft a contract was ever made from; the database refuses
that too."""

import datetime as dt
import logging
import uuid

import pytest
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.orm import sessionmaker

from app.core.audit import record_audit_event
from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.core.daily_scheduler import _REGISTRY, run_due_daily_jobs
from app.core.errors import NotFoundError
from app.core.outbox_model import OutboxMessage
from app.daily_job_registry import register_daily_jobs
from app.sales.daily_jobs import run_daily_untouched_draft_purge
from app.sales.models.contract import SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.document import SalesDocument
from app.sales.models.line_item import SalesLineItem
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.models.version import SalesOfferVersion
from app.sales.schemas.line_item import LineItemAccessoryInput, LineItemsReplaceRequest
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import cancel_contract, create_contract
from app.sales.services.document import generate_offer_document
from app.sales.services.draft_retention import count_untouched_drafts, purge_untouched_drafts
from app.sales.services.line_items import replace_line_items
from app.sales.services.offer import (
    cancel_offer,
    copy_offer,
    create_offer,
    delete_offer,
    finalize_offer,
    reopen_offer,
    update_offer,
)
from app.sales.services.recent_drafts import UNTOUCHED_FOR
from app.sales.services.trade_in import remove_trade_in, set_trade_in
from tests.append_only_support import assert_delete_refused
from tests.migration_support import migrated_copy
from tests.postgres_only import POSTGRES_SQL
from tests.sales.offer_support import as_sent
from tests.sales.test_sales_offer_refinements import _make_dealership, _offer_with_vehicle, _stock_item

NOW = dt.datetime(2027, 3, 1, 2, 0, tzinfo=dt.UTC)
OLD = NOW - UNTOUCHED_FOR
ME = uuid.uuid4()
OWNED = (SalesOffer, SalesDeal, SalesLineItem, SalesDocument, SalesOfferVersion)


def _last_changed(db, offer: SalesOffer, at: dt.datetime) -> uuid.UUID:
    db.execute(update(SalesOffer).where(SalesOffer.id == offer.id).values(edited_at=at))
    db.commit()
    db.expire_all()
    return offer.id


def _draft(db, *, tenant_id: uuid.UUID | None = None, at: dt.datetime = OLD) -> uuid.UUID:
    return _last_changed(db, create_offer(db, tenant_id=tenant_id or uuid.uuid4(), actor_id=ME), at)


def _full_draft(db) -> SalesOffer:
    """A draft with a stock car, its option and an accessory, a trade-in, and two previews."""

    dealership = _make_dealership(db)
    offer = _offer_with_vehicle(db, dealership.id, _stock_item(db, dealership.id))
    lines = LineItemsReplaceRequest(accessories=[LineItemAccessoryInput(code="MATS", label="Fussmatten", unit_price="150.00")])
    replace_line_items(db, deal=offer, data=lines, actor_id=ME)
    for _ in range(2):
        generate_offer_document(db, offer=offer, actor_id=ME)
    db.commit()
    return offer


def _kept(db) -> set[uuid.UUID]:
    db.expire_all()
    return set(db.scalars(select(SalesOffer.id)))


def _rows(db) -> dict[str, int]:
    return {model.__tablename__: db.scalar(select(func.count()).select_from(model)) for model in OWNED}


# --- what goes ------------------------------------------------------------------


def test_the_draft_goes_with_everything_it_owns(db_session):
    offer = _full_draft(db_session)
    _last_changed(db_session, offer, OLD)
    assert all(count > 0 for count in _rows(db_session).values()), _rows(db_session)
    events = db_session.scalar(select(func.count()).select_from(OutboxMessage))

    assert count_untouched_drafts(db_session, now=NOW) == 1
    assert purge_untouched_drafts(db_session, now=NOW) == 1

    assert set(_rows(db_session).values()) == {0}
    assert count_untouched_drafts(db_session, now=NOW) == 0
    assert purge_untouched_drafts(db_session, now=NOW) == 0  # a repeat run finds nothing
    # No other context knows of a draft: no event, and no audit row about it.
    assert db_session.scalar(select(func.count()).select_from(OutboxMessage)) == events


def test_another_offers_rows_stay(db_session):
    going, staying = _full_draft(db_session), _full_draft(db_session)
    kept = finalize_offer(db_session, offer=staying, actor_id=ME)
    lines = {
        model.__tablename__: db_session.scalar(select(func.count()).select_from(model).where(column == kept.id))
        for model, column in (
            (SalesOffer, SalesOffer.id), (SalesDeal, SalesDeal.offer_id), (SalesLineItem, SalesLineItem.offer_id),
            (SalesDocument, SalesDocument.owner_id), (SalesOfferVersion, SalesOfferVersion.offer_id),
        )
    }
    _last_changed(db_session, going, OLD)

    assert purge_untouched_drafts(db_session, now=NOW) == 1

    assert _rows(db_session) == lines


@pytest.mark.parametrize(("after", "goes"), [(dt.timedelta(0), True), (dt.timedelta(seconds=1), False)])
def test_thirty_days_from_the_last_change(db_session, after, goes):
    draft = _draft(db_session, at=OLD + after)

    assert count_untouched_drafts(db_session, now=NOW) == int(goes)
    purge_untouched_drafts(db_session, now=NOW)

    assert (draft not in _kept(db_session)) is goes


def test_a_draft_with_a_number_from_before_goes_too(db_session):
    draft = _draft(db_session)
    db_session.execute(update(SalesOffer).values(offer_number="O-000001"))
    db_session.commit()

    assert purge_untouched_drafts(db_session, now=NOW) == 1
    assert draft not in _kept(db_session)


def test_a_copy_outlives_the_draft_it_was_made_from_and_is_not_changed(db_session):
    source = _full_draft(db_session)
    copy = copy_offer(db_session, source=source, actor_id=ME)
    _last_changed(db_session, source, OLD)
    _last_changed(db_session, copy, NOW)
    before = db_session.get(SalesOffer, copy.id)
    state = (before.version, before.updated_at, before.edited_at)
    assert before.copied_from_offer_id == source.id

    assert purge_untouched_drafts(db_session, now=NOW) == 1

    db_session.expire_all()
    after = db_session.get(SalesOffer, copy.id)
    assert after.copied_from_offer_id is None
    assert (after.version, after.updated_at, after.edited_at) == state


# --- what counts as a change -----------------------------------------------------


def _take_a_trade_in(db, offer: SalesOffer) -> None:
    set_trade_in(
        db, deal=offer, group_id=uuid.uuid4(), vin="WVWZZZ1KZAW133100", plate=None, canton=None, vehicle_label="Opel Corsa",
        contact_id=None, actor_id=ME,
    )


def _change_its_leasing(db, offer: SalesOffer) -> None:
    update_offer(db, offer=offer, group_id=uuid.uuid4(), data=OfferUpdate(leasing_term_months=48), actor_id=ME)


def _change_its_lines(db, offer: SalesOffer) -> None:
    replace_line_items(db, deal=offer, data=LineItemsReplaceRequest(accessories=[]), actor_id=ME)


def _remove_its_trade_in(db, offer: SalesOffer) -> None:
    remove_trade_in(db, deal=offer, actor_id=ME)


@pytest.mark.parametrize("change", [_change_its_leasing, _change_its_lines, _take_a_trade_in, _remove_its_trade_in])
def test_every_change_a_person_makes_starts_the_thirty_days_again(db_session, change):
    offer = _full_draft(db_session)
    _take_a_trade_in(db_session, offer)
    _last_changed(db_session, offer, OLD)
    offer = db_session.get(SalesOffer, offer.id)
    begun = utcnow()

    change(db_session, offer)
    db_session.commit()

    db_session.refresh(offer)
    assert offer.status == OfferStatus.DRAFT
    assert offer.edited_at >= begun


def test_a_refreshed_label_is_no_change(db_session):
    offer = _full_draft(db_session)
    _last_changed(db_session, offer, OLD)
    offer = db_session.get(SalesOffer, offer.id)
    offer.contact_label = "Neuer Name"
    db_session.commit()
    db_session.refresh(offer)

    assert offer.edited_at == OLD
    assert purge_untouched_drafts(db_session, now=NOW) == 1


# --- what never goes --------------------------------------------------------------


def test_a_draft_a_contract_was_made_from_stays_also_once_it_is_cancelled(db_session):
    live = db_session.get(SalesOffer, _draft(db_session))
    create_contract(db_session, tenant_id=live.tenant_id, offer=live, actor_id=ME)
    freed = db_session.get(SalesOffer, _draft(db_session))
    contract = create_contract(db_session, tenant_id=freed.tenant_id, offer=freed, actor_id=ME)
    cancel_contract(db_session, contract=contract, reason="doch nicht", actor_id=ME)
    db_session.execute(update(SalesOffer).values(edited_at=OLD))
    db_session.commit()

    assert count_untouched_drafts(db_session, now=NOW) == 0
    assert purge_untouched_drafts(db_session, now=NOW) == 0
    assert _kept(db_session) == {live.id, freed.id}


def test_a_sent_a_cancelled_and_a_deleted_offer_stay(db_session):
    sent = as_sent(db_session, _draft(db_session))
    cancelled, deleted = (db_session.get(SalesOffer, _draft(db_session)) for _ in range(2))
    for offer in (cancelled, deleted):
        cancel_offer(db_session, offer=offer, reason="Doppelt", actor_id=ME)
    delete_offer(db_session, offer=deleted, actor_id=ME)
    ids = {sent.id, cancelled.id, deleted.id}
    db_session.execute(update(SalesOffer).values(edited_at=OLD))
    db_session.commit()

    assert purge_untouched_drafts(db_session, now=NOW) == 0
    assert _kept(db_session) == ids


def test_an_offer_sent_and_reopened_as_a_draft_stays_a_reopened_draft_goes(db_session):
    """An offer cancelled before `status_before_cancel` was recorded opens again as a draft, sent or not."""

    was_sent = as_sent(db_session, _draft(db_session))
    was_draft = db_session.get(SalesOffer, _draft(db_session))
    for offer in (was_sent, was_draft):
        cancel_offer(db_session, offer=offer, reason="Doppelt", actor_id=ME)
    was_sent.status_before_cancel = None  # as such an old row stands
    for offer in (was_sent, was_draft):
        reopen_offer(db_session, offer=offer, group_id=uuid.uuid4(), actor_id=ME)
    assert (was_sent.status, was_draft.status) == (OfferStatus.DRAFT, OfferStatus.DRAFT)
    db_session.execute(update(SalesOffer).values(edited_at=OLD))
    db_session.commit()

    assert purge_untouched_drafts(db_session, now=NOW) == 1
    assert _kept(db_session) == {was_sent.id}


def test_the_audit_log_keeps_what_it_holds_of_a_draft(db_session):
    draft = _draft(db_session)
    record_audit_event(
        db_session, entity_type="sales_offer", entity_id=draft, tenant_id=uuid.uuid4(), action="trade_in_removed",
        actor_id=ME, before={"tradeInLabel": "Opel Corsa"}, after=None,
    )
    db_session.commit()

    assert purge_untouched_drafts(db_session, now=NOW) == 1
    assert db_session.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.entity_id == draft)) == 1


# --- how it runs -------------------------------------------------------------------


def test_every_betrieb_in_batches_and_never_more_than_the_limit_a_night(db_session):
    one, other = uuid.uuid4(), uuid.uuid4()
    oldest = _draft(db_session, tenant_id=one, at=OLD - dt.timedelta(days=9))
    rest = [_draft(db_session, tenant_id=one) for _ in range(4)]
    _draft(db_session, tenant_id=other)

    assert purge_untouched_drafts(db_session, now=NOW, batch_size=2, limit_per_betrieb=3) == 4  # three, and the other's one
    left = _kept(db_session)
    assert oldest not in left and len(left & set(rest)) == 2 and len(left) == 2
    assert purge_untouched_drafts(db_session, now=NOW, batch_size=2, limit_per_betrieb=3) == 2


@POSTGRES_SQL
def test_a_draft_somebody_holds_is_left_for_the_next_night(db_session, engine):
    held, free = _draft(db_session), _draft(db_session)
    with sessionmaker(engine)() as seller:
        seller.execute(select(SalesOffer.id).where(SalesOffer.id == held).with_for_update())
        assert purge_untouched_drafts(db_session, now=NOW) == 1
        seller.rollback()
    assert _kept(db_session) == {held} and free != held

    assert purge_untouched_drafts(db_session, now=NOW) == 1


@POSTGRES_SQL
def test_a_contract_made_between_the_read_and_the_lock_keeps_its_draft(db_session, engine, monkeypatch):
    """The contract commits after the job's read took its snapshot: only the fresh read after the lock sees it."""

    import app.sales.services.draft_retention as job

    draft = _draft(db_session)
    real = db_session.scalars
    seen = []

    def _scalars(statement, *args, **kwargs):
        rows = real(statement, *args, **kwargs)
        if "FOR UPDATE" in str(statement.compile(db_session.get_bind())) and not seen:
            seen.append(1)
            locked = rows.all()
            with sessionmaker(engine)() as other:  # what create_contract leaves, committed in between
                other.add(SalesContract(tenant_id=uuid.uuid4(), offer_id=draft, contract_number="C-000001"))
                other.commit()
            return type("Rows", (), {"all": lambda self: locked, "__iter__": lambda self: iter(locked)})()
        return rows

    monkeypatch.setattr(db_session, "scalars", _scalars)
    assert job.purge_untouched_drafts(db_session, now=NOW) == 0
    assert seen and _kept(db_session) == {draft}


@POSTGRES_SQL
@pytest.mark.parametrize("act", ["contract", "copy"])
def test_who_acts_on_a_draft_the_job_just_deleted_gets_a_404(db_session, engine, act):
    """Both read the draft first and lock or re-read it after; the job's commit falls in between."""

    draft = db_session.get(SalesOffer, _draft(db_session))
    assert draft.status == OfferStatus.DRAFT  # read, as the route does
    with sessionmaker(engine)() as job:
        assert purge_untouched_drafts(job, now=NOW) == 1

    with pytest.raises(NotFoundError):
        if act == "contract":
            create_contract(db_session, tenant_id=draft.tenant_id, offer=draft, actor_id=ME)
        else:
            copy_offer(db_session, source=draft, actor_id=ME)
    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(SalesContract)) == 0


def test_the_job_logs_the_count_and_nothing_else(db_session, caplog):
    _draft(db_session, at=utcnow() - UNTOUCHED_FOR - dt.timedelta(hours=1))
    with caplog.at_level(logging.INFO, logger="app.sales.daily_jobs"):
        run_daily_untouched_draft_purge(db_session)

    (record,) = [r for r in caplog.records if r.name == "app.sales.daily_jobs"]
    assert record.getMessage() == "sales.drafts.purge_untouched: purged=1"
    assert record.purged == 1


def test_the_worker_runs_it_daily_before_the_configuration_purge(db_session):
    saved = dict(_REGISTRY)
    _REGISTRY.clear()
    try:
        register_daily_jobs()
        names = list(_REGISTRY)
        assert _REGISTRY["sales.drafts.purge_untouched"] is run_daily_untouched_draft_purge
        assert names.index("sales.drafts.purge_untouched") < names.index("vehicle.configurations.purge_unattached")
        for name in names:
            if name != "sales.drafts.purge_untouched":
                del _REGISTRY[name]
        draft = _draft(db_session, at=utcnow() - UNTOUCHED_FOR - dt.timedelta(hours=1))
        assert run_due_daily_jobs(db_session) == ["sales.drafts.purge_untouched"]
        assert draft not in _kept(db_session)
        assert run_due_daily_jobs(db_session) == []
    finally:
        _REGISTRY.clear()
        _REGISTRY.update(saved)


# --- the database's own refusal -----------------------------------------------------


@POSTGRES_SQL
def test_the_database_deletes_no_offer_but_a_draft_without_a_contract(db_session, engine):
    sent = as_sent(db_session, _draft(db_session))
    contracted = db_session.get(SalesOffer, _draft(db_session))
    contract = create_contract(db_session, tenant_id=contracted.tenant_id, offer=contracted, actor_id=ME)
    cancel_contract(db_session, contract=contract, reason="doch nicht", actor_id=ME)
    db_session.commit()

    assert_delete_refused(engine, "sales_offer", sent.id)
    assert_delete_refused(engine, "sales_offer", contracted.id)


@POSTGRES_SQL
def test_a_version_is_deleted_only_once_its_offer_is_gone(db_session, engine):
    offer = _full_draft(db_session)
    version = db_session.scalars(select(SalesOfferVersion.id)).first()
    assert_delete_refused(engine, "sales_offer_version", version)  # a draft's too, while the draft exists

    with engine.begin() as connection:
        connection.execute(text("DELETE FROM sales_offer WHERE id = :id"), {"id": offer.id})
        assert connection.execute(text("DELETE FROM sales_offer_version")).rowcount == 2


@POSTGRES_SQL
def test_the_migrated_database_refuses_in_the_same_words(engine):
    names = ("sales_offer_refuse_deletion", "sales_offer_version_refuse_change")
    query = text("SELECT proname, prosrc FROM pg_proc WHERE proname = ANY(:names) ORDER BY proname")
    trigger = text("SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgname = 'trg_sales_offer_refuse_deletion'")
    with engine.connect() as connection:
        declared = (connection.execute(query, {"names": list(names)}).all(), connection.scalar(trigger))
    assert len(declared[0]) == 2 and declared[1]
    with migrated_copy() as url:
        migrated = create_engine(url)
        try:
            with migrated.connect() as connection:
                assert (connection.execute(query, {"names": list(names)}).all(), connection.scalar(trigger)) == declared
        finally:
            migrated.dispose()
