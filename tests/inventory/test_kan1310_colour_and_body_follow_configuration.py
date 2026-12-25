"""KAN-1310 (ADR-NEW-1310): the colour and body of a configuration are the
colour and body of the stock car — in the list's columns and in the
publication check.

S-000006 on staging: configured «Delfingrau», body «Limousine», yet the stock
item's own `exterior_colour` and `body_style` stayed empty, so the columns
showed «—» and the publication check said «Keine Farbe hinterlegt». Every door
a configured car comes through is covered (the intake, «Konfiguration
zuordnen», a contract's confirmation), and every way it then follows an edit
(the consumer of `configuration.updated`, the nightly refresh). On Postgres."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit_model import AuditEvent
from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.core.outbox_transport import InProcessTransport
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.models.website_listing import StockItemWebsiteListing
from app.inventory.public import refresh_configuration_labels
from app.inventory.schemas.stock_item import StockItemCreate, StockItemUpdate
from app.inventory.services.listing_conditions import listing_checks
from app.inventory.services.listing_suggestion import listing_variables
from app.inventory.services.pipeline import handle_sales_contract_confirmed
from app.inventory.services.publishing import add_media, publish
from app.inventory.services.stock_item import create_stock_item, update_stock_item
from app.inventory.services.website_listing import list_on_website, public_snapshot
from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.schemas.configuration import ConfigurationUpdate
from app.vehicle.services import configuration as configuration_service
from app.worker import register_handlers
from tests.configuration_test_support import stock_configuration_id
from tests.inventory.test_inventory_configuration_intake import _attach, _hand_typed_item, _headers
from tests.website_listing_support import website_ready_dealership

COLOUR = "Delfingrau"
_COMMERCIAL = "inventory.stock_item.commercial_changed"
_LISTING = "inventory.stock_item.listing_changed"


def _seed_body_styles(db: Session) -> None:
    """The body list with labels that differ from their codes, one language from the next."""

    ref_list = ReferenceList(list_code="body_style")
    db.add(ref_list)
    db.flush()
    for code, de, fr, it, en in (
        ("sedan", "Limousine", "Berline", "Berlina", "Sedan"),
        ("estate", "Kombi", "Break", "Station wagon", "Estate"),
    ):
        db.add(
            ReferenceValue(
                list_id=ref_list.id, value_code=code, label_de=de, label_fr=fr, label_it=it, label_en=en, active=True
            )
        )
    db.commit()


def _configuration(db: Session, tenant_id: uuid.UUID, *, colour: str | None = COLOUR, body: str | None = "sedan"):
    """A configuration in this Betrieb, saved as the configurator saves it."""

    if db.scalar(select(ReferenceList.id).where(ReferenceList.list_code == "body_style")) is None:
        _seed_body_styles(db)
    config = db.get(VehicleConfiguration, uuid.UUID(stock_configuration_id(db, _headers(tenant_id))))
    config.exterior_colour, config.body_style = colour, body
    db.commit()
    return config


def _edit(db: Session, config: VehicleConfiguration, **changes) -> OutboxMessage:
    """«Konfiguration bearbeiten»: the fact its save states."""

    configuration_service.update_configuration(
        db,
        configuration=db.get(VehicleConfiguration, config.id),
        actor_id=uuid.uuid4(),
        data=ConfigurationUpdate(**changes),
    )
    message = db.scalars(
        select(OutboxMessage)
        .where(OutboxMessage.event_type == "configuration.updated", OutboxMessage.aggregate_id == config.id)
        .order_by(OutboxMessage.created_at.desc(), OutboxMessage.id.desc())
    ).first()
    assert message is not None
    return message


def _stocked(db: Session, tenant_id: uuid.UUID, config: VehicleConfiguration) -> StockItem:
    return create_stock_item(
        db, tenant_id=tenant_id, actor_id=uuid.uuid4(),
        data=StockItemCreate(condition=StockItemCondition.USED, configuration_id=config.id, vehicle_label="-"),
    )


def _row(db: Session, item_id) -> StockItem:
    db.expire_all()
    row = db.get(StockItem, uuid.UUID(str(item_id)))
    assert row is not None
    return row


def _facts(item: StockItem) -> tuple[str | None, str | None]:
    return item.exterior_colour, item.body_style


def _deliver(engine, *messages: OutboxMessage) -> None:
    """The worker's own registrations, each message delivered as given."""

    transport = InProcessTransport(sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    register_handlers(transport)
    for message in messages:
        transport.deliver(message)


def _stated(db: Session, item: StockItem, event_type: str) -> list[dict]:
    return [
        m.payload
        for m in db.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.event_type == event_type, OutboxMessage.aggregate_id == item.id)
            .order_by(OutboxMessage.created_at, OutboxMessage.id)
        )
    ]


def _published(db: Session, tenant_id: uuid.UUID, config: VehicleConfiguration) -> StockItem:
    item = _stocked(db, tenant_id, config)
    item = update_stock_item(
        db, item=item, actor_id=uuid.uuid4(),
        data=StockItemUpdate(
            effective_price=Decimal("28900.00"), odometer_km=18000, first_registration_date=dt.date(2023, 5, 1)
        ),
    )
    add_media(db, item=item, url="https://example.com/a.jpg", actor_id=None)
    publish(db, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())
    return item


# --- the exit criterion: the list's columns and the publication check ---------------------


def test_a_car_taken_in_shows_its_configurations_colour_and_body_and_meets_both_checks(client, db_session):
    tenant_id = uuid.uuid4()
    headers = _headers(tenant_id)
    config = _configuration(db_session, tenant_id)

    created = client.post(
        "/v1/inventory/stock-items", json={"condition": "used", "configurationId": str(config.id)}, headers=headers
    )

    assert created.status_code == 201, created.text
    assert (created.json()["exteriorColour"], created.json()["bodyStyle"]) == (COLOUR, "sedan")
    [listed] = client.get("/v1/inventory/stock-items", headers=headers).json()["items"]
    assert (listed["exteriorColour"], listed["bodyStyle"]) == (COLOUR, "sedan")
    met = {check.field: check.met for check in listing_checks(db_session, _row(db_session, created.json()["id"]))}
    assert (met["Aussenfarbe"], met["Aufbau"]) == (True, True)
    read = client.get(f"/v1/inventory/stock-items/{created.json()['id']}/publishing/autoscout24", headers=headers)
    assert read.status_code == 200, read.text
    blocking = {condition["field"] for condition in read.json()["blockingConditions"]}
    assert "Bilder" in blocking  # the read answers; only what is really missing is named
    assert not blocking & {"Aussenfarbe", "Aufbau"}


def test_the_list_filters_and_sorts_by_the_two(client, db_session):
    tenant_id = uuid.uuid4()
    headers = _headers(tenant_id)
    grey = _stocked(db_session, tenant_id, _configuration(db_session, tenant_id))
    red = _stocked(db_session, tenant_id, _configuration(db_session, tenant_id, colour="Tornadorot", body="estate"))

    def ids(**params) -> list[str]:
        response = client.get("/v1/inventory/stock-items", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return [row["id"] for row in response.json()["items"]]

    assert ids(filter="bodyStyle:equals:estate") == [str(red.id)]
    assert ids(filter="exteriorColour:contains:delfin") == [str(grey.id)]
    assert ids(sort="bodyStyle:asc") == [str(red.id), str(grey.id)]
    # A code is ticked, never searched by its text.
    refused = client.get("/v1/inventory/stock-items", params={"filter": "bodyStyle:contains:Limo"}, headers=headers)
    assert refused.status_code == 422, refused.text


def test_attaching_a_configuration_gives_the_car_its_colour_and_body_and_audits_what_it_replaces(client, db_session):
    tenant_id = uuid.uuid4()
    headers = _headers(tenant_id)
    item = _hand_typed_item(db_session, tenant_id)
    item = update_stock_item(db_session, item=item, data=StockItemUpdate(exterior_colour="grau"), actor_id=None)
    config = _configuration(db_session, tenant_id)

    linked = _attach(client, item, str(config.id), headers)

    assert linked.status_code == 200, linked.text
    assert (linked.json()["exteriorColour"], linked.json()["bodyStyle"]) == (COLOUR, "sedan")
    assert _stated(db_session, item, _COMMERCIAL)[-1]["changedFields"] == ["exteriorColour", "configurationLabel"]
    [audit] = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == item.id, AuditEvent.action == "configuration_attached")
    )
    assert (audit.before["exteriorColour"], audit.after["exteriorColour"]) == ("grau", COLOUR)
    assert "bodyStyle" not in audit.before  # nothing the car said of its body was lost


@pytest.mark.parametrize(("block", "ref"), [("manualConfiguration", "manual"), ("tradeIn", "trade_in")])
def test_a_contracts_pipeline_car_takes_them_too(db_session, block, ref):
    tenant_id = uuid.uuid4()
    config = _configuration(db_session, tenant_id)
    contract_id = uuid.uuid4()

    handle_sales_contract_confirmed(
        db_session, tenant_id=tenant_id,
        payload={
            "contractId": str(contract_id),
            "vehicleSource": "manual",
            block: {"vehicleLabel": "Škoda Octavia Combi", "condition": "used", "configurationId": str(config.id)},
        },
    )
    db_session.commit()

    item = db_session.scalars(select(StockItem).where(StockItem.pipeline_ref == f"contract:{contract_id}:{ref}")).one()
    assert _facts(item) == (COLOUR, "sedan")


def test_a_colour_longer_than_stocks_column_is_cut_as_the_label_is(db_session):
    tenant_id = uuid.uuid4()
    item = _stocked(db_session, tenant_id, _configuration(db_session, tenant_id, colour="x" * 120))
    assert item.exterior_colour == "x" * 100
    assert refresh_configuration_labels(db_session) == 0  # and the cut copy counts as current


# --- it follows an edit -------------------------------------------------------------------


def test_an_edited_configuration_recolours_the_car_once(engine, db_session):
    tenant_id = uuid.uuid4()
    config = _configuration(db_session, tenant_id)
    item = _stocked(db_session, tenant_id, config)
    version = item.version

    message = _edit(db_session, config, exterior_colour="Tornadorot", body_style="estate", variant_name="RS")
    _deliver(engine, message, message)

    row = _row(db_session, item.id)
    assert _facts(row) == ("Tornadorot", "estate")
    assert row.vehicle_label == row.configuration_label == "Škoda Octavia RS"
    assert row.version == version  # a copy no client writes: an open detail's next save is not refused
    assert [p["changedFields"] for p in _stated(db_session, row, _COMMERCIAL)] == [
        ["exteriorColour", "configurationLabel"]
    ]


def test_messages_out_of_order_end_on_the_newest_values(engine, db_session):
    tenant_id = uuid.uuid4()
    config = _configuration(db_session, tenant_id)
    item = _stocked(db_session, tenant_id, config)
    first = _edit(db_session, config, exterior_colour="Tornadorot")
    second = _edit(db_session, config, exterior_colour="Mondsteingrau")
    assert first.id != second.id

    _deliver(engine, second, first)

    assert _row(db_session, item.id).exterior_colour == "Mondsteingrau"


def test_a_configuration_no_stock_car_holds_and_another_betriebs_change_nothing(engine, db_session):
    tenant_id, other = uuid.uuid4(), uuid.uuid4()
    item = _stocked(db_session, tenant_id, _configuration(db_session, tenant_id))
    free = _configuration(db_session, tenant_id)
    foreign = _configuration(db_session, other)
    row = _row(db_session, item.id)
    row.configuration_id = foreign.id  # a dangling cross-Betrieb reference, which reconciliation reports
    db_session.commit()

    _deliver(
        engine,
        _edit(db_session, free, exterior_colour="Tornadorot"),
        _edit(db_session, foreign, exterior_colour="Gelb"),
    )

    assert _facts(_row(db_session, item.id)) == (COLOUR, "sedan")
    assert _stated(db_session, item, _COMMERCIAL) == []


def test_a_published_cars_feed_and_website_learn_a_new_body(engine, db_session):
    """The body is no commercial field (ADR-115's list): the feed is told by
    the listing's own fact, the website by its snapshot."""

    dealership = website_ready_dealership(db_session)
    config = _configuration(db_session, dealership.id)
    item = _published(db_session, dealership.id, config)
    list_on_website(db_session, item=item, actor_id=uuid.uuid4())
    revision = select(StockItemWebsiteListing.revision).where(StockItemWebsiteListing.stock_item_id == item.id)
    before = db_session.scalar(revision)
    commercial, listing = _stated(db_session, item, _COMMERCIAL), _stated(db_session, item, _LISTING)

    _deliver(engine, _edit(db_session, config, body_style="estate"))

    row = _row(db_session, item.id)
    assert _stated(db_session, row, _COMMERCIAL) == commercial
    assert [p["channel"] for p in _stated(db_session, row, _LISTING)[len(listing) :]] == ["autoscout24"]
    assert public_snapshot(db_session, row)["bodyStyle"] == "estate"
    assert db_session.scalar(revision) == before + 1


def test_a_new_colour_reaches_the_feed_once_through_the_commercial_fact(engine, db_session):
    tenant_id = uuid.uuid4()
    config = _configuration(db_session, tenant_id)
    item = _published(db_session, tenant_id, config)
    commercial, listing = _stated(db_session, item, _COMMERCIAL), _stated(db_session, item, _LISTING)

    _deliver(engine, _edit(db_session, config, exterior_colour="Tornadorot"))

    stated = _stated(db_session, item, _COMMERCIAL)[len(commercial) :]
    assert [p["changedFields"] for p in stated] == [["exteriorColour"]]
    assert _stated(db_session, item, _LISTING) == listing


# --- the cars stocked before, and the nightly backstop --------------------------------------


def _stocked_before_kan1310(db: Session, tenant_id: uuid.UUID, config: VehicleConfiguration) -> StockItem:
    item = _stocked(db, tenant_id, config)
    item.exterior_colour = item.body_style = None
    db.commit()
    return item


def test_the_nightly_refresh_fills_the_cars_stocked_before_and_tells_no_offer(db_session):
    """S-000006: only Stock's copy was empty, the car did not change — an
    open offer must not read «Fahrzeug im Lager geändert»."""

    tenant_id = uuid.uuid4()
    item = _stocked_before_kan1310(db_session, tenant_id, _configuration(db_session, tenant_id))

    assert refresh_configuration_labels(db_session) == 1

    assert _facts(_row(db_session, item.id)) == (COLOUR, "sedan")
    assert _stated(db_session, item, _COMMERCIAL) == []
    assert refresh_configuration_labels(db_session) == 0


def test_the_nightly_refresh_states_a_colour_that_changed(db_session):
    tenant_id = uuid.uuid4()
    config = _configuration(db_session, tenant_id)
    item = _stocked(db_session, tenant_id, config)
    _edit(db_session, config, exterior_colour="Tornadorot")  # its event never arrived

    assert refresh_configuration_labels(db_session) == 1

    assert _row(db_session, item.id).exterior_colour == "Tornadorot"
    assert [p["changedFields"] for p in _stated(db_session, item, _COMMERCIAL)] == [["exteriorColour"]]


def test_a_published_car_filled_by_the_nightly_refresh_sends_its_feed(db_session):
    tenant_id = uuid.uuid4()
    item = _published(db_session, tenant_id, _configuration(db_session, tenant_id))
    item = _row(db_session, item.id)
    item.exterior_colour = None
    db_session.commit()
    commercial, listing = _stated(db_session, item, _COMMERCIAL), _stated(db_session, item, _LISTING)

    assert refresh_configuration_labels(db_session) == 1

    assert _stated(db_session, item, _COMMERCIAL) == commercial
    assert len(_stated(db_session, item, _LISTING)) == len(listing) + 1


# --- whose value it is --------------------------------------------------------------------


@pytest.mark.parametrize("empty", [None, "  "])
def test_a_configuration_naming_neither_leaves_stocks_own_text_editable(client, engine, db_session, empty):
    tenant_id = uuid.uuid4()
    config = _configuration(db_session, tenant_id, colour=empty, body=None)
    item = _stocked(db_session, tenant_id, config)
    assert _facts(item) == (None, None)

    own = client.patch(
        f"/v1/inventory/stock-items/{item.id}", json={"exteriorColour": "Weiss", "bodyStyle": "Kombi"},
        headers={**_headers(tenant_id), "If-Match": str(item.version)},
    )
    assert own.status_code == 200, own.text
    _deliver(engine, _edit(db_session, config, mileage_km=12))
    assert refresh_configuration_labels(db_session) == 0
    assert _facts(_row(db_session, item.id)) == ("Weiss", "Kombi")

    # …until the configuration names one: then the car's is the configuration's.
    _deliver(engine, _edit(db_session, config, exterior_colour="Tornadorot"))
    assert _facts(_row(db_session, item.id)) == ("Tornadorot", "Kombi")


@pytest.mark.parametrize(
    ("field", "other", "same", "reason"),
    [
        ("exteriorColour", "Rot", COLOUR, "exterior_colour_follows_configuration"),
        ("exteriorColour", None, COLOUR, "exterior_colour_follows_configuration"),
        ("bodyStyle", "estate", "sedan", "body_style_follows_configuration"),
    ],
)
def test_a_patch_may_not_set_another_colour_or_body_on_a_configured_car(client, db_session, field, other, same, reason):
    tenant_id = uuid.uuid4()
    headers = _headers(tenant_id)
    item = _stocked(db_session, tenant_id, _configuration(db_session, tenant_id))

    def patch(value):
        return client.patch(
            f"/v1/inventory/stock-items/{item.id}", json={field: value, "odometerKm": 12},
            headers={**headers, "If-Match": str(item.version)},
        )

    refused = patch(other)
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["details"] == {"reason": reason, "field": field}
    assert _facts(_row(db_session, item.id)) == (COLOUR, "sedan")

    assert patch(same).status_code == 200  # resent unchanged beside another field


def test_a_patch_may_send_the_configurations_current_colour_a_stale_copy_trails(client, db_session):
    tenant_id = uuid.uuid4()
    config = _configuration(db_session, tenant_id)
    item = _stocked(db_session, tenant_id, config)
    _edit(db_session, config, exterior_colour="Tornadorot")  # not delivered yet

    response = client.patch(
        f"/v1/inventory/stock-items/{item.id}", json={"exteriorColour": "Tornadorot"},
        headers={**_headers(tenant_id), "If-Match": str(item.version)},
    )

    assert response.status_code == 200, response.text
    assert response.json()["exteriorColour"] == "Tornadorot"


# --- where the code becomes a word ----------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "word"),
    [
        (SwissLanguage.DE, "Limousine"),
        (SwissLanguage.FR, "Berline"),
        (SwissLanguage.IT, "Berlina"),
        (SwissLanguage.EN, "Sedan"),
    ],
)
def test_the_suggested_text_is_given_the_bodys_word_in_the_prompts_language(db_session, language, word):
    tenant_id = uuid.uuid4()
    item = _stocked(db_session, tenant_id, _configuration(db_session, tenant_id))

    assert listing_variables(db_session, item, language)["vehicle.body_style"] == word

    item.body_style = "Kastenwagen lang"  # a car without a configuration: its own text
    assert listing_variables(db_session, item, language)["vehicle.body_style"] == "Kastenwagen lang"
    item.body_style = None
    assert listing_variables(db_session, item, language)["vehicle.body_style"] is None
