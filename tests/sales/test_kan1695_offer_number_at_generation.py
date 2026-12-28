"""KAN-1695 (ADR-507): an offer takes its number when it is generated.

A draft, a copied offer included, has none. The number comes from the Betrieb's range (ADR-109) in the
transaction that ends the draft: at «Offerte generieren», or when a contract is made straight from it;
once, also when both happen at the same time. A draft from before keeps the number it had. What the
seller previews on a draft names no number, and the same document names it once the offer is generated.
"""

import importlib.util
import os
import pathlib
import threading
import uuid
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.orm import sessionmaker

import app.sales.services.offer as offer_module
from app.core.errors import ConflictError
from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.platform.organisation.models.number_range import NumberRange, NumberRangeDocumentType
from app.sales.i18n import t
from app.sales.models.contract import SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.document import SalesDocument
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.reconciliation import CHECKS
from app.sales.services.contract import create_contract
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.document import generate_offer_document, render_document_pdf
from app.sales.services.number_at_print import NUMBER_AT_PRINT
from app.sales.services.offer import copy_offer, create_offer, finalize_offer
from tests.identity_support import create_dealership, create_user
from tests.migration_support import migrated_test_engine
from tests.race_support import LOCK_WAIT_SECONDS
from tests.sales.test_sales_contract_offer_lock import _wait_for_a_blocked_lock
from tests.sales.test_sales_offer_refinements import _make_dealership, _offer_with_vehicle, _stock_item
from tests.sales.test_sales_owner import _as, _buyer

_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _ready_draft(db_session) -> SalesOffer:
    dealership = _make_dealership(db_session)
    return _offer_with_vehicle(db_session, dealership.id, _stock_item(db_session, dealership.id))


def _last_given(db_session, tenant_id: uuid.UUID) -> int:
    last = db_session.scalar(
        sa.select(NumberRange.last_value).where(
            NumberRange.tenant_id == tenant_id, NumberRange.document_type == NumberRangeDocumentType.OFFER
        )
    )
    return last or 0


# -- when the number is taken -------------------------------------------------------------------


def test_a_draft_has_no_number_and_uses_none_up(db_session):
    dealership = _make_dealership(db_session)

    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    assert (offer.status, offer.offer_number) == (OfferStatus.DRAFT, None)
    deal = db_session.get(SalesDeal, offer.id)
    assert (deal.number, deal.offer_number) == (None, None)
    [created] = db_session.query(OutboxMessage).filter_by(aggregate_id=offer.id).all()
    assert created.payload == {"offerId": str(offer.id), "offerNumber": None}
    assert _last_given(db_session, dealership.id) == 0


def test_generating_takes_the_next_number_and_the_deal_row_follows(db_session):
    offer = _ready_draft(db_session)
    abandoned = create_offer(db_session, tenant_id=offer.tenant_id, actor_id=uuid.uuid4())

    finalize_offer(db_session, offer=offer, actor_id=uuid.uuid4())

    assert (offer.status, offer.offer_number) == (OfferStatus.OPEN, "O-000001")
    deal = db_session.get(SalesDeal, offer.id)
    assert (deal.number, deal.offer_number, deal.status) == ("O-000001", "O-000001", "open")
    assert abandoned.offer_number is None and _last_given(db_session, offer.tenant_id) == 1


def test_a_refused_generation_takes_no_number(db_session):
    dealership = _make_dealership(db_session)
    offer = create_offer(db_session, tenant_id=dealership.id, actor_id=uuid.uuid4())

    with pytest.raises(ConflictError) as refused:
        finalize_offer(db_session, offer=offer, actor_id=uuid.uuid4())

    assert refused.value.details["reason"] == "missing_containers"
    assert str(refused.value).startswith("This draft offer is missing")
    assert offer.offer_number is None and _last_given(db_session, dealership.id) == 0


def test_a_copy_has_no_number_until_it_is_generated(db_session):
    source = _ready_draft(db_session)
    finalize_offer(db_session, offer=source, actor_id=uuid.uuid4())

    copy = copy_offer(db_session, source=source, actor_id=uuid.uuid4())

    assert (copy.status, copy.offer_number) == (OfferStatus.DRAFT, None)
    finalize_offer(db_session, offer=copy, actor_id=uuid.uuid4())
    assert (source.offer_number, copy.offer_number) == ("O-000001", "O-000002")


def test_a_contract_straight_from_a_draft_gives_the_offer_its_number(db_session):
    offer = _ready_draft(db_session)

    contract = create_contract(db_session, tenant_id=offer.tenant_id, offer=offer, actor_id=uuid.uuid4())

    assert (offer.offer_number, contract.offer_number) == ("O-000001", "O-000001")
    assert db_session.get(SalesDeal, offer.id).offer_number == "O-000001"


def test_a_draft_that_has_a_number_keeps_it(db_session):
    offer = _ready_draft(db_session)
    offer.offer_number = "O-000777"  # started before the number moved to the generation
    db_session.commit()

    finalize_offer(db_session, offer=offer, actor_id=uuid.uuid4())

    assert offer.offer_number == "O-000777" and _last_given(db_session, offer.tenant_id) == 0


def test_the_api_answers_a_draft_without_a_number_and_a_second_press_takes_none(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = client.post("/v1/sales/offers", headers=_as(seller)).json()
    assert offer["offerNumber"] is None
    filled = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={
            "contactId": _buyer(client, seller)["id"], "vehicleSource": "manual", "vehicleLabel": "VW Golf 8 GTI",
            "manualVehicleCondition": "new", "manualBasePrice": "36000.00",
        },
        headers={**_as(seller), "If-Match": str(offer["version"])},
    ).json()
    press = {**_as(seller), "If-Match": str(filled["version"])}

    first = client.post(f"/v1/sales/offers/{offer['id']}/finalize", json={}, headers=press)
    second = client.post(f"/v1/sales/offers/{offer['id']}/finalize", json={}, headers=press)

    assert (first.status_code, first.json()["offerNumber"]) == (200, "O-000001"), first.text
    assert second.status_code == 409, second.text
    assert _last_given(db_session, uuid.UUID(seller["dealershipId"])) == 1


@_postgres_only
def test_a_generation_and_a_contract_at_the_same_time_take_one_number(db_session, engine):
    """The contract waits on the offer's row, then finds the number the generation took."""

    draft = _ready_draft(db_session)
    offer_id, tenant_id = draft.id, draft.tenant_id
    db_session.commit()
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    outcome: list[object] = []

    def contract() -> None:
        with factory() as session:
            try:
                made = create_contract(
                    session, tenant_id=tenant_id, offer=session.get(SalesOffer, offer_id), actor_id=uuid.uuid4()
                )
                outcome.append(made.offer_number)
            except BaseException as exc:  # noqa: BLE001 - asserted below, never swallowed
                outcome.append(exc)

    other = threading.Thread(target=contract)
    blocked: list[bool] = []
    real = offer_module.take_offer_number

    def after_the_contract_waits(*args, **kwargs):
        number = real(*args, **kwargs)
        other.start()
        blocked.append(_wait_for_a_blocked_lock(engine))
        return number

    with factory() as session, patch.object(offer_module, "take_offer_number", side_effect=after_the_contract_waits):
        # As the route reads it: under the row's lock.
        offer = session.scalar(sa.select(SalesOffer).where(SalesOffer.id == offer_id).with_for_update())
        finalize_offer(session, offer=offer, actor_id=uuid.uuid4())
        number = offer.offer_number
    other.join(timeout=LOCK_WAIT_SECONDS)

    assert blocked == [True] and not other.is_alive()
    assert number == "O-000001" and outcome == [number]
    assert _last_given(db_session, tenant_id) == 1


# -- what names an offer without a number ------------------------------------------------------


def _printed(db_session, document: SalesDocument):
    with patch("app.sales.services.document.render_document", return_value=b"%PDF-stub") as render:
        render_document_pdf(db_session, document=document, dealership_id=document.tenant_id)
    return render.call_args.kwargs["content"]


def test_the_previewed_document_names_the_number_once_the_offer_has_it(db_session):
    offer = _ready_draft(db_session)
    footer = f"Bitte nennen Sie {NUMBER_AT_PRINT}."
    with patch("app.sales.services.document.offer_standard_texts", return_value=(f"Zu {NUMBER_AT_PRINT}:", footer)):
        document = generate_offer_document(db_session, offer=offer, actor_id=None)

    before = _printed(db_session, document)
    finalize_offer(db_session, offer=offer, actor_id=None)
    after = _printed(db_session, document)

    assert (before.title, before.blocks[0].text) == ("Offerte", "Zu (Nummer folgt):")
    assert before.footer_text == "Bitte nennen Sie (Nummer folgt)."
    assert (after.title, after.blocks[0].text) == ("Offerte O-000001", "Zu O-000001:")
    assert after.footer_text == "Bitte nennen Sie O-000001."
    assert before.blocks[1:] == after.blocks[1:]  # nothing else moved
    assert db_session.query(SalesDocument).count() == 1  # the document that was checked is the one kept


@pytest.mark.parametrize("language", list(SwissLanguage))
def test_every_language_has_its_words_for_a_document_without_a_number(language):
    assert t(language, "offer.title", number="").strip() == t(language, "offer.titleWithoutNumber")
    assert t(language, "offer.numberFollows").startswith("(")


@pytest.mark.parametrize("number", [None, "O-000777"], ids=["without a number", "with its number from before"])
def test_a_draft_s_document_cannot_be_sent(client, db_session, number):
    seller = create_user(client, create_dealership(client))
    offer = client.post("/v1/sales/offers", headers=_as(seller)).json()
    client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={"contactId": _buyer(client, seller)["id"]},
        headers={**_as(seller), "If-Match": str(offer["version"])},
    )
    document = client.post(f"/v1/sales/offers/{offer['id']}/documents", headers=_as(seller)).json()
    db_session.get(SalesOffer, uuid.UUID(offer["id"])).offer_number = number
    db_session.commit()

    options = client.get(f"/v1/sales/documents/{document['id']}/send-options", headers=_as(seller))
    sent = client.post(f"/v1/sales/documents/{document['id']}/send", json={"channel": "email"}, headers=_as(seller))

    for refused in (options, sent):
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"]["details"]["reason"] == "offer_not_generated"


def test_reconciliation_reports_no_draft_for_its_missing_number(db_session):
    offer = _ready_draft(db_session)
    check = next(c for c in CHECKS if c.label.startswith("sales_offer.offer_number is not a number"))
    assert list(check.find(db_session)) == []

    offer.offer_number = "O-000777"
    db_session.commit()
    assert list(check.find(db_session)) == [offer.id]


@_postgres_only
def test_the_database_keeps_a_sent_offer_from_standing_without_a_number(db_session):
    offer = _ready_draft(db_session)
    offer.status = OfferStatus.OPEN
    with pytest.raises(sa.exc.IntegrityError, match="ck_sales_offer_open_has_number"):
        db_session.flush()
    db_session.rollback()


# -- the migration -----------------------------------------------------------------------------

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "sales"


def _load():
    (path,) = sorted(_VERSIONS.glob("d5f2a8c03e71_*.py"))
    spec = importlib.util.spec_from_file_location("kan1695_offer_number", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


class TestMigration:
    @pytest.fixture
    def engine(self):
        with migrated_test_engine() as eng:
            yield eng

    @staticmethod
    def _run(engine, step) -> None:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step()

    @staticmethod
    def _numbers(engine) -> dict[uuid.UUID, tuple[str | None, str | None]]:
        with engine.connect() as conn:
            rows = conn.execute(
                sa.text("SELECT o.id, o.offer_number, d.number FROM sales_offer o JOIN sales_deal d ON d.id = o.id")
            ).all()
        return {row[0]: (row[1], row[2]) for row in rows}

    @_postgres_only
    def test_down_and_up_keep_every_number_and_change_no_draft(self, db_session, engine):
        without = _ready_draft(db_session)
        numbered = create_offer(db_session, tenant_id=without.tenant_id, actor_id=uuid.uuid4())
        numbered.offer_number = "O-000777"
        upsert_deal_projection(db_session, offer=numbered)
        sent = _offer_with_vehicle(db_session, without.tenant_id, _stock_item(db_session, without.tenant_id))
        finalize_offer(db_session, offer=sent, actor_id=uuid.uuid4())
        ids = (without.id, numbered.id, sent.id)
        db_session.commit()
        before = self._numbers(engine)
        assert before == {
            ids[0]: (None, None), ids[1]: ("O-000777", "O-000777"), ids[2]: ("O-000001", "O-000001"),
        }

        self._run(engine, _MIGRATION.downgrade)
        stand_in = f"D-{ids[0].hex[-14:]}"
        assert self._numbers(engine) == {**before, ids[0]: (stand_in, stand_in)}

        self._run(engine, _MIGRATION.upgrade)
        assert self._numbers(engine) == before
        with engine.connect() as conn:
            # A draft from before counts from its last write, never as older.
            assert conn.scalar(sa.text("SELECT count(*) FROM sales_offer WHERE edited_at <> updated_at")) == 0

    @_postgres_only
    @pytest.mark.parametrize(
        "since", ["status = 'open'", "status = 'cancelled', status_before_cancel = 'open'"], ids=["sent", "cancelled since"]
    )
    def test_an_offer_sent_with_its_stand_in_number_keeps_it(self, db_session, engine, since):
        offer = _ready_draft(db_session)
        offer_id = offer.id
        db_session.commit()
        self._run(engine, _MIGRATION.downgrade)
        with engine.begin() as conn:
            conn.execute(sa.text(f"UPDATE sales_offer SET {since}"))

        self._run(engine, _MIGRATION.upgrade)

        assert self._numbers(engine)[offer_id][0] == f"D-{offer_id.hex[-14:]}"


def test_no_contract_names_an_offer_without_a_number(db_session):
    offer = _ready_draft(db_session)
    create_contract(db_session, tenant_id=offer.tenant_id, offer=offer, actor_id=uuid.uuid4())
    assert db_session.scalar(sa.select(SalesContract.offer_number)) == offer.offer_number is not None
