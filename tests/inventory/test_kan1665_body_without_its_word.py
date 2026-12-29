"""KAN-1665: a body code a platform admin adds to the `body_style` list at run time has no AutoScout24 word
(`_AUFBAU_BY_BODY_STYLE`), and the feed would carry it as its raw code. Stock holds such a car back on the
AutoScout24 channel: its «Aufbau» check is not met, with the code `body_style_not_worded`, so publishing is
refused by that blocking condition. A body the file words is met, and so is a body typed by hand (no code of
the list: it goes as typed). The website words nothing, so its checks are unchanged."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from app.inventory.models.stock_item import StockItemCondition
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.schemas.stock_item import StockItemUpdate
from app.inventory.services.listing_conditions import compute_blocking_conditions
from app.inventory.services.listing_identity import (
    BODY_STYLE_NOT_WORDED,
    marketplace_blocking_conditions,
    marketplace_listing_checks,
)
from app.inventory.services.publishing import add_media
from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
from tests.inventory.test_kan1265_listing_checks import _car_in_stock

_AS24 = MarketplaceChannel.AUTOSCOUT24


def _body_list(db_session, *codes: str) -> None:
    body = ReferenceList(list_code="body_style")
    db_session.add(body)
    db_session.flush()
    for code in codes:
        db_session.add(ReferenceValue(
            list_id=body.id, value_code=code, label_de=code.title(), label_fr=code, label_it=code, label_en=code,
        ))
    db_session.commit()


def _ready_car(db_session, body_style: str):
    item = _car_in_stock(
        db_session, uuid.uuid4(), condition=StockItemCondition.USED,
        update=StockItemUpdate(
            effective_price=Decimal("19900.00"), exterior_colour="Blau", odometer_km=42000,
            first_registration_date=dt.date(2021, 3, 1),
        ),
    )
    add_media(db_session, item=item, url="https://example.com/photo1.jpg", actor_id=None)
    item.body_style = body_style  # what the configuration or the list's new code would name
    db_session.commit()
    return item


def _aufbau(db_session, item):
    [check] = [c for c in marketplace_listing_checks(db_session, item, _AS24) if c.field == "Aufbau"]
    return check


def test_a_listed_body_code_without_its_word_holds_the_car_back_on_autoscout24(db_session):
    _body_list(db_session, "sedan", "estate", "roadster")
    item = _ready_car(db_session, "roadster")

    check = _aufbau(db_session, item)
    assert (check.met, check.code) == (False, BODY_STYLE_NOT_WORDED)
    [condition] = marketplace_blocking_conditions(db_session, item, _AS24)
    assert (condition.field, condition.code) == ("Aufbau", BODY_STYLE_NOT_WORDED)
    # One «Aufbau» check, so the car page draws one chip.
    assert [c.field for c in marketplace_listing_checks(db_session, item, _AS24)].count("Aufbau") == 1
    # Any listing's checks (the website's ground) word no body: not held back there.
    assert compute_blocking_conditions(db_session, item) == []


def test_a_body_code_the_file_words_is_met(db_session):
    _body_list(db_session, "sedan", "estate", "roadster")
    item = _ready_car(db_session, "estate")

    assert _aufbau(db_session, item).met
    assert marketplace_blocking_conditions(db_session, item, _AS24) == []


def test_a_body_typed_by_hand_goes_as_typed(db_session):
    _body_list(db_session, "sedan", "estate", "roadster")
    item = _ready_car(db_session, "Roadster mit Hardtop")

    check = _aufbau(db_session, item)
    assert (check.met, check.code) == (True, None)
