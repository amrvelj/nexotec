"""A discount never exceeds what it is taken off: written, it is refused
(KAN-1328, ADR-NEW-1328); a price that falls below it later caps it (KAN-190).

KAN-190 item 4: a discount is never more than the amount it is taken
off. `resolve_discount` returned an amount discount as typed, so CHF 5'000
off a CHF 3'000 line made the line, and the offer's total, negative — and
KAN-10 re-applies a kept discount to a re-frozen line, which can be cheaper
than the one it was given on. A percentage over 100 did the same.

KAN-1328: the cap alone let a seller save 500 % or CHF 50'500 off a car of
CHF 27'900 and generate the offer at CHF 0.00."""

import uuid
from decimal import Decimal

import pytest

from app.sales.models.line_item import SalesLineItem
from app.sales.models.offer import SalesOffer
from app.sales.services.pricing import resolve_discount
from tests.sales.test_sales_contract_edit import _contact, _dealership
from tests.sales.test_sales_contract_edit import _token as _headers


@pytest.mark.parametrize(
    ("discount_type", "value", "base", "resolved"),
    [
        ("amount", Decimal("500.00"), Decimal("3000.00"), Decimal("500.00")),
        ("amount", Decimal("3000.00"), Decimal("3000.00"), Decimal("3000.00")),
        ("amount", Decimal("5000.00"), Decimal("3000.00"), Decimal("3000.00")),
        ("percent", Decimal(10), Decimal("3000.00"), Decimal("300.00")),
        ("percent", Decimal(150), Decimal("3000.00"), Decimal("3000.00")),
        ("amount", Decimal("100.00"), Decimal("0.00"), Decimal("0.00")),
        (None, None, Decimal("3000.00"), Decimal(0)),
    ],
)
def test_a_discount_is_capped_at_what_it_is_taken_off(discount_type, value, base, resolved):
    assert resolve_discount(discount_type, value, base) == resolved


CAR = {
    "vehicleSource": "manual", "vehicleLabel": "VW Golf 8 GTI", "manualVehicleCondition": "new",
    "manualBasePrice": "3000.00",
}


class _Deal:
    """An offer draft or a pending contract, through the routes the screens use."""

    def __init__(self, client, db_session, host: str):
        dealership = _dealership(db_session)
        group_id = uuid.uuid4()
        self._client = client
        self._headers = _headers(dealership.id, group_id)
        body = {} if host == "offers" else {"contactId": str(_contact(db_session, group_id).id)}
        created = client.post(f"/v1/sales/{host}", json=body, headers=self._headers)
        assert created.status_code == 201, created.text
        self.path = f"/v1/sales/{host}/{created.json()['id']}"

    def read(self) -> dict:
        return self._client.get(self.path, headers=self._headers).json()

    def _if_match(self) -> dict:
        return {**self._headers, "If-Match": str(self.read()["version"])}

    def patch(self, body: dict):
        return self._client.patch(self.path, json=body, headers=self._if_match())

    def put_lines(self, accessories: list[dict]):
        return self._client.put(f"{self.path}/line-items", json={"accessories": accessories}, headers=self._if_match())

    def lines(self) -> list[dict]:
        return self._client.get(f"{self.path}/line-items", headers=self._headers).json()["items"]


@pytest.fixture(params=["offers", "contracts"])
def deal(request, client, db_session) -> _Deal:
    return _Deal(client, db_session, request.param)


def _refused(response, **details) -> None:
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"] == {
        "reason": "discount_exceeds_price", "field": "discountValue", **details,
    }


def _mats(**overrides) -> dict:
    return {"code": "MATS", "label": "Fussmatten", "unitPrice": "150.00", "quantity": 2, **overrides}


@pytest.mark.parametrize(
    ("discount_type", "value", "maximum"),
    [("amount", "3000.01", "3000.00"), ("amount", "50500.00", "3000.00"), ("percent", "100.01", "100"), ("percent", "500", "100")],
)
def test_a_discount_past_the_price_is_refused_and_stores_nothing(deal, discount_type, value, maximum):
    assert deal.patch(CAR).status_code == 200
    before = deal.read()

    refused = deal.patch({"discountType": discount_type, "discountValue": value})

    _refused(refused, discountType=discount_type, maximum=maximum)
    assert deal.read() == before


@pytest.mark.parametrize(("discount_type", "value"), [("amount", "3000.00"), ("percent", "100"), ("amount", "0.00")])
def test_a_discount_up_to_the_price_is_taken(deal, discount_type, value):
    deal.patch(CAR)
    assert deal.patch({"discountType": discount_type, "discountValue": value}).status_code == 200


def test_price_and_discount_in_one_write_are_judged_on_the_price_it_sets(deal):
    deal.patch(CAR)
    _refused(
        deal.patch({"manualBasePrice": "1000.00", "discountType": "amount", "discountValue": "2000.00"}),
        discountType="amount", maximum="1000.00",
    )
    raised = deal.patch({"manualBasePrice": "9000.00", "discountType": "amount", "discountValue": "5000.00"})
    assert raised.status_code == 200, raised.text
    assert raised.json()["grossPrice"] == "4000.00"


def test_the_discount_is_taken_off_the_car_and_the_accessories(deal):
    deal.patch(CAR)
    assert deal.put_lines([_mats()]).status_code == 200
    assert deal.patch({"discountType": "amount", "discountValue": "3300.00"}).json()["grossPrice"] == "0.00"
    _refused(deal.patch({"discountValue": "3300.01"}), discountType="amount", maximum="3300.00")


def test_an_amount_kept_as_a_percentage_is_refused(deal):
    """The type alone is a write of the discount too: CHF 500 is not 500 %."""

    deal.patch(CAR)
    deal.patch({"discountType": "amount", "discountValue": "500.00"})
    _refused(deal.patch({"discountType": "percent"}), discountType="percent", maximum="100")


@pytest.mark.parametrize(
    ("discount_type", "value", "maximum"),
    [("amount", "50500.00", "0.00"), ("amount", "0.01", "0.00"), ("percent", "150", "100")],
)
def test_before_the_car_a_discount_is_refused_and_the_car_then_has_its_full_price(deal, discount_type, value, maximum):
    """An amount typed before the car was saved unchecked, and the write that
    adds the car does not touch the discount: CHF 50'500 off a car of CHF 3'000."""

    refused = deal.patch({"discountType": discount_type, "discountValue": value})
    _refused(refused, discountType=discount_type, maximum=maximum)

    priced = deal.patch(CAR)
    assert priced.status_code == 200, priced.text
    assert (priced.json()["discountValue"], priced.json()["grossPrice"]) == (None, "3000.00")


@pytest.mark.parametrize(
    ("before", "gross"),
    [
        ({"discountType": "percent", "discountValue": "10"}, "2700.00"),
        ({"discountType": "amount"}, "3000.00"),
        ({"discountType": "amount", "discountValue": "0.00"}, "3000.00"),
    ],
)
def test_before_the_car_what_can_exceed_no_price_is_taken(deal, before, gross):
    assert deal.patch(before).status_code == 200
    assert deal.patch(CAR).json()["grossPrice"] == gross


def test_the_car_and_its_discount_in_one_write_are_judged_on_that_car(deal):
    _refused(
        deal.patch({**CAR, "discountType": "amount", "discountValue": "3000.01"}), discountType="amount", maximum="3000.00"
    )
    taken = deal.patch({**CAR, "discountType": "amount", "discountValue": "1000.00"})
    assert taken.status_code == 200, taken.text
    assert taken.json()["grossPrice"] == "2000.00"


def test_a_discount_kept_over_a_change_of_car_is_capped_and_locks_nothing(deal):
    """KAN-948: the discount stays when the car is taken off. A cheaper next
    car is a price that fell: refusing it would leave the deal without a car,
    where the screen offers no discount field to correct."""

    deal.patch(CAR)
    deal.patch({"discountType": "amount", "discountValue": "2000.00"})
    assert deal.patch({"vehicleSource": None}).status_code == 200
    _refused(deal.patch({"discountValue": "1900.00"}), discountType="amount", maximum="0.00")

    cheaper = deal.patch({**CAR, "vehicleLabel": "VW Up", "manualBasePrice": "1500.00"})

    assert cheaper.status_code == 200, cheaper.text
    body = cheaper.json()
    assert (body["discountValue"], body["discountAmount"], body["grossPrice"]) == ("2000.00", "1500.00", "0.00")


def test_a_price_that_falls_below_the_discount_caps_it_and_locks_nothing(deal):
    """KAN-190's cap stays the safety net: what the seller typed is kept, only
    what it resolves to is capped, and every other edit still goes through."""

    deal.patch(CAR)
    deal.patch({"discountType": "amount", "discountValue": "2000.00"})

    fallen = deal.patch({"manualBasePrice": "1500.00"})
    assert fallen.status_code == 200, fallen.text
    body = fallen.json()
    assert (body["discountValue"], body["discountAmount"], body["grossPrice"]) == ("2000.00", "1500.00", "0.00")

    # The discount sent again as it stands is no new discount.
    again = deal.patch({"leasingTermMonths": 48, "discountType": "amount", "discountValue": "2000"})
    assert again.status_code == 200, again.text
    _refused(deal.patch({"discountValue": "1999.00"}), discountType="amount", maximum="1500.00")


@pytest.mark.parametrize(
    ("discount_type", "value", "maximum"), [("amount", "300.01", "300.00"), ("percent", "101", "100")]
)
def test_a_line_discount_past_its_line_is_refused_and_stores_nothing(deal, db_session, discount_type, value, maximum):
    deal.patch(CAR)

    refused = deal.put_lines([_mats(discountType=discount_type, discountValue=value)])

    _refused(refused, discountType=discount_type, maximum=maximum, code="MATS")
    assert deal.lines() == []
    assert deal.put_lines([_mats(discountType="amount", discountValue="300.00")]).status_code == 200


def test_a_line_discount_from_before_the_bound_never_locks_the_other_lines(deal, db_session):
    """The lines are written as one list, so every save sends each stored
    discount again; one saved before KAN-1328 stays capped, not refused."""

    deal.patch(CAR)
    deal.put_lines([_mats(discountType="amount", discountValue="100.00")])
    line_id = deal.lines()[0]["id"]
    stored = db_session.get(SalesLineItem, uuid.UUID(line_id))
    stored.discount_value = Decimal("5000.00")
    db_session.commit()

    kept = _mats(id=line_id, discountType="amount", discountValue="5000.00")
    saved = deal.put_lines([kept, {"code": "HOOK", "label": "Anhängerkupplung", "unitPrice": "900.00"}])

    assert saved.status_code == 200, saved.text
    assert saved.json()["accessoriesTotal"] == "900.00"
    _refused(
        deal.put_lines([{**kept, "discountValue": "4000.00"}]), discountType="amount", maximum="300.00", code="MATS"
    )


@pytest.mark.parametrize("bad", [{"discountType": "amount", "discountValue": "-5.00"}, {"discountType": "surcharge", "discountValue": "5.00"}])
def test_a_line_discount_takes_the_bounds_of_the_deals_own(deal, bad):
    deal.patch(CAR)
    assert deal.put_lines([_mats(**bad)]).status_code == 422
    assert deal.lines() == []


def test_a_factory_option_discount_is_judged_on_its_own_line(client, db_session):
    offer = _Deal(client, db_session, "offers")
    offer.patch(CAR)
    offer_id = uuid.UUID(offer.path.rsplit("/", 1)[1])
    option = SalesLineItem(
        tenant_id=db_session.get(SalesOffer, offer_id).tenant_id, offer_id=offer_id, kind="factory_option",
        code="LED", label="LED-Scheinwerfer", unit_price=Decimal("800.00"), quantity=1, included=True, position=0,
    )
    db_session.add(option)
    db_session.commit()

    refused = client.put(
        f"{offer.path}/line-items",
        json={"factoryOptions": [{"id": str(option.id), "included": True, "discountType": "amount", "discountValue": "800.01"}]},
        headers=offer._if_match(),
    )
    _refused(refused, discountType="amount", maximum="800.00", code="LED")
