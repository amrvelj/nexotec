"""KAN-927 PR-2 (PRD-Stock FR-I-16) — the stock car's valuations tab:
`GET /v1/inventory/stock-items/{id}/valuations` lists every valuation of the
car, newest first, read through `valuation.public`, with date, actor, source
and final figure; the current (newest) one carries its delta against the
previous one in CHF and %. Before, Stock showed only its one pointer.
On Postgres.
"""

import datetime as dt
import uuid
from decimal import Decimal

from app.core.auth import AccessRole, create_access_token
from app.valuation.models.valuation import ValuationSource
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation
from tests.identapi_support import make_user
from tests.sales.test_sales_offer_refinements import _make_dealership, _stock_item
from tests.token_support import dealer_group_of


def _headers(tenant_id: uuid.UUID, role: AccessRole = AccessRole.SALES) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({role}),
    )
    return {"Authorization": f"Bearer {token}"}


def _valuation(db_session, tenant_id, *, vin, figure, days_ago, actor_id=None, is_draft=False):
    row = create_valuation(
        db_session,
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        data=ValuationCreate(
            vin=vin, vehicle_make="VW", vehicle_model="Golf", vehicle_trim="GTI",
            source=ValuationSource.MANUAL, final_offer=Decimal(figure), is_draft=is_draft,
        ),
        actor_id=actor_id or uuid.uuid4(),
    )
    # The order is the creation time; set it so the test does not race the clock.
    row.created_at = dt.datetime.now(dt.UTC) - dt.timedelta(days=days_ago)
    db_session.commit()
    return row


def _list(client, item_id, headers):
    response = client.get(f"/v1/inventory/stock-items/{item_id}/valuations", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_lists_the_cars_valuations_newest_first_with_the_delta(client, db_session):
    dealership = _make_dealership(db_session)
    car = _stock_item(db_session, dealership.id)
    seller = make_user(db_session, tenant_id=dealership.id, first_name="Ada", last_name="Tester")
    oldest = _valuation(db_session, dealership.id, vin=car.vin, figure="21000.00", days_ago=90)
    previous = _valuation(db_session, dealership.id, vin=car.vin, figure="20000.00", days_ago=30)
    # A VIN typed in lower case with spaces is the same car (compared normalised).
    current = _valuation(
        db_session, dealership.id, vin=car.vin.lower(), figure="18500.00", days_ago=1, actor_id=seller.id
    )
    _valuation(db_session, dealership.id, vin="WVWZZZ1KZAW999999", figure="9000.00", days_ago=2)

    body = _list(client, car.id, _headers(dealership.id))

    assert [row["valuationId"] for row in body["items"]] == [str(current.id), str(previous.id), str(oldest.id)]
    first = body["items"][0]
    assert first["isCurrent"] is True
    assert [row["isCurrent"] for row in body["items"][1:]] == [False, False]
    assert first["valuationNumber"] == current.valuation_number
    assert first["source"] == "manual"
    assert Decimal(first["finalOffer"]) == Decimal("18500.00")
    assert first["status"] == "valid"
    assert first["createdBy"] == str(seller.id)
    assert first["createdByLabel"] == "Ada Tester"
    # An actor this Betrieb does not know is no name (ADR-093).
    assert body["items"][1]["createdByLabel"] is None
    # Against the previous one, not the oldest: 18'500 − 20'000.
    assert Decimal(body["currentDelta"]["amount"]) == Decimal("-1500.00")
    assert Decimal(body["currentDelta"]["percent"]) == Decimal("-7.5")
    assert body["currentDelta"]["previousValuationId"] == str(previous.id)


def test_one_valuation_has_no_delta_and_none_lists_empty(client, db_session):
    dealership = _make_dealership(db_session)
    car, bare_car = _stock_item(db_session, dealership.id), _stock_item(db_session, dealership.id)
    only = _valuation(db_session, dealership.id, vin=car.vin, figure="15000.00", days_ago=3)
    headers = _headers(dealership.id)

    body = _list(client, car.id, headers)
    assert [row["valuationId"] for row in body["items"]] == [str(only.id)]
    assert body["currentDelta"] is None

    assert _list(client, bare_car.id, headers) == {"items": [], "currentDelta": None}


def test_every_status_is_listed(client, db_session):
    """The tab is the car's history of dated opinions: a draft and a used
    valuation show with their derived status, never filtered out."""

    dealership = _make_dealership(db_session)
    car = _stock_item(db_session, dealership.id)
    draft = _valuation(db_session, dealership.id, vin=car.vin, figure="15000.00", days_ago=1, is_draft=True)
    used = _valuation(db_session, dealership.id, vin=car.vin, figure="16000.00", days_ago=5)
    used.used_at = dt.datetime.now(dt.UTC)
    db_session.commit()

    statuses = {row["valuationId"]: row["status"] for row in _list(client, car.id, _headers(dealership.id))["items"]}

    assert statuses == {str(draft.id): "draft", str(used.id): "used"}


def test_the_pointer_stock_holds_is_listed_even_without_a_matching_vin(client, db_session):
    """Stock's own `valuationRef` (a trade-in's pipeline item, KAN-101) names
    its valuation by id; that valuation is the car's whatever VIN it typed."""

    dealership = _make_dealership(db_session)
    car = _stock_item(db_session, dealership.id)
    pointed = _valuation(db_session, dealership.id, vin="WVWZZZ1KZAW777777", figure="11000.00", days_ago=4)
    car.valuation_ref_id = pointed.id
    db_session.commit()

    body = _list(client, car.id, _headers(dealership.id))

    assert [row["valuationId"] for row in body["items"]] == [str(pointed.id)]


def test_another_betriebs_car_is_404_and_its_valuations_stay_private(client, db_session):
    dealership = _make_dealership(db_session)
    car = _stock_item(db_session, dealership.id)
    _valuation(db_session, dealership.id, vin=car.vin, figure="15000.00", days_ago=3)
    stranger = _make_dealership(db_session)
    stranger_car = _stock_item(db_session, stranger.id)
    # The sister's valuation of a car with the same VIN never shows here (ADR-029).
    _valuation(db_session, stranger.id, vin=car.vin, figure="99000.00", days_ago=1)

    response = client.get(f"/v1/inventory/stock-items/{car.id}/valuations", headers=_headers(stranger.id))
    assert response.status_code == 404
    assert _list(client, stranger_car.id, _headers(stranger.id))["items"] == []
    own = _list(client, car.id, _headers(dealership.id))["items"]
    assert [Decimal(row["finalOffer"]) for row in own] == [Decimal("15000.00")]


def test_the_technician_does_not_read_valuations(client, db_session):
    """KAN-869 decision 7: every role but the technician reads valuations —
    the tab reads the same «valuations» row as the valuation module."""

    dealership = _make_dealership(db_session)
    car = _stock_item(db_session, dealership.id)

    response = client.get(
        f"/v1/inventory/stock-items/{car.id}/valuations", headers=_headers(dealership.id, AccessRole.TECHNICIAN)
    )

    assert response.status_code == 403
