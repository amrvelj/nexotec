"""KAN-963 (ADR-267 (6)): what the article's locks are for, in two sessions.

An article write takes the locks of the supplier contacts it names, then the Betrieb's
master-data lock, then the article's row, then its numbers (`services/articles.py`). Without
them:

- two creates of one number both read «free» — the unique index then refuses one with an
  error nobody wrote a sentence for;
- a unit is deleted between an article's check of it and its insert, and the foreign key
  answers instead of the sentence «in use»;
- an article naming a supplier anew while his contact is being merged keeps a number on the
  duplicate's row after the consumer has passed — or is told nothing and loses it;
- the consumer of a merge, folding two supplier rows, and a save of an article that has a
  number of each wait on each other (the consumer takes the article first, as the save does);
- a save naming two suppliers and the consumer of their merge take the two contacts' locks in
  opposite orders and wait on each other — Postgres ends one of them with a deadlock nobody
  wrote a sentence for (review finding F1: every writer takes contact locks sorted);
- the consumers of two unrelated merges, in a group whose Betriebe each have a row for all four
  suppliers, fold Betrieb by Betrieb and take the articles of one Betrieb while the other holds
  them — a deadlock the worker would have to retry (second review, finding 3: a consumer takes
  every article it will touch up front, in one order).

And one lock that is **not** taken: a merge that only re-points a supplier's row changes no
article and waits for none (third review, finding 2) — where two rows fold, it does.

In each of the first tests the second session is seen **waiting** (`pg_locks`) before the first
is let go, so the order is the locks', not luck's. Postgres only (`tests/postgres_only.py`).
"""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.permissions import ModuleCode
from app.parts import consumers as parts_consumers
from app.parts.models.article import Article, ArticleSupplierNumber
from app.parts.models.supplier import Supplier
from app.parts.services import articles as articles_service
from app.parts.services import locks
from app.parts.services import master_data as lists
from app.parts.services import suppliers as suppliers_service
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from tests.contact.test_contact_vehicle_party_close_rule import _merge, _run
from tests.membership_support import create_dealership
from tests.parts import article_support as a
from tests.parts.test_kan963_supplier_races import _consume, _pause
from tests.postgres_only import ROW_LOCKS
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock, wait_until_paused
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of

# Two sessions and the locks between them: the SQLite lane has one connection and no locks.
pytestmark = ROW_LOCKS


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    return a.make_shop(client, db_session)


@pytest.fixture()
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _create(factory, shop, number: str, *, supplier_numbers=None) -> None:
    """What the POST route does after its guards: the service, then the commit."""

    with factory() as session:
        articles_service.create_article(
            session,
            dealership_id=shop.dealership_id,
            group_id=dealer_group_of(shop.dealership_id),
            actor_id=uuid.uuid4(),
            values={
                "number": number,
                "name": "Bremsbeläge",
                "article_group_id": uuid.UUID(shop.group),
                "unit_id": uuid.UUID(shop.piece),
            },
            supplier_numbers=supplier_numbers,
        )
        session.commit()


def _two_suppliers(db_session, shop) -> tuple[uuid.UUID, uuid.UUID]:
    duplicate = supplier_contact(db_session, tenant_id=shop.dealership_id, name="Teile Keler AG", business=True)
    survivor = supplier_contact(db_session, tenant_id=shop.dealership_id, name="Teile Keller AG", business=True)
    db_session.commit()
    return duplicate, survivor


def _numbers(db_session) -> list[tuple[str, uuid.UUID, str]]:
    """(article number, the supplier's contact, his number) of every supplier number there is."""

    db_session.expire_all()
    rows = db_session.execute(
        select(Article.number, Supplier.contact_id, ArticleSupplierNumber.number)
        .join(ArticleSupplierNumber, ArticleSupplierNumber.article_id == Article.id)
        .join(Supplier, Supplier.id == ArticleSupplierNumber.supplier_id)
        .order_by(Article.number, ArticleSupplierNumber.number)
    )
    return [tuple(row) for row in rows]


def test_two_creates_of_one_number_keep_one_and_tell_the_second_it_is_taken(engine, db_session, shop, factory, monkeypatch):
    # The first holds the Betrieb's lock and has read the number as free.
    reached, release = _pause(monkeypatch, articles_service, "_check_number", "first")
    errors: list[Exception] = []

    one = _run("first", errors, lambda: _create(factory, shop, "BB-V-1182"))
    try:
        wait_until_paused(reached, one, errors, "the first create never checked its number")
        two = _run("second", errors, lambda: _create(factory, shop, "bbv 1182"))
        wait_until_a_backend_waits_on_a_lock(engine)  # the second waits on the Betrieb's lock
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        two.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not one.is_alive() and not two.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], ConflictError)
    assert errors[0].details["reason"] == "parts_article_number_taken"
    assert list(db_session.scalars(select(Article.number))) == ["BB-V-1182"]


def test_a_unit_deleted_while_an_article_names_it_waits_and_is_told_it_is_in_use(
    engine, db_session, shop, factory, monkeypatch
):
    # The create holds the Betrieb's lock and has read the unit as the Betrieb's.
    reached, release = _pause(monkeypatch, articles_service, "_check_master_data", "creating")
    errors: list[Exception] = []

    def deleting():
        with factory() as session:
            lists.delete_entry(
                session,
                lists.UNITS,
                dealership_id=shop.dealership_id,
                entry_id=uuid.UUID(shop.piece),
                expected_version=1,
                actor_id=uuid.uuid4(),
            )
            session.commit()

    creator = _run("creating", errors, lambda: _create(factory, shop, "BB-V-1182"))
    try:
        wait_until_paused(reached, creator, errors, "the create never read its unit")
        deleter = _run("deleting", errors, deleting)
        wait_until_a_backend_waits_on_a_lock(engine)  # the delete waits on the Betrieb's lock
        release.set()
        creator.join(timeout=LOCK_WAIT_SECONDS)
        deleter.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not creator.is_alive() and not deleter.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], ConflictError)
    assert errors[0].details == {"reason": "parts_list_entry_in_use"}
    assert list(db_session.scalars(select(Article.number))) == ["BB-V-1182"]


def test_an_article_naming_a_supplier_during_his_merge_is_moved_to_the_survivor(
    engine, db_session, shop, factory, monkeypatch
):
    duplicate, survivor = _two_suppliers(db_session, shop)
    # The create holds the duplicate's lock and has read the contact as a live supplier.
    reached, release = _pause(monkeypatch, articles_service, "ensure_supplier_row", "creating")
    errors: list[Exception] = []

    def creating():
        _create(factory, shop, "BB-V-1182", supplier_numbers=[articles_service.SupplierNumber(duplicate, "K-1")])

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    creator = _run("creating", errors, creating)
    try:
        wait_until_paused(reached, creator, errors, "the create never asked for its supplier")
        with factory() as merging:
            _merge(merging, duplicate, survivor, dealer_group_of(shop.dealership_id))  # commits; no Parts lock
        consumer = _run("consumer", errors, consuming)
        wait_until_a_backend_waits_on_a_lock(engine)  # the consumer waits on the create's lock
        release.set()
        creator.join(timeout=LOCK_WAIT_SECONDS)
        consumer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not creator.is_alive() and not consumer.is_alive()
    assert errors == []
    assert _numbers(db_session) == [("BB-V-1182", survivor, "K-1")]


def test_an_article_naming_a_supplier_while_the_consumer_runs_waits_and_reads_him_merged(
    engine, db_session, shop, factory, monkeypatch
):
    duplicate, survivor = _two_suppliers(db_session, shop)
    with factory() as merging:
        _merge(merging, duplicate, survivor, dealer_group_of(shop.dealership_id))
    # The consumer holds both contacts' locks and found nothing to move; it has not committed.
    reached, release = _pause(monkeypatch, parts_consumers, "repoint_merged_supplier", "consumer")
    errors: list[Exception] = []

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    def creating():
        _create(factory, shop, "BB-V-1182", supplier_numbers=[articles_service.SupplierNumber(duplicate, "K-1")])

    consumer = _run("consumer", errors, consuming)
    try:
        wait_until_paused(reached, consumer, errors, "the consumer never ran")
        creator = _run("creating", errors, creating)
        wait_until_a_backend_waits_on_a_lock(engine)  # the create waits on the consumer's lock
        release.set()
        consumer.join(timeout=LOCK_WAIT_SECONDS)
        creator.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not creator.is_alive() and not consumer.is_alive()
    # The duplicate reads as merged once the create gets the lock: refused, nothing kept.
    assert len(errors) == 1 and isinstance(errors[0], UnprocessableEntityError)
    assert errors[0].details["reason"] == "parts_article_supplier_unknown"
    assert list(db_session.scalars(select(Article.number))) == []
    assert list(db_session.scalars(select(Supplier.contact_id))) == []


def test_a_save_taking_numbers_away_and_the_fold_of_two_suppliers_do_not_wait_on_each_other(
    engine, client, db_session, shop, factory, monkeypatch
):
    """The consumer takes the article's row before it reads the numbers, as the save does. Taking
    the numbers first, it would hold one and wait for the article while the save holds the
    article and waits for the number: a deadlock."""

    duplicate, survivor = _two_suppliers(db_session, shop)
    article = a.create(
        client,
        shop,
        supplierNumbers=[
            {"supplierContactId": str(duplicate), "number": "D-1"},
            {"supplierContactId": str(survivor), "number": "S-1"},
        ],
    )
    with factory() as merging:
        _merge(merging, duplicate, survivor, dealer_group_of(shop.dealership_id))
    # The save holds the Betrieb's lock and the article's row; it names no supplier.
    reached, release = _pause(monkeypatch, articles_service, "check_version", "saving")
    errors: list[Exception] = []

    def saving():
        with factory() as session:
            articles_service.change_article(
                session,
                dealership_id=shop.dealership_id,
                group_id=dealer_group_of(shop.dealership_id),
                article_id=uuid.UUID(article["id"]),
                expected_version=1,
                actor_id=uuid.uuid4(),
                changes={},
                supplier_numbers=[],
            )
            session.commit()

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    saver = _run("saving", errors, saving)
    try:
        wait_until_paused(reached, saver, errors, "the save never read its article")
        consumer = _run("consumer", errors, consuming)
        wait_until_a_backend_waits_on_a_lock(engine)  # the consumer waits on the article's row
        release.set()
        saver.join(timeout=LOCK_WAIT_SECONDS)
        consumer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not saver.is_alive() and not consumer.is_alive()
    assert errors == []
    assert _numbers(db_session) == []
    assert list(db_session.scalars(select(Supplier.contact_id))) == [survivor]


@pytest.mark.parametrize("survivor_first", [True, False], ids=["survivor-sorts-first", "duplicate-sorts-first"])
def test_a_save_naming_both_suppliers_and_the_consumer_of_their_merge_take_the_locks_in_one_order(
    engine, client, db_session, shop, factory, monkeypatch, survivor_first
):
    """Every writer takes contact locks sorted (`locks.lock_supplier_contacts`). The save has
    its first and is held there; the consumer, started then, must wait on **that** lock and
    hold nothing the save still needs. With the consumer taking the duplicate's first, whatever
    its id, the case where the survivor sorts first is a deadlock."""

    one, two = sorted(_two_suppliers(db_session, shop))
    survivor, duplicate = (one, two) if survivor_first else (two, one)
    article = a.create(
        client,
        shop,
        supplierNumbers=[
            {"supplierContactId": str(duplicate), "number": "D-1"},
            {"supplierContactId": str(survivor), "number": "S-1"},
        ],
    )
    group_id = dealer_group_of(shop.dealership_id)
    with factory() as merging:
        _merge(merging, duplicate, survivor, group_id)
    # The save holds the lock of the contact that sorts first, and no other yet.
    reached, release = _pause(monkeypatch, locks, "lock_supplier_contact", "saving")
    errors: list[Exception] = []

    def saving():
        with factory() as session:
            articles_service.change_article(
                session,
                dealership_id=shop.dealership_id,
                group_id=group_id,
                article_id=uuid.UUID(article["id"]),
                expected_version=1,
                actor_id=uuid.uuid4(),
                changes={"name": "Bremsbeläge hinten"},
                # The screen's whole list, as it read it before the merge.
                supplier_numbers=[
                    articles_service.SupplierNumber(duplicate, "D-1"),
                    articles_service.SupplierNumber(survivor, "S-1"),
                ],
            )
            session.commit()

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    saver = _run("saving", errors, saving)
    try:
        wait_until_paused(reached, saver, errors, "the save never took a contact's lock")
        consumer = _run("consumer", errors, consuming)
        wait_until_a_backend_waits_on_a_lock(engine)  # the consumer waits on the save's first lock
        release.set()
        saver.join(timeout=LOCK_WAIT_SECONDS)
        consumer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not saver.is_alive() and not consumer.is_alive()
    assert errors == []
    # The save went first and kept both numbers; the fold then kept the survivor's.
    assert _numbers(db_session) == [("BB-V-1182", survivor, "S-1")]
    db_session.expire_all()
    saved = db_session.scalars(select(Article)).one()
    assert (saved.name, saved.version) == ("Bremsbeläge hinten", 3)


@pytest.mark.parametrize("given_back", [True, False], ids=["rolled-back", "released"])
def test_a_contact_lock_taken_under_a_savepoint_is_given_back_only_when_it_is_rolled_back(factory, given_back):
    """What the consumer's second try stands on (`consumers.py`): rolling the savepoint back
    releases the contact locks taken under it, so it holds none while it takes the new pair;
    releasing the savepoint keeps them with the transaction."""

    contact_id = uuid.uuid4()
    with factory() as holding, factory() as asking:
        attempt = holding.begin_nested()
        locks.lock_supplier_contacts(holding, {contact_id})
        if given_back:
            attempt.rollback()
        else:
            attempt.commit()
        asking.execute(text("SET LOCAL lock_timeout = '500ms'"))
        if given_back:
            locks.lock_supplier_contact(asking, contact_id)
        else:
            with pytest.raises(OperationalError, match="lock timeout"):
                locks.lock_supplier_contact(asking, contact_id)
        asking.rollback()
        holding.rollback()


def test_the_consumers_of_two_merges_take_the_articles_of_every_betrieb_in_one_order(
    engine, client, db_session, shop, factory, monkeypatch
):
    """Two Betriebe of one group, each with a row for the suppliers A, B, C and D and an article
    with a number of each; A merges into B and C into D. Each consumer folds the duplicate's
    rows Betrieb by Betrieb, in the order of the rows' ids — which here is this Betrieb first for
    A and the sister first for C. Locking a Betrieb's articles only when its row is folded,
    each consumer would hold one Betrieb's article and wait for the other's."""

    sister_id = uuid.UUID(create_dealership(client, "Garage Schwester AG", group_of=str(shop.dealership_id)))
    db_session.add(ModuleEntitlement(dealership_id=sister_id, module=ModuleCode.AFTERSALES))
    db_session.commit()
    sister = a.make_shop(client, db_session, sister_id)
    group_id = dealer_group_of(shop.dealership_id)
    assert dealer_group_of(sister_id) == group_id
    one, two, three, four = (
        supplier_contact(db_session, tenant_id=shop.dealership_id, name=name, business=True)
        for name in ("Teile Keler AG", "Teile Keller AG", "Reifen Huber GmbH", "Reifen Hueber GmbH")
    )
    db_session.commit()

    def numbers(*contacts):
        return [articles_service.SupplierNumber(contact, "N-1") for contact in contacts]

    # The order the supplier rows come into being: A here, A and C at the sister's, C here.
    _create(factory, shop, "BB-V-1182", supplier_numbers=numbers(one, two, four))
    _create(factory, sister, "BB-V-1182", supplier_numbers=numbers(one, two, three, four))
    _create(factory, shop, "BS-V-3340", supplier_numbers=numbers(one, three))
    db_session.expire_all()
    rows = {
        (row.contact_id, row.tenant_id): row.id
        for row in db_session.scalars(select(Supplier).where(Supplier.contact_id.in_([one, three])))
    }
    assert rows[(one, shop.dealership_id)] < rows[(one, sister_id)], "the test needs A's row here to come first"
    assert rows[(three, sister_id)] < rows[(three, shop.dealership_id)], "the test needs C's row at the sister's first"
    with factory() as merging:
        _merge(merging, one, two, group_id)
    with factory() as merging:
        _merge(merging, three, four, group_id)
    # The first consumer has folded A's row of this Betrieb and holds what that took.
    reached, release = _pause(monkeypatch, suppliers_service, "move_to_survivor", "first")
    errors: list[Exception] = []

    def consuming(duplicate):
        def run():
            with factory() as session:
                _consume(session, duplicate)

        return run

    first = _run("first", errors, consuming(one))
    try:
        wait_until_paused(reached, first, errors, "the first consumer never folded a row")
        second = _run("second", errors, consuming(three))
        wait_until_a_backend_waits_on_a_lock(engine)  # the second waits for an article the first holds
        release.set()
        first.join(timeout=LOCK_WAIT_SECONDS)
        second.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not first.is_alive() and not second.is_alive()
    assert errors == []
    # Every article keeps one number per supplier that is left: B's and D's.
    assert sorted(set(_numbers(db_session))) == sorted(
        {("BB-V-1182", two, "N-1"), ("BB-V-1182", four, "N-1"), ("BS-V-3340", two, "N-1"), ("BS-V-3340", four, "N-1")}
    )
    assert sorted(db_session.scalars(select(Supplier.contact_id).distinct())) == sorted([two, four])


@pytest.mark.parametrize("survivor_has_a_row", [False, True], ids=["re-pointed", "folded"])
def test_the_consumer_of_a_merge_takes_an_articles_lock_only_where_two_rows_fold(
    db_session, shop, factory, survivor_has_a_row
):
    """Where the survivor has no row in the Betrieb, the duplicate's row is re-pointed and no
    article changes: the consumer asks for no article's lock and passes a save that holds one
    (third review, finding 2). Where the two rows fold, the article is its to change — it waits
    for the save, here until the timeout says so."""

    duplicate, survivor = _two_suppliers(db_session, shop)
    _create(factory, shop, "BB-V-1182", supplier_numbers=[articles_service.SupplierNumber(duplicate, "N-1")])
    if survivor_has_a_row:
        _create(factory, shop, "BS-V-3340", supplier_numbers=[articles_service.SupplierNumber(survivor, "N-9")])
    with factory() as merging:
        _merge(merging, duplicate, survivor, dealer_group_of(shop.dealership_id))

    with factory() as holding, factory() as consuming:
        # Someone's save holds the article that has the duplicate's number.
        holding.execute(select(Article.id).where(Article.number == "BB-V-1182").with_for_update())
        # In the consumer's own transaction: a setting committed on its own could stay with a
        # connection the next transaction does not get from the pool.
        consuming.execute(text("SET LOCAL lock_timeout = '1500ms'"))
        try:
            if survivor_has_a_row:
                with pytest.raises(OperationalError, match="lock timeout"):
                    _consume(consuming, duplicate)
            else:
                _consume(consuming, duplicate)
        finally:
            consuming.rollback()
            holding.rollback()

    if not survivor_has_a_row:
        assert _numbers(db_session) == [("BB-V-1182", survivor, "N-1")]


def test_where_one_betrieb_folds_the_consumer_waits_for_no_article_of_a_betrieb_that_is_only_re_pointed(
    client, db_session, shop, factory
):
    """The duplicate has a supplier row in this Betrieb and in its sister, the survivor only at
    the sister's: there the two rows fold, here the duplicate's row is only re-pointed. The
    consumer locks the sister's articles and none of this Betrieb's, so a save holding this
    Betrieb's article does not stop it (fourth review of PR 6, finding A)."""

    sister_id = uuid.UUID(create_dealership(client, "Garage Schwester AG", group_of=str(shop.dealership_id)))
    db_session.add(ModuleEntitlement(dealership_id=sister_id, module=ModuleCode.AFTERSALES))
    db_session.commit()
    sister = a.make_shop(client, db_session, sister_id)
    duplicate, survivor = _two_suppliers(db_session, shop)
    _create(factory, shop, "BB-V-1182", supplier_numbers=[articles_service.SupplierNumber(duplicate, "N-1")])
    _create(
        factory,
        sister,
        "BS-V-3340",
        supplier_numbers=[
            articles_service.SupplierNumber(duplicate, "N-1"),
            articles_service.SupplierNumber(survivor, "N-9"),
        ],
    )
    with factory() as merging:
        _merge(merging, duplicate, survivor, dealer_group_of(shop.dealership_id))

    with factory() as holding, factory() as consuming:
        # Someone's save holds this Betrieb's article, whose supplier row is only re-pointed.
        holding.execute(
            select(Article.id)
            .where(Article.tenant_id == shop.dealership_id, Article.number == "BB-V-1182")
            .with_for_update()
        )
        # In the consumer's own transaction: a setting committed on its own could stay with a
        # connection the next transaction does not get from the pool.
        consuming.execute(text("SET LOCAL lock_timeout = '1500ms'"))
        try:
            _consume(consuming, duplicate)
        finally:
            consuming.rollback()
            holding.rollback()

    # Here the number moved with the re-pointed row; at the sister's the duplicate's was dropped
    # for the survivor's (one number per article and supplier).
    assert sorted(_numbers(db_session)) == sorted([("BB-V-1182", survivor, "N-1"), ("BS-V-3340", survivor, "N-9")])


def test_an_article_merge_moving_a_suppliers_number_and_his_contact_merge_wait_in_turn(
    engine, db_session, shop, factory, monkeypatch
):
    """Ruling 205 and ADR-267 (e), (q): a contact merge consumed while an article merge moves that
    supplier's number waits for the article merge — on the contact lock the merge takes first, as
    every Parts writer does, and behind it on the article rows the merge holds (so this test would
    also pass on the rows alone: it pins the outcome, not which lock is met first) — and then
    folds the number where the article merge left it: on the article that stays."""

    from app.parts.services import article_merge

    duplicate, survivor = _two_suppliers(db_session, shop)
    _create(factory, shop, "A-1")
    _create(factory, shop, "A-2", supplier_numbers=[articles_service.SupplierNumber(duplicate, "K-1")])
    ids = {number: article_id for number, article_id in db_session.execute(select(Article.number, Article.id))}
    # The article merge holds the duplicate's lock and has moved the number; it has not committed.
    reached, release = _pause(monkeypatch, article_merge, "_move_supplier_numbers", "merging")
    errors: list[Exception] = []

    def merging():
        with factory() as session:
            article_merge.merge_articles(
                session,
                dealership_id=shop.dealership_id,
                survivor_id=ids["A-1"],
                survivor_version=1,
                merged_id=ids["A-2"],
                merged_version=1,
                actor_id=None,
                parts_module=True,
            )
            session.commit()

    def consuming():
        with factory() as session:
            _consume(session, duplicate)

    merger = _run("merging", errors, merging)
    try:
        wait_until_paused(reached, merger, errors, "the article merge never moved the numbers")
        with factory() as contacts:
            _merge(contacts, duplicate, survivor, dealer_group_of(shop.dealership_id))  # commits; no Parts lock
        consumer = _run("consumer", errors, consuming)
        wait_until_a_backend_waits_on_a_lock(engine)  # the consumer waits on the article merge's lock
        release.set()
        merger.join(timeout=LOCK_WAIT_SECONDS)
        consumer.join(timeout=LOCK_WAIT_SECONDS)
    finally:
        release.set()

    assert not merger.is_alive() and not consumer.is_alive()
    assert errors == []
    assert _numbers(db_session) == [("A-1", survivor, "K-1")]
