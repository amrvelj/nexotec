"""KAN-1329: the offer and the Kaufvertrag say which car is sold (VIN, Stammnummer, first
registration, mileage, colour, chosen options), name the buyer at his domicile, print the day as a
Swiss reader writes it, carry the trade-in car and the leasing figures alike, name each accessory,
and print one price for a car that has one.

The facts are frozen in the deal's `vehicle_snapshot` and completed until signing (ADR-NEW-1329)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.contact.models.contact import ContactAddress
from app.contact.public import domicile_address
from app.core import relative_dates
from app.core.errors import NotFoundError
from app.core.i18n import SwissLanguage
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.public import get_stock_item_document_facts
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.platform.public import KeyValueBlock, LineItemsBlock, ParagraphBlock
from app.sales.models.contract import FinancingKind
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.schemas.line_item import LineItemAccessoryInput, LineItemFactoryOptionPatch, LineItemsReplaceRequest
from app.sales.schemas.offer import OfferUpdate
from app.sales.services import document as document_service
from app.sales.services.contract import confirm_contract, create_contract
from app.sales.services.document import (
    build_contract_content,
    build_offer_content,
    generate_contract_document,
    generate_offer_document,
)
from app.sales.services.line_items import replace_line_items
from app.sales.services.offer import create_offer, update_offer
from app.vehicle.models.configuration import VehicleConfiguration, VehicleConfigurationOption
from app.vehicle.public import document_car_facts
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.cross_context.test_configurator_hosts import _build_configuration, _session_factory
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.sales.test_sales_documents import _bare_contract, _bare_offer, _make_dealership
from tests.sales.test_sales_lifecycle_reservation import _contact
from tests.sales.test_sales_offer_refinements import _stock_item
from tests.vin_support import unique_vin

DE = SwissLanguage.DE
ACTOR = uuid.uuid4()


# --- reading a document ---------------------------------------------------------


def _blocks(content: dict, heading: str) -> list[dict]:
    return [b for b in content["blocks"] if b["kind"] == "key_value" and b.get("heading") == heading]


def _rows(content: dict, heading: str) -> dict[str, str]:
    (block,) = _blocks(content, heading)
    return {row["label"]: row["value"] for row in block["rows"]}


def _paragraphs(content: dict) -> list[str]:
    return [b["text"] for b in content["blocks"] if b["kind"] == "paragraph"]


def _price_lines(content: dict) -> dict[str, Decimal]:
    (block,) = (b for b in content["blocks"] if b["kind"] == "line_items")
    return {line["label"]: Decimal(line["amount"]) for line in block["lines"]}


# --- deals ----------------------------------------------------------------------


def _used_car(db, tenant_id) -> StockItem:
    """A used car as Stock and Vehicle hold it: its own facts, and a vehicle record with the
    Stammnummer."""

    vin = unique_vin()
    item = create_stock_item(
        db, tenant_id=tenant_id, actor_id=ACTOR,
        data=StockItemCreate(vehicle_label="Seat Leon 1.5 eTSI", condition=StockItemCondition.USED, vin=vin),
    )
    record = create_vehicle_mdm(db, vin=vin, catalogue_variant_id=None)
    record.stammnummer = "123456789"
    item.vehicle_id = record.id
    item.first_registration_date = dt.date(2021, 3, 4)
    item.odometer_km = 45000
    item.exterior_colour = "Nevada-Weiss"
    db.commit()
    return item


def _offer_on(db, dealership, item, **fields):
    contact = _contact(db, dealership.dealer_group_id)
    offer = create_offer(db, tenant_id=dealership.id, actor_id=ACTOR)
    return update_offer(
        db, offer=offer, group_id=dealership.dealer_group_id, actor_id=ACTOR,
        data=OfferUpdate(contact_id=contact.id, vehicle_source="stock", stock_item_id=item.id, **fields),
    )


def _offer_content(db, offer) -> dict:
    return generate_offer_document(db, offer=offer, actor_id=ACTOR).content_definition


def _contract_content(db, contract) -> dict:
    return generate_contract_document(db, contract=contract, actor_id=ACTOR).content_definition


# --- 1, 8: which car -------------------------------------------------------------


def test_both_documents_say_which_stock_car_is_sold(db_session):
    dealership = _make_dealership(db_session)
    item = _used_car(db_session, dealership.id)
    offer = _offer_on(db_session, dealership, item)
    expected = {
        "Bezeichnung": "Seat Leon 1.5 eTSI",
        "VIN": item.vin,
        "Stammnummer": "123.456.789",
        "Erstinverkehrsetzung": "04.03.2021",
        "Kilometerstand": "45'000 km",
        "Aussenfarbe": "Nevada-Weiss",
        "Zustand": "Occasion",
    }

    assert _rows(_offer_content(db_session, offer), "Fahrzeug") == expected

    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    contract.gross_price = Decimal("20000.00")
    assert _rows(_contract_content(db_session, contract), "Fahrzeug") == expected


@pytest.mark.parametrize(
    ("language", "heading", "labels"),
    [
        (SwissLanguage.DE, "Fahrzeug", ["Bezeichnung", "VIN", "Stammnummer", "Erstinverkehrsetzung", "Kilometerstand", "Aussenfarbe", "Zustand"]),
        (SwissLanguage.FR, "Véhicule", ["Désignation", "VIN", "Numéro matricule", "1re mise en circulation", "Kilométrage", "Couleur extérieure", "État"]),
        (SwissLanguage.IT, "Veicolo", ["Denominazione", "VIN", "Numero di matricola", "1a immatricolazione", "Chilometraggio", "Colore esterno", "Condizione"]),
        (SwissLanguage.EN, "Vehicle", ["Description", "VIN", "Stammnummer", "First registration", "Mileage", "Exterior colour", "Condition"]),
    ],
)
def test_the_cars_facts_are_labelled_in_the_contacts_language(language, heading, labels):
    snapshot = {
        "condition": "demo", "vin": "V", "stammnummer": "123456789", "firstRegistrationDate": "2021-03-04",
        "odometerKm": 0, "exteriorColour": "Rot",
    }
    for deal, build in (
        (_bare_offer(vehicle_source="stock", vehicle_snapshot=snapshot), build_offer_content),
        (_bare_contract(vehicle_source="stock", vehicle_snapshot=snapshot), build_contract_content),
    ):
        block = next(b for b in build(deal, language=language, vat_rate=None).blocks if isinstance(b, KeyValueBlock))
        assert block.heading == heading
        assert [row.label for row in block.rows] == labels
        assert "0 km" in [row.value for row in block.rows]


def test_a_car_known_by_its_name_alone_prints_its_name_alone():
    content = build_offer_content(_bare_offer(), language=DE, vat_rate=None).model_dump(mode="json")

    assert _rows(content, "Fahrzeug") == {"Bezeichnung": "VW Golf GTI"}
    assert _blocks(content, "Ausstattung") == []


def test_a_stock_cars_options_print_until_the_seller_takes_one_off(db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id)  # new car, one option «LED-Scheinwerfer»
    offer = _offer_on(db_session, dealership, item)

    content = _offer_content(db_session, offer)
    assert len(_blocks(content, "Ausstattung")) == 1
    assert "LED-Scheinwerfer" in _paragraphs(content)

    row = db_session.scalars(
        select(SalesLineItem).where(
            SalesLineItem.offer_id == offer.id, SalesLineItem.kind == LineItemKind.FACTORY_OPTION
        )
    ).one()
    replace_line_items(
        db_session, deal=offer, actor_id=ACTOR,
        data=LineItemsReplaceRequest(factory_options=[LineItemFactoryOptionPatch(id=row.id, included=False)]),
    )
    content = _offer_content(db_session, offer)
    assert _blocks(content, "Ausstattung") == []
    assert "LED-Scheinwerfer" not in " ".join(_paragraphs(content))


def _configured_offer(db, dealership):
    configuration = _build_configuration(db, dealership.id)
    heat_pump = db.scalars(
        select(VehicleConfigurationOption).where(
            VehicleConfigurationOption.configuration_id == configuration.id,
            VehicleConfigurationOption.option_code == "HP1",
        )
    ).one()
    heat_pump.description_fr = "Pompe à chaleur"
    db.commit()
    contact = _contact(db, dealership.dealer_group_id)
    offer = create_offer(db, tenant_id=dealership.id, actor_id=ACTOR)
    offer = update_offer(
        db, offer=offer, group_id=dealership.dealer_group_id, actor_id=ACTOR,
        data=OfferUpdate(contact_id=contact.id, vehicle_source="manual", configuration_id=configuration.id),
    )
    return offer, configuration


def test_a_configured_cars_options_print_once_on_each_document(db_session):
    dealership = _make_dealership(db_session)
    offer, _ = _configured_offer(db_session, dealership)

    # The offer's price lines name them, so no second list; series equipment and an option not
    # chosen are on neither.
    content = _offer_content(db_session, offer)
    assert _rows(content, "Fahrzeug")["Aussenfarbe"] == "Kingsred Metallic"
    assert {"Wärmepumpe", "Panoramadach", "Grundpreis", "Listenpreis"} <= _price_lines(content).keys()
    assert _blocks(content, "Ausstattung") == []

    # The contract itemises no option in its price, so it lists them, in the contact's language.
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    contract.contact_language = "fr"
    content = _contract_content(db_session, contract)
    assert len(_blocks(content, "Équipement")) == 1
    assert "Pompe à chaleur · Panoramadach" in _paragraphs(content)


# --- the frozen facts, and when they move (ADR-NEW-1329) --------------------------


def _strip_facts(db, deal) -> None:
    """The snapshot as it was frozen before KAN-1329."""

    keys = {"vin", "stammnummer", "firstRegistrationDate", "odometerKm", "exteriorColour", "equipment"}
    deal.vehicle_snapshot = {k: v for k, v in deal.vehicle_snapshot.items() if k not in keys}
    db.commit()


def test_an_unsigned_deal_takes_the_cars_corrected_identity_but_keeps_its_frozen_mileage(db_session):
    dealership = _make_dealership(db_session)
    item = _used_car(db_session, dealership.id)
    offer = _offer_on(db_session, dealership, item)
    version = offer.version
    item.first_registration_date = dt.date(2021, 4, 5)
    item.odometer_km = 46000
    item.exterior_colour = None
    db_session.commit()

    rows = _rows(_offer_content(db_session, offer), "Fahrzeug")

    assert rows["Erstinverkehrsetzung"] == "05.04.2021"
    assert (rows["Kilometerstand"], rows["Aussenfarbe"]) == ("45'000 km", "Nevada-Weiss")  # ADR-115's to take over
    assert offer.version == version  # no edit: an open workspace's next save must not meet a 409


def test_a_value_once_frozen_is_never_emptied(db_session):
    dealership = _make_dealership(db_session)
    item = _used_car(db_session, dealership.id)
    offer = _offer_on(db_session, dealership, item)
    item.first_registration_date = None
    db_session.commit()

    assert _rows(_offer_content(db_session, offer), "Fahrzeug")["Erstinverkehrsetzung"] == "04.03.2021"


def test_a_snapshot_frozen_before_is_completed_unless_the_car_changed_since(db_session):
    dealership = _make_dealership(db_session)
    item = _used_car(db_session, dealership.id)
    offer = _offer_on(db_session, dealership, item)
    _strip_facts(db_session, offer)
    offer.vehicle_changed_at = dt.datetime.now(dt.UTC)  # «Fahrzeug im Lager geändert», not decided yet
    db_session.commit()

    rows = _rows(_offer_content(db_session, offer), "Fahrzeug")
    assert rows["VIN"] == item.vin
    assert "Kilometerstand" not in rows

    offer.vehicle_changed_at = None
    db_session.commit()
    assert _rows(_offer_content(db_session, offer), "Fahrzeug")["Kilometerstand"] == "45'000 km"


def test_a_newer_configuration_version_adds_no_option_the_price_does_not_cover(db_session):
    dealership = _make_dealership(db_session)
    offer, configuration = _configured_offer(db_session, dealership)
    _strip_facts(db_session, offer)
    configuration.version += 1
    configuration.vin = unique_vin()
    db_session.commit()

    _offer_content(db_session, offer)

    assert offer.vehicle_snapshot["vin"] == configuration.vin
    assert "equipment" not in offer.vehicle_snapshot


def test_a_deal_whose_configuration_is_gone_still_prints(db_session):
    dealership = _make_dealership(db_session)
    offer, _ = _configured_offer(db_session, dealership)
    _strip_facts(db_session, offer)
    offer.configuration_id = uuid.uuid4()
    db_session.commit()

    assert _rows(_offer_content(db_session, offer), "Fahrzeug") == {
        "Bezeichnung": offer.vehicle_label, "Zustand": "Neu",
    }


def test_a_contract_without_a_snapshot_gets_none(db_session):
    """The absent snapshot is how a contract priced without inputs is known."""

    dealership = _make_dealership(db_session)
    contract = _bare_contract(tenant_id=dealership.id)
    db_session.add(contract)
    db_session.commit()

    content = _contract_content(db_session, contract)

    assert contract.vehicle_snapshot is None
    assert _rows(content, "Fahrzeug") == {"Bezeichnung": "VW Golf GTI"}


@NEEDS_ITS_OWN_CONNECTION
def test_signing_takes_the_identity_and_a_signed_contract_never_moves(engine, db_session):
    dealership = _make_dealership(db_session)
    item = _used_car(db_session, dealership.id)
    offer = _offer_on(db_session, dealership, item)
    offer.manual_base_price = Decimal("20000.00")
    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    contract.base_price = contract.list_price = contract.gross_price = contract.payable = Decimal("20000.00")
    item.first_registration_date = dt.date(2021, 4, 5)
    db_session.commit()

    contract = confirm_contract(
        db_session, contract=contract, group_id=dealership.dealer_group_id, actor_id=ACTOR,
        session_factory=_session_factory(engine)
    )
    assert contract.vehicle_snapshot["firstRegistrationDate"] == "2021-04-05"

    db_session.get(StockItem, item.id).first_registration_date = dt.date(2022, 1, 1)
    db_session.commit()
    assert _rows(_contract_content(db_session, contract), "Fahrzeug")["Erstinverkehrsetzung"] == "05.04.2021"


# --- where the facts come from ----------------------------------------------------


def test_the_record_names_the_car_and_never_lends_its_mileage(db_session):
    """The record is shared master data: another garage's reading is not this car's mileage."""

    dealership = _make_dealership(db_session)
    record = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    record.stammnummer = "987654321"
    configuration = _build_configuration(db_session, dealership.id)
    configuration.vin, configuration.stammnummer = unique_vin(), "111222333"
    configuration.mileage_km = 12
    db_session.commit()

    facts = document_car_facts(
        db_session, tenant_id=dealership.id, configuration_id=configuration.id, vehicle_id=record.id
    )
    assert (facts.vin, facts.stammnummer, facts.odometer_km) == (record.vin, "987654321", 12)
    assert [entry.label for entry in facts.equipment] == ["Wärmepumpe", "Panoramadach"]

    alone = document_car_facts(db_session, tenant_id=dealership.id, configuration_id=None, vehicle_id=record.id)
    assert (alone.odometer_km, alone.exterior_colour, alone.equipment) == (None, None, ())


def test_another_betriebs_configuration_and_stock_item_give_nothing(db_session):
    ours, theirs = _make_dealership(db_session), _make_dealership(db_session)
    configuration = _build_configuration(db_session, theirs.id)
    item = _used_car(db_session, theirs.id)

    facts = document_car_facts(
        db_session, tenant_id=ours.id, configuration_id=configuration.id, vehicle_id=None
    )
    assert (facts.exterior_colour, facts.equipment) == (None, ())
    with pytest.raises(NotFoundError):
        get_stock_item_document_facts(db_session, tenant_id=ours.id, stock_item_id=item.id)


def test_a_stock_car_adds_its_configurations_options_once(db_session):
    dealership = _make_dealership(db_session)
    item = _stock_item(db_session, dealership.id)  # LED
    configuration: VehicleConfiguration = _build_configuration(db_session, dealership.id)  # HP1, PD2
    db_session.add(
        VehicleConfigurationOption(
            tenant_id=dealership.id, configuration_id=configuration.id, description="LED-Scheinwerfer Matrix", description_fr="Phares LED",
            option_code="LED", price=Decimal("800.00"), sequence=99,
        )
    )
    item.configuration_id = configuration.id
    db_session.commit()
    db_session.expire_all()  # the configuration was loaded before the option was added

    facts = get_stock_item_document_facts(db_session, tenant_id=dealership.id, stock_item_id=item.id)

    assert [entry.code for entry in facts.equipment] == ["LED", "HP1", "PD2"]
    assert facts.equipment[0].labels["fr"] == "Phares LED"


# --- 2: the day --------------------------------------------------------------------


def test_the_day_is_the_swiss_one_written_the_swiss_way(monkeypatch):
    monkeypatch.setattr(
        document_service, "today_in_session_zone", lambda: (dt.date(2026, 12, 22), relative_dates.today_in_session_zone()[1])
    )
    for content in (
        build_offer_content(_bare_offer(), language=DE, vat_rate=None),
        build_contract_content(_bare_contract(), language=DE, vat_rate=None),
    ):
        assert [(row.label, row.value) for row in content.metadata] == [("Datum", "22.12.2026")]


# --- 3: the buyer's address -----------------------------------------------------------


def test_both_documents_name_the_buyer_at_his_domicile(db_session):
    dealership = _make_dealership(db_session)
    offer = _offer_on(db_session, dealership, _used_car(db_session, dealership.id))
    address = db_session.scalars(select(ContactAddress).where(ContactAddress.contact_id == offer.contact_id)).one()
    address.address_line2 = "c/o Meier"
    db_session.commit()
    expected = [offer.contact_label, "c/o Meier", "Bahnhofstrasse 1", "8001 Zürich"]

    assert _offer_content(db_session, offer)["addressee"]["lines"] == expected

    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    contract.gross_price = Decimal("20000.00")
    assert _contract_content(db_session, contract)["addressee"]["lines"] == expected


@pytest.mark.parametrize(
    ("language", "country"), [("de", "Deutschland"), ("fr", "Allemagne"), ("it", "Germania"), ("en", "Germany")]
)
def test_a_buyer_abroad_has_his_country_in_his_language(db_session, language, country):
    from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue

    if db_session.scalar(select(ReferenceList).where(ReferenceList.list_code == "country")) is None:
        countries = ReferenceList(list_code="country")
        db_session.add(countries)
        db_session.flush()
        db_session.add(ReferenceValue(
            list_id=countries.id, value_code="DE", label_de="Deutschland", label_fr="Allemagne",
            label_it="Germania", label_en="Germany",
        ))
    dealership = _make_dealership(db_session)
    offer = _offer_on(db_session, dealership, _used_car(db_session, dealership.id))
    address = db_session.scalars(select(ContactAddress).where(ContactAddress.contact_id == offer.contact_id)).one()
    address.address_country, address.address_postal_code, address.address_locality = "DE", "79098", "Freiburg"
    offer.contact_language = language
    db_session.commit()

    assert _offer_content(db_session, offer)["addressee"]["lines"][-2:] == ["79098 Freiburg", country]


def test_an_offer_without_a_usable_domicile_names_the_buyer_alone(db_session):
    dealership = _make_dealership(db_session)
    offer = _offer_on(db_session, dealership, _used_car(db_session, dealership.id))
    address = db_session.scalars(select(ContactAddress).where(ContactAddress.contact_id == offer.contact_id)).one()
    address.do_not_use = True
    db_session.commit()

    assert _offer_content(db_session, offer)["addressee"]["lines"] == [offer.contact_label]


def test_a_billing_address_is_no_domicile_and_another_groups_contact_is_404(db_session):
    ours, theirs = _make_dealership(db_session), _make_dealership(db_session)
    contact = _contact(db_session, ours.dealer_group_id)
    address = db_session.scalars(select(ContactAddress).where(ContactAddress.contact_id == contact.id)).one()
    address.address_type = "billing"
    db_session.commit()

    assert domicile_address(db_session, group_id=ours.dealer_group_id, contact_id=contact.id) is None
    with pytest.raises(NotFoundError):
        domicile_address(db_session, group_id=theirs.dealer_group_id, contact_id=contact.id)


# --- 4: the trade-in, 5: leasing -------------------------------------------------------

_TRADE_IN = {
    "trade_in_label": "Skoda Octavia", "trade_in_vin": "TMBJG7NE0L0123456", "trade_in_value": Decimal("9500.00"),
}


@pytest.mark.parametrize(
    ("language", "heading", "labels"),
    [
        (SwissLanguage.DE, "Eintauschfahrzeug", ["Bezeichnung", "VIN", "Eintauschwert"]),
        (SwissLanguage.FR, "Véhicule de reprise", ["Désignation", "VIN", "Valeur de reprise"]),
        (SwissLanguage.IT, "Veicolo permutato", ["Denominazione", "VIN", "Valore di permuta"]),
        (SwissLanguage.EN, "Trade-in vehicle", ["Description", "VIN", "Trade-in value"]),
    ],
)
def test_both_documents_print_the_trade_in_car(language, heading, labels):
    for content in (
        build_offer_content(_bare_offer(**_TRADE_IN), language=language, vat_rate=None),
        build_contract_content(_bare_contract(**_TRADE_IN), language=language, vat_rate=None),
    ):
        rows = _rows(content.model_dump(mode="json"), heading)
        assert rows == dict(zip(labels, ["Skoda Octavia", "TMBJG7NE0L0123456", "CHF 9'500.00"], strict=True))
        assert "777777" not in content.model_dump_json()  # the purchase price stays the seller's


def test_a_deal_without_a_trade_in_prints_no_trade_in_block():
    for content in (
        build_offer_content(_bare_offer(), language=DE, vat_rate=None),
        build_contract_content(_bare_contract(), language=DE, vat_rate=None),
    ):
        assert _blocks(content.model_dump(mode="json"), "Eintauschfahrzeug") == []


def test_the_offer_prints_the_leasing_figures_its_contract_prints():
    figures = {
        "leasing_down_payment": Decimal("5000.00"), "leasing_term_months": 48, "leasing_km_per_year": 15000,
    }
    offer = build_offer_content(_bare_offer(**figures), language=DE, vat_rate=None).model_dump(mode="json")
    contract = build_contract_content(
        _bare_contract(financing=FinancingKind.LEASING, **figures), language=DE, vat_rate=None
    ).model_dump(mode="json")

    assert _blocks(offer, "Leasing") == _blocks(contract, "Leasing")
    assert _rows(offer, "Leasing") == {
        "Anzahlung": "CHF 5'000.00", "Laufzeit": "48 Monate", "Kilometer pro Jahr": "15'000 km",
    }


def test_an_offer_without_a_term_is_no_leasing_offer():
    """A term makes the deal leasing (ADR-330), on paper as in the contract it becomes."""

    offer = build_offer_content(_bare_offer(leasing_km_per_year=15000), language=DE, vat_rate=None)
    assert _blocks(offer.model_dump(mode="json"), "Leasing") == []


# --- 6: one price, 7: accessories --------------------------------------------------------


def test_a_car_with_one_price_prints_one_price_line():
    for content in (
        build_offer_content(_bare_offer(options_total=Decimal(0)), language=DE, vat_rate=None),
        build_contract_content(_bare_contract(), language=DE, vat_rate=None),
    ):
        lines = _price_lines(content.model_dump(mode="json"))
        assert lines["Fahrzeugpreis"] == Decimal("38000.00")
        assert not {"Grundpreis", "Listenpreis"} & lines.keys()


def test_a_car_priced_with_options_keeps_base_options_and_list():
    offer = _bare_offer(options_total=Decimal("800.00"), list_price=Decimal("38800.00"))
    lines = _price_lines(build_offer_content(offer, language=DE, vat_rate=None).model_dump(mode="json"))

    assert (lines["Grundpreis"], lines["Optionen total"], lines["Listenpreis"]) == (38000, 800, 38800)
    assert "Fahrzeugpreis" not in lines


def _accessory(code, label, price, **more):
    return LineItemAccessoryInput(code=code, label=label, unit_price=Decimal(price), **more)


def test_each_accessory_prints_by_its_name_on_both_documents(db_session):
    dealership = _make_dealership(db_session)
    offer = _offer_on(db_session, dealership, _stock_item(db_session, dealership.id))
    replace_line_items(
        db_session, deal=offer, actor_id=ACTOR,
        data=LineItemsReplaceRequest(accessories=[
            _accessory("W", "Winterräder 18 Zoll", "1200.00", discount_type="amount", discount_value=Decimal("200.00")),
            _accessory("M", "Fussmatten", "45.00", quantity=2),
        ]),
    )

    lines = _price_lines(_offer_content(db_session, offer))
    named = {"Winterräder 18 Zoll": Decimal("1000.00"), "2 × Fussmatten": Decimal("90.00"), "Zubehör total": Decimal("1090.00")}
    assert {label: lines.get(label) for label in named} == named
    assert offer.accessories_total == Decimal("1090.00")
    assert "Zubehör" not in lines

    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=ACTOR)
    lines = _price_lines(_contract_content(db_session, contract))
    assert {label: lines.get(label) for label in named} == named


def test_one_accessory_needs_no_total_and_a_sum_without_lines_keeps_its_word():
    offer = _bare_offer(accessories_total=Decimal("90.00"))
    content = build_offer_content(
        offer, language=DE, vat_rate=None, accessory_lines=[("Fussmatten", Decimal("90.00"))]
    )
    (block,) = (b for b in content.blocks if isinstance(b, LineItemsBlock))
    labels = [line.label for line in block.lines]
    assert "Fussmatten" in labels and not {"Zubehör", "Zubehör total"} & set(labels)

    lines = _price_lines(build_offer_content(offer, language=DE, vat_rate=None).model_dump(mode="json"))
    assert lines["Zubehör"] == Decimal("90.00")


def test_the_equipment_text_is_a_paragraph_that_wraps():
    content = build_offer_content(_bare_offer(), language=DE, vat_rate=None, equipment=["A", "B"])
    assert [b.text for b in content.blocks if isinstance(b, ParagraphBlock)] == ["A · B"]
