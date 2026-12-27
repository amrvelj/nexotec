"""KAN-1711 (D-A-52, ADR-NEW-1711): Nexotec staff work in a customer's Verwaltung from their own
session and reach none of its work — the article with its suppliers, «Teile ohne Auftrag», the
planner's day — because that work names the Betrieb's customers and suppliers, and without a support
session nobody at the dealer allowed the look and no log says it happened.

Staff pass `require_tenant_match` for any Betrieb in the path (preserved `tenancy.py`), so the module
gate is what shuts the work: `require_entitlement` answers 404 to staff on a path that names a Betrieb,
whatever modules their token carries. A real staff session is homed in Nexotec's tenant, which holds no
module, and got 404 before this ticket too; the ones that got 200 with the name are a staff account
still homed in a dealer's Betrieb (KAN-221's legacy accounts), with that Betrieb's modules, and the
tests' staff token carrying every module.

A support session acts with the rights of the user it supports, in that user's Betrieb: it reads what
he reads (D-A-05, D-A-24). Its token is not built (KAN-221 PR-3), so it is stated here as a principal,
as in `tests/platform/test_kan221_impersonation_exclusions.py`.
"""

import datetime as dt
import uuid

import pytest

from app.core.auth import AccessRole, Principal, create_access_token, get_current_principal
from app.core.permissions import ModuleCode
from app.core.relative_dates import session_zone, today_in_session_zone
from app.main import app
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.services.entitlement import list_active_modules
from tests import parts_support as p
from tests import setup_checklist_support as s
from tests.aftersales import service_order_support as w
from tests.aftersales.planner_support import make_planner
from tests.aftersales.service_order_support import Betrieb
from tests.identity_support import platform_admin_headers
from tests.parts import article_support as a
from tests.parts import purchase_support as b
from tests.platform_tenant_support import create_legacy_staff, create_staff, staff_session_headers
from tests.route_walk import api_routes
from tests.staff_gate_walk import shut_to_staff
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of

_SUPPLIER = "Beatrice Zulieferer"
_CUSTOMER = "Kaspar Kundenmann"


# --- the three reads, each with a name in it -----------------------------------------------------


def _article(client, db, _monkeypatch) -> tuple[uuid.UUID, str, dict, str, uuid.UUID]:
    shop = a.make_shop(client, db, p.betrieb(client, db, modules=p.WITH_PARTS))
    supplier = supplier_contact(db, tenant_id=shop.dealership_id, name=_SUPPLIER, business=True)
    db.commit()
    article = a.create_stock(
        client, shop, supplierNumbers=[{"supplierContactId": str(supplier), "number": "BZ-1"}],
        locations=[{"locationId": a.seat(db, shop), "storagePlace": "R1", "preferredSupplierContactId": str(supplier)}],
    )
    return shop.dealership_id, f"parts/articles/{article['id']}", {}, _SUPPLIER, supplier


def _without_order(client, db, monkeypatch) -> tuple[uuid.UUID, str, dict, str, uuid.UUID]:
    # The garage buys from one supplier; here he is a person.
    monkeypatch.setattr(b, "supplier_contact", lambda *args, **kw: supplier_contact(*args, **{**kw, "name": _SUPPLIER}))
    g = b.garage(client, db)
    reference = uuid.uuid4()
    placed = b.order(db, g, b.line(g.pads, "10", b.share(g.purpose(reference), "8")))
    b.arrive(db, g, reference, placed.shares[0].purchase_order_line_id, "10")
    return g.dealership_id, "parts/without-order", {}, _SUPPLIER, g.supplier_id


def _planner_day(client, db, _monkeypatch) -> tuple[uuid.UUID, str, dict, str, uuid.UUID]:
    betrieb: Betrieb = w.make_betrieb(client, db)
    planner = make_planner(client, db, betrieb)
    customer = w.make_contact(db, betrieb, name=_CUSTOMER)
    created = w.create_order(client, betrieb, customer.id, w.make_vehicle(db))
    assert created.status_code == 201, created.text
    order = created.json()
    nine = dt.datetime.combine(today_in_session_zone()[0] + dt.timedelta(days=7), dt.time(9), tzinfo=session_zone())
    booked = client.put(
        f"/v1/service-orders/{order['id']}/appointment/drop_off",
        json={"at": nine.isoformat(), "resourceIds": [str(planner.lea)], "confirmedWarnings": []},
        headers=w.headers(betrieb, if_match=order["version"]),
    )
    assert booked.status_code == 200, booked.text
    params = {"locationId": str(betrieb.location_id), "date": nine.date().isoformat()}
    return betrieb.id, "planning/day", params, _CUSTOMER, customer.id


_READS = {"article": _article, "without-order": _without_order, "planner-day": _planner_day}


@pytest.fixture(params=sorted(_READS))
def read(request, client, db_session, monkeypatch):
    """(the Betrieb, the call as a given caller, the name it carries, the contact's id)."""

    dealership_id, path, params, name, contact_id = _READS[request.param](client, db_session, monkeypatch)

    def call(headers: dict[str, str]):
        return client.get(f"/v1/dealerships/{dealership_id}/{path}", params=params, headers=headers)

    return dealership_id, call, name, contact_id


# --- the staff sessions there are ----------------------------------------------------------------


def _token(db, user: dict, dealership_id: uuid.UUID) -> dict[str, str]:
    """`user`'s token as a sign-in in `dealership_id` mints it: that Betrieb's modules."""

    db.expire_all()
    token = create_access_token(
        user_id=uuid.UUID(user["id"]), tenant_id=dealership_id, group_id=dealer_group_of(dealership_id),
        roles=frozenset({AccessRole.PLATFORM_ADMIN}), entitlements=list_active_modules(db, dealership_id),
        entitlements_version=db.get(Dealership, dealership_id).entitlements_version,
        amr=("pwd", "otp", "mfa"), mfa=True,
    )
    return {"Authorization": f"Bearer {token}"}


def _homed_with_nexotec(client, db, dealership_id):
    return staff_session_headers(create_staff(client))


def _carrying_every_module(client, db, dealership_id):
    return platform_admin_headers()


def _homed_in_this_betrieb(client, db, dealership_id):
    return _token(db, create_legacy_staff(client, str(dealership_id)), dealership_id)


def _homed_in_another_betrieb(client, db, dealership_id):
    home = p.betrieb(client, db, modules=p.WITH_PARTS)
    return _token(db, create_legacy_staff(client, str(home)), home)


_STAFF = (_homed_with_nexotec, _carrying_every_module, _homed_in_this_betrieb, _homed_in_another_betrieb)


@pytest.mark.parametrize("staff", _STAFF, ids=lambda make: make.__name__.strip("_"))
def test_no_staff_session_reads_the_name_and_the_betriebs_own_people_do(client, db_session, read, staff):
    dealership_id, call, name, contact_id = read

    own = call(p.headers(client, db_session, dealership_id, manager=True))
    assert own.status_code == 200, own.text
    assert name in own.text, "the read carries no name: the test would pass whatever staff are answered"

    seen = call(staff(client, db_session, dealership_id))

    assert seen.status_code == 404, seen.text
    assert name not in seen.text and str(contact_id) not in seen.text


# --- the support session -------------------------------------------------------------------------


@pytest.fixture()
def acting_as(client):
    def _use(principal: Principal) -> None:
        app.dependency_overrides[get_current_principal] = lambda: principal

    yield _use
    app.dependency_overrides.pop(get_current_principal, None)


def _support_session(client, db, dealership_id, *, roles: frozenset[AccessRole]) -> Principal:
    """A staff member acting for the Betrieb's manager: his Betrieb, its modules, his flag."""

    boss = s.manager(client, db, dealership_id)
    db.expire_all()
    return Principal(
        user_id=uuid.uuid4(), tenant_id=dealership_id, group_id=dealer_group_of(dealership_id),
        memberships=frozenset({dealership_id}), active_location_id=None, roles=roles, is_dealer_manager=True,
        entitlements=list_active_modules(db, dealership_id),
        entitlements_version=db.get(Dealership, dealership_id).entitlements_version,
        amr=frozenset({"pwd", "otp", "mfa"}), mfa=True, acting_for=uuid.UUID(boss["id"]),
    )


# The token's roles are KAN-221 PR-3's to fix: the user's (as its tests state it) or staff's own.
@pytest.mark.parametrize("roles", [frozenset(), frozenset({AccessRole.PLATFORM_ADMIN})], ids=["users", "staffs"])
def test_a_support_session_reads_what_the_user_it_supports_reads(client, db_session, read, acting_as, roles):
    dealership_id, call, name, _ = read
    acting_as(_support_session(client, db_session, dealership_id, roles=roles))

    seen = call({})

    assert seen.status_code == 200, seen.text
    assert name in seen.text


@pytest.mark.parametrize("roles", [frozenset(), frozenset({AccessRole.PLATFORM_ADMIN})], ids=["users", "staffs"])
def test_a_support_session_reaches_no_other_betrieb(client, db_session, read, acting_as, roles):
    """It acts for one person of one Betrieb: another one's work stays shut."""

    _, call, name, _ = read
    elsewhere = p.betrieb(client, db_session, modules=p.WITH_PARTS)
    acting_as(_support_session(client, db_session, elsewhere, roles=roles))

    seen = call({})

    assert seen.status_code == 404, seen.text
    assert name not in seen.text


# --- every route of the work, found by walking ---------------------------------------------------


def test_every_route_of_the_work_with_a_betrieb_in_its_path_is_shut_to_staff(client, db_session):
    """Reads and writes alike, asked one by one: a route added to a module's working router is found here."""

    dealership_id = p.betrieb(client, db_session, modules=(ModuleCode.AFTERSALES, ModuleCode.PARTS, ModuleCode.SALES))
    sessions = {make.__name__: make(client, db_session, dealership_id) for make in _STAFF}
    asked = []
    for path, route in api_routes(app.routes):
        if not shut_to_staff(path, route):
            continue
        address = path.replace("{dealership_id}", str(dealership_id))
        for name in route.param_convertors:
            address = address.replace("{" + name + "}", str(uuid.uuid4()))
        assert "{" not in address, address
        for method in sorted(route.methods):
            for staff, token in sessions.items():
                headers = {**token, "If-Match": "1", "Idempotency-Key": str(uuid.uuid4())}
                response = client.request(method, address, json=None if method == "GET" else {}, headers=headers)
                assert response.status_code == 404, (method, path, staff, response.status_code, response.text)
            asked.append((method, path))
    assert ("GET", "/v1/dealerships/{dealership_id}/planning/day") in asked
    assert ("POST", "/v1/dealerships/{dealership_id}/parts/articles") in asked
    assert len(asked) >= 20, asked
