"""KAN-926 (4/5), WP-7 exit criterion 4c: every inventory write route answers a
sister Betrieb's token with 404 (rule 7; ADR-014).

A sister Betrieb is in the same dealer group as the home Betrieb — the one
relation where a group-scoped read is allowed (contacts, the group stock
listing), so the one where a tenant filter that slipped to the group would
pass every test that uses an unrelated tenant. Stock items are dealership-
owned: a sister's write to the home Betrieb's car, its reservation or its
media must find nothing — 404, never 403 (a 403 confirms the record exists),
never a 2xx, and nothing written.

The routes are walked from `app.routes`, so a new inventory write route fails
this test until it has a case below (or a reasoned exception). The sister's
token is a dealer manager holding every role an inventory write checks, so no
capability 403 can hide a missing tenant filter, and each case sends a body
that validates, so no schema 422 can either.

Proved red (KAN-926, 2026-12-03): with the «Zustand ändern» route's lookup
replaced by `db.get(StockItem, stock_item_id)` (no tenant predicate), the case
`POST …/condition` answered 200 and this test failed; restored after.
"""

import uuid
from collections.abc import Callable

from sqlalchemy import select

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_publishing import StockItemMedia
from app.inventory.models.stock_item_purchase_draft import StockItemPurchaseDraft
from app.inventory.schemas.stock_item import StockItemCreate
from app.main import app
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from tests.configuration_test_support import stock_configuration_id
from tests.dealership_support import valid_uid
from tests.route_walk import api_routes
from tests.stock_support import create_in_stock_item

_ROLES = frozenset({AccessRole.INVENTORY, AccessRole.SALES})


def _dealership(db_session, group: DealerGroup, legal_name: str) -> Dealership:
    dealership = Dealership(
        dealer_group_id=group.id,
        legal_name=legal_name,
        franchise_type=FranchiseType.INDEPENDENT,
        address_street="Bahnhofstrasse",
        address_house_number="1",
        address_postal_code="8001",
        address_locality="Zürich",
        address_canton="ZH",
        phone="+41441234567",
        uid=valid_uid(),
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


def _headers(dealership: Dealership, roles: frozenset[AccessRole] = _ROLES) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=dealership.id,
        group_id=dealership.dealer_group_id,
        roles=roles,
        is_dealer_manager=True,
        entitlements_version=dealership.entitlements_version,
    )
    return {"Authorization": f"Bearer {token}"}


# Each write route, by (method, path template), and the valid body its case
# sends. `{item}` is the home Betrieb's car, `{reservation}` its reservation,
# `{media}` its image, `{channel}` a marketplace.
_PURCHASE = {
    "supplierContactId": "00000000-0000-7000-8000-000000000926",
    "supplierIsVatRegistered": True,
    "odometerKm": 42_000,
    "keyCount": 2,
    "purchasePrice": "18000.00",
    "purchaseDate": "2026-10-01",
    "vin": "WVWZZZ1KZAW000926",
}
_CASES: dict[tuple[str, str], Callable[[dict], dict | None]] = {
    ("PATCH", "/v1/inventory/stock-items/{stock_item_id}"): lambda ids: {"odometerKm": 12},
    ("DELETE", "/v1/inventory/stock-items/{stock_item_id}"): lambda ids: None,
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/configuration"): lambda ids: {
        "configurationId": ids["sister_configuration"]
    },
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/condition"): lambda ids: {
        "condition": "demo",
        "reason": "Vorführwagen",
    },
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/vin-correction"): lambda ids: {
        "newVin": "WVWZZZ1KZAW000927",
        "reason": "Tippfehler",
    },
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/purchase"): lambda ids: _PURCHASE,
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/purchase/storno"): lambda ids: {"reason": "Fehlbuchung"},
    ("PATCH", "/v1/inventory/stock-items/{stock_item_id}/order"): lambda ids: {"orderDate": "2026-11-03"},
    ("PATCH", "/v1/inventory/stock-items/{stock_item_id}/take-over"): lambda ids: {"keyCount": 1},
    # KAN-1265 PR 13a: a sister Betrieb's writer neither starts nor discards the car's purchase draft.
    ("PUT", "/v1/inventory/stock-items/{stock_item_id}/purchase-draft"): lambda ids: {"keyCount": 1},
    ("DELETE", "/v1/inventory/stock-items/{stock_item_id}/purchase-draft"): lambda ids: None,
    ("PATCH", "/v1/inventory/stock-items/{stock_item_id}/purchase/notional-input-tax"): lambda ids: {
        "applicable": False,
        "reason": "Händler ist Margenbesteuerer",
    },
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/reservations"): lambda ids: {
        "contractId": str(uuid.uuid4())
    },
    ("POST", "/v1/inventory/reservations/{reservation_id}/release"): lambda ids: None,
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/ledger-entries"): lambda ids: {
        "category": "standkosten",
        "amount": "120.00",
        "occurredAt": "2026-11-01",
        "sourceRef": "manual:kan926",
    },
    ("PATCH", "/v1/inventory/stock-items/{stock_item_id}/publishing/{channel}"): lambda ids: {
        "zusatztitel": "Top Zustand"
    },
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/publishing/{channel}/publish"): lambda ids: None,
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/publishing/{channel}/unpublish"): lambda ids: {
        "confirm": True
    },
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/listing-text-suggestions"): lambda ids: {"language": "de"},
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/media"): lambda ids: {"url": "https://example.com/x.jpg"},
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/media/reorder"): lambda ids: {
        "orderedMediaIds": [ids["media"]]
    },
    ("DELETE", "/v1/inventory/stock-items/{stock_item_id}/media/{media_id}"): lambda ids: None,
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/website-listing/publish"): lambda ids: None,
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/website-listing/unpublish"): lambda ids: None,
    # KAN-1265 PR 6: «Nicht inserieren» and its undo.
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/not-for-listing"): lambda ids: None,
    ("DELETE", "/v1/inventory/stock-items/{stock_item_id}/not-for-listing"): lambda ids: None,
    ("PUT", "/v1/inventory/stock-items/{stock_item_id}/options"): lambda ids: {"basePrice": "30000.00", "options": []},
}

# Routes whose capability no dealer role may write (the matrix's «Nobody» cell:
# a reservation is Sales' call, ADR-047 Pattern B). A dealer manager gets 403
# from `require_write` before any lookup, whatever the id — a 403 that confirms
# nothing. The case runs with the one role that may write, so the tenant filter
# behind the capability is what answers.
_WRITER_ROLE: dict[tuple[str, str], frozenset[AccessRole]] = {
    ("POST", "/v1/inventory/stock-items/{stock_item_id}/reservations"): frozenset({AccessRole.PLATFORM_ADMIN}),
    ("POST", "/v1/inventory/reservations/{reservation_id}/release"): frozenset({AccessRole.PLATFORM_ADMIN}),
}

# Write routes that name no record of a Betrieb, and why no 404 is owed.
_EXCEPTIONS: dict[tuple[str, str], str] = {
    ("POST", "/v1/inventory/stock-items"): (
        "creates a car in the caller's own Betrieb (tenant from the token); there is no home record to reach. "
        "Its configuration is checked in the caller's tenant — test_inventory_stock_item_api.py covers it."
    ),
}


def _inventory_write_routes() -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    for path, route in api_routes(app.routes):
        if not route.endpoint.__module__.startswith("app.inventory."):
            continue
        for method in route.methods - {"GET", "HEAD", "OPTIONS"}:
            routes.add((method, path))
    return routes


def test_every_inventory_write_route_has_a_sister_case_or_a_reasoned_exception():
    routes = _inventory_write_routes()
    assert routes, "no inventory write route found — the walk reads app.routes wrongly"
    assert routes - set(_CASES) - set(_EXCEPTIONS) == set(), "a write route without a sister-Betrieb case"
    assert set(_CASES) | set(_EXCEPTIONS) <= routes, "a case names a route that no longer exists"
    assert not set(_CASES) & set(_EXCEPTIONS)


def test_a_sister_betriebs_write_to_the_home_betriebs_records_is_404_everywhere(client, db_session):
    group = DealerGroup(name=f"Gruppe {uuid.uuid4().hex[:6]}", group_read_enabled=True)
    db_session.add(group)
    db_session.commit()
    home = _dealership(db_session, group, "Garage Heim AG")
    sister = _dealership(db_session, group, "Garage Schwester AG")
    home_headers, sister_headers = _headers(home), _headers(sister)
    home_reserver = _headers(home, frozenset({AccessRole.PLATFORM_ADMIN}))

    item = create_in_stock_item(
        db_session,
        tenant_id=home.id,
        data=StockItemCreate(
            vehicle_label="Škoda Octavia", condition=StockItemCondition.NEW, vin="TMBJJ7NX5MY000926"
        ),
    )
    db_session.commit()
    media = client.post(
        f"/v1/inventory/stock-items/{item.id}/media",
        json={"url": "https://example.com/home.jpg"},
        headers=home_headers,
    )
    assert media.status_code == 201, media.text
    reservation = client.post(
        f"/v1/inventory/stock-items/{item.id}/reservations",
        json={"contractId": str(uuid.uuid4())},
        headers=home_reserver,
    )
    assert reservation.status_code == 201, reservation.text
    ids = {
        "media": media.json()["id"],
        "sister_configuration": stock_configuration_id(db_session, sister_headers),
    }
    # A held purchase draft (KAN-1265 PR 13a), so its PUT and DELETE meet a draft a broken tenant filter
    # would reach: sent with the draft's own version, a slipped filter answers 200/204, never 404.
    draft = StockItemPurchaseDraft(
        tenant_id=home.id, stock_item_id=item.id, started_at=utcnow(), key_count=2, version=1
    )
    db_session.add(draft)
    db_session.commit()
    draft_id, draft_version = draft.id, draft.version
    db_session.expire_all()
    before = db_session.get(StockItem, item.id)
    assert before is not None
    version_before = before.version
    media_before = list(db_session.scalars(select(StockItemMedia.id).where(StockItemMedia.stock_item_id == item.id)))

    answers: dict[tuple[str, str], int] = {}
    for (method, template), body_of in sorted(_CASES.items()):
        path = template.format(
            stock_item_id=item.id,
            reservation_id=reservation.json()["reservationId"],
            media_id=ids["media"],
            channel="autoscout24",
        )
        body = body_of(ids)
        response = client.request(
            method,
            path,
            json=body,
            headers={
                **(_headers(sister, _WRITER_ROLE[(method, template)]) if (method, template) in _WRITER_ROLE else sister_headers),
                "If-Match": str(draft_version if template.endswith("/purchase-draft") else version_before),
                "Idempotency-Key": str(uuid.uuid4()),
            },
        )
        answers[(method, template)] = response.status_code

    assert {route: status for route, status in answers.items() if status != 404} == {}
    db_session.expire_all()
    after = db_session.get(StockItem, item.id)
    assert after is not None and after.version == version_before
    assert after.reservation_state.value == "reserved"
    media_after = list(db_session.scalars(select(StockItemMedia.id).where(StockItemMedia.stock_item_id == item.id)))
    assert media_after == media_before
    kept = db_session.get(StockItemPurchaseDraft, draft_id)
    assert kept is not None and (kept.removed_at, kept.key_count, kept.version) == (None, 2, draft_version)
