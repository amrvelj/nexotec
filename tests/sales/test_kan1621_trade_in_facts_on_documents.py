"""KAN-1621 (ADR-500): the offer and the Kaufvertrag say when the trade-in car was first
registered and how many km it had, as its valuation holds them. The two are frozen on the deal when
the valuation is attached, completed at a print or the signing of a deal that took its valuation
before they existed, and never moved once the contract is signed."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.core.i18n import SwissLanguage
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.offer import SalesOffer
from app.sales.models.version import SalesContractVersion, VersionKind
from app.sales.services.contract import create_contract
from app.sales.services.document import (
    build_contract_content,
    build_offer_content,
    generate_contract_document,
    generate_offer_document,
)
from app.sales.services.offer import copy_offer
from app.sales.services.trade_in import attach_trade_in_valuation, remove_trade_in, set_trade_in
from app.valuation.models.valuation import Valuation
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation
from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL
from tests.sales.test_kan955_contract_document_written import ACTOR, _confirm, _documents, _offer
from tests.sales.test_sales_documents import _TRADE_IN_PURCHASE_SENTINEL, _bare_contract, _bare_offer
from tests.sales.test_sales_idempotency import (  # noqa: F401 - the fixture is used by name
    app_sessions_on_the_test_engine,
)
from tests.sales.test_sales_lifecycle_reservation import _dealership

VIN, OTHER_VIN = "WVWZZZ1KZAW001621", "TMBJJ7NE0L0001621"
REGISTERED, MILEAGE = dt.date(2019, 5, 7), 84250
PRINTED = {"Erstinverkehrsetzung": "07.05.2019", "Kilometerstand": "84'250 km"}


def _valuation(db, dealership, *, vin=VIN, registered=REGISTERED, mileage=MILEAGE) -> Valuation:
    return create_valuation(
        db, tenant_id=dealership.id, group_id=dealership.dealer_group_id, actor_id=ACTOR,
        data=ValuationCreate(
            vin=vin, vehicle_make="VW", vehicle_model="Golf", source="manual", final_offer=Decimal("12000.00"),
            vehicle_first_registration=registered, mileage=mileage, is_draft=False,
        ),
    )


def _offer_with(db, dealership, valuation: Valuation) -> SalesOffer:
    offer = _offer(db, dealership.id, dealership.dealer_group_id)
    return attach_trade_in_valuation(db, deal=offer, valuation_id=valuation.id, actor_id=ACTOR)


def _as_before(db, deal) -> None:
    """The deal as one that took its valuation before the two columns existed."""

    deal.trade_in_first_registration = deal.trade_in_mileage = None
    db.commit()


def _facts(deal) -> tuple[dt.date | None, int | None]:
    return deal.trade_in_first_registration, deal.trade_in_mileage


def _trade_in(content: dict, heading: str = "Eintauschfahrzeug") -> dict[str, str]:
    (block,) = [b for b in content["blocks"] if b["kind"] == "key_value" and b.get("heading") == heading]
    return {row["label"]: row["value"] for row in block["rows"]}


def _printed(rows: dict[str, str]) -> dict[str, str]:
    return {label: value for label, value in rows.items() if label in PRINTED}


# --- what both documents print -------------------------------------------------------------------


def test_both_documents_print_what_the_valuation_holds(db_session):
    dealership = _dealership(db_session)
    offer = _offer_with(db_session, dealership, _valuation(db_session, dealership))
    expected = {"Bezeichnung": "VW Golf", "VIN": VIN, **PRINTED, "Eintauschwert": "CHF 12'000.00"}

    printed = generate_offer_document(db_session, offer=offer, actor_id=ACTOR)
    assert _trade_in(printed.content_definition) == expected
    assert list(_trade_in(printed.content_definition)) == list(expected)

    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    assert _facts(contract) == (REGISTERED, MILEAGE)
    [at_creation] = _documents(db_session, contract)
    assert _trade_in(at_creation.content_definition) == expected


@pytest.mark.parametrize(
    ("language", "heading", "labels"),
    [
        (SwissLanguage.DE, "Eintauschfahrzeug", ["Bezeichnung", "VIN", "Erstinverkehrsetzung", "Kilometerstand", "Eintauschwert"]),
        (SwissLanguage.FR, "Véhicule de reprise", ["Désignation", "VIN", "1re mise en circulation", "Kilométrage", "Valeur de reprise"]),
        (SwissLanguage.IT, "Veicolo permutato", ["Denominazione", "VIN", "1a immatricolazione", "Chilometraggio", "Valore di permuta"]),
        (SwissLanguage.EN, "Trade-in vehicle", ["Description", "VIN", "First registration", "Mileage", "Trade-in value"]),
    ],
)
def test_the_two_are_labelled_in_the_contacts_language(language, heading, labels):
    held = {
        "trade_in_label": "VW Golf", "trade_in_vin": VIN, "trade_in_value": Decimal("12000.00"),
        "trade_in_first_registration": REGISTERED, "trade_in_mileage": MILEAGE,
    }
    for content in (
        build_offer_content(_bare_offer(**held), language=language, vat_rate=None),
        build_contract_content(_bare_contract(**held), language=language, vat_rate=None),
    ):
        rows = _trade_in(content.model_dump(mode="json"), heading)
        assert rows == dict(zip(labels, ["VW Golf", VIN, "07.05.2019", "84'250 km", "CHF 12'000.00"], strict=True))
        assert str(_TRADE_IN_PURCHASE_SENTINEL) not in content.model_dump_json()  # the seller's figure


@pytest.mark.parametrize(
    ("registered", "mileage", "expected"),
    [
        (None, None, {}),
        (None, 0, {"Kilometerstand": "0 km"}),
        (REGISTERED, None, {"Erstinverkehrsetzung": "07.05.2019"}),
    ],
)
def test_what_the_valuation_does_not_hold_is_not_printed(db_session, registered, mileage, expected):
    dealership = _dealership(db_session)
    valuation = _valuation(db_session, dealership, registered=registered, mileage=mileage)

    printed = generate_offer_document(db_session, offer=_offer_with(db_session, dealership, valuation), actor_id=ACTOR)

    assert _printed(_trade_in(printed.content_definition)) == expected


# --- frozen with the deal ------------------------------------------------------------------------


def test_a_signed_contract_never_moves(db_session, engine):
    dealership = _dealership(db_session)
    valuation = _valuation(db_session, dealership)
    offer = _offer_with(db_session, dealership, valuation)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    contract = _confirm(db_session, engine, contract, dealership.dealer_group_id)
    signed = db_session.scalars(
        sa.select(SalesContractVersion).where(
            SalesContractVersion.contract_id == contract.id, SalesContractVersion.kind == VersionKind.CONFIRMED
        )
    ).one()
    assert (signed.trade_in["firstRegistration"], signed.trade_in["mileage"]) == ("2019-05-07", MILEAGE)

    # Nothing changes a valuation (ADR-066); were one changed all the same, the paper stands.
    row = db_session.get(Valuation, valuation.id)
    row.mileage, row.vehicle_first_registration = 99999, dt.date(2020, 1, 1)
    db_session.commit()
    generate_contract_document(db_session, contract=db_session.get(SalesContract, contract.id), actor_id=ACTOR)

    documents = _documents(db_session, contract)
    assert [_printed(_trade_in(d.content_definition)) for d in documents] == [PRINTED] * len(documents)
    assert len(documents) == 2


def test_a_contract_signed_without_them_is_printed_again_without_them(db_session, engine):
    """Signed before the two were kept: a print after the signing never says more than the paper."""

    dealership = _dealership(db_session)
    offer = _offer_with(db_session, dealership, _valuation(db_session, dealership))
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    contract = _confirm(db_session, engine, contract, dealership.dealer_group_id)
    _as_before(db_session, contract)

    reprint = generate_contract_document(db_session, contract=contract, actor_id=ACTOR)

    assert _printed(_trade_in(reprint.content_definition)) == {}
    assert _facts(contract) == (None, None)


def test_a_deal_that_took_its_valuation_before_is_completed_when_it_is_printed(db_session):
    dealership = _dealership(db_session)
    offer = _offer_with(db_session, dealership, _valuation(db_session, dealership))
    _as_before(db_session, offer)
    version = offer.version

    printed = generate_offer_document(db_session, offer=offer, actor_id=ACTOR)

    assert _printed(_trade_in(printed.content_definition)) == PRINTED
    assert offer.version == version  # no edit: an open workspace's next save must not meet a 409

    _as_before(db_session, offer)
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    assert _facts(contract) == (REGISTERED, MILEAGE)


def test_signing_completes_a_pending_contract_and_writes_the_paper_that_says_so(db_session, engine, monkeypatch):
    dealership = _dealership(db_session)
    offer = _offer_with(db_session, dealership, _valuation(db_session, dealership))
    _as_before(db_session, offer)
    with monkeypatch.context() as before:
        before.setattr("app.sales.services.document.bring_trade_in_facts_up_to_date", lambda db, *, deal: None)
        contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    [first] = _documents(db_session, contract)
    assert _printed(_trade_in(first.content_definition)) == {}

    contract = _confirm(db_session, engine, contract, dealership.dealer_group_id)

    assert contract.status == ContractStatus.CONFIRMED
    assert [_printed(_trade_in(d.content_definition)) for d in _documents(db_session, contract)] == [{}, PRINTED]


def test_a_deal_whose_valuation_is_gone_still_prints(db_session):
    dealership = _dealership(db_session)
    offer = _offer_with(db_session, dealership, _valuation(db_session, dealership))
    offer.trade_in_valuation_id = uuid.uuid4()
    _as_before(db_session, offer)

    printed = generate_offer_document(db_session, offer=offer, actor_id=ACTOR)

    assert _printed(_trade_in(printed.content_definition)) == {}


# --- whose facts they are ------------------------------------------------------------------------


def test_the_valuation_of_another_car_lends_the_deals_car_nothing(db_session):
    """A deal that named its trade-in car could take another car's valuation until KAN-1786
    refused it. Such a deal prints its car's VIN without the other's mileage."""

    dealership = _dealership(db_session)
    offer = set_trade_in(
        db_session, deal=_offer(db_session, dealership.id, dealership.dealer_group_id),
        group_id=dealership.dealer_group_id, vin=OTHER_VIN, plate=None, canton=None,
        vehicle_label="Skoda Octavia", contact_id=None, actor_id=ACTOR,
    )
    offer.trade_in_valuation_id = _valuation(db_session, dealership).id
    offer.trade_in_value = Decimal("12000.00")
    db_session.commit()

    printed = generate_offer_document(db_session, offer=offer, actor_id=ACTOR)

    assert _trade_in(printed.content_definition) == {
        "Bezeichnung": "Skoda Octavia", "VIN": OTHER_VIN, "Eintauschwert": "CHF 12'000.00",
    }


def test_the_facts_go_with_the_valuation_and_with_the_car(db_session):
    dealership = _dealership(db_session)
    offer = _offer_with(db_session, dealership, _valuation(db_session, dealership))

    offer = attach_trade_in_valuation(
        db_session, deal=offer, actor_id=ACTOR,
        valuation_id=_valuation(db_session, dealership, registered=None, mileage=85000).id,
    )
    assert _facts(offer) == (None, 85000)

    offer = set_trade_in(
        db_session, deal=offer, group_id=dealership.dealer_group_id, vin=OTHER_VIN, plate=None, canton=None,
        vehicle_label="Skoda Octavia", contact_id=None, actor_id=ACTOR,
    )
    assert (offer.trade_in_valuation_id, *_facts(offer)) == (None, None, None)

    # FR-S-08: the car's valid valuation is attached by itself, with its facts.
    offer = set_trade_in(
        db_session, deal=offer, group_id=dealership.dealer_group_id, vin=VIN, plate=None, canton=None,
        vehicle_label="VW Golf", contact_id=None, actor_id=ACTOR,
    )
    assert _facts(offer) == (None, 85000)

    offer = remove_trade_in(db_session, deal=offer, actor_id=ACTOR)
    assert _facts(offer) == (None, None)


def test_a_copied_offer_carries_them(db_session):
    dealership = _dealership(db_session)
    offer = _offer_with(db_session, dealership, _valuation(db_session, dealership))

    assert _facts(copy_offer(db_session, source=offer, actor_id=ACTOR)) == (REGISTERED, MILEAGE)


# --- the migration -------------------------------------------------------------------------------


@POSTGRES_SQL
def test_the_migration_down_and_up_again():
    tables = ("sales_offer", "sales_contract")

    def columns(engine) -> set[tuple[str, str, bool]]:
        inspector = sa.inspect(engine)
        return {
            (table, column["name"], column["nullable"])
            for table in tables
            for column in inspector.get_columns(table)
            if column["name"] in ("trade_in_first_registration", "trade_in_mileage")
        }

    held = {(t, name, True) for t in tables for name in ("trade_in_first_registration", "trade_in_mileage")}
    with migrated_copy() as url:
        engine = sa.create_engine(url)
        try:
            assert columns(engine) == held
            run_alembic(url, "downgrade", "sales@e4a1c7d93b20").expect_ok()
            assert columns(engine) == set()
            run_alembic(url, "upgrade", "heads").expect_ok()
            assert columns(engine) == held
        finally:
            engine.dispose()
