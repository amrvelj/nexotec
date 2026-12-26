"""KAN-1169 (Anto, 2026-12-24) — the list of the Betrieb's own plate lookups
under the field where a plate is typed: `GET /v1/vehicle-identification/plate-lookups`.

Plate, car and day of the lookup; newest first; one line per plate and car; as
far back as the answers are kept (30 days); the caller's own Betrieb only; and
a click looks the plate up from the kept answer, with no provider request.
Runs against the mock auto-i-dat adapter.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.integration.models.call_log import IntegrationCallLog
from app.integration.models.connection import ConnectionEnvironment
from app.integration.models.provider import IntegrationProvider
from app.integration.public import PlateInfoData
from app.integration.schemas.connection import ConnectionCreate
from app.integration.services import connections as connection_service
from app.vehicle.models.plate_lookup_cache import PlateLookupCacheEntry
from app.vehicle.services import plate_lookup_cache
from app.vehicle.services.plate_lookup_cache import CachedPlateRecord
from tests.catalogue_lookup_support import look_up_demo_variants
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION

LIST = "/v1/vehicle-identification/plate-lookups"
LOOKUP = "/v1/vehicle-identification"
GROUP = uuid.uuid4()


def _headers(
    tenant_id: uuid.UUID, role: AccessRole = AccessRole.SALES, *, group_id: uuid.UUID = GROUP, **claims
) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=group_id, roles=frozenset({role}), is_dealer_manager=False,
        **claims,
    )
    return {"Authorization": f"Bearer {token}"}


def _car(
    model: str, stammnummer: str, *, brand: str = "Volkswagen", typenschein: str = "2CD456",
    variant_id: uuid.UUID | None = None,
) -> CachedPlateRecord:
    info = PlateInfoData(
        vehicle_kind_code="01", brand_name=brand, model_description=model, production_from=2021, production_to=None,
        type_approval_number=typenschein, first_registration_date=dt.date(2022, 3, 1), stammnummer=stammnummer,
    )
    return CachedPlateRecord(info=info, model_variant_id=variant_id, vin="WVWZZZDEMV0000001")


def _kept(
    db, tenant_id: uuid.UUID, plate: str, *cars: CachedPlateRecord, ago: dt.timedelta = dt.timedelta(0)
) -> dt.datetime:
    """Stores the answer of a lookup made `ago`; returns the moment of that lookup."""

    looked_up_at = utcnow() - ago
    plate_lookup_cache.store_records_for_plate(
        db, tenant_id=tenant_id, plate=plate, records=list(cars), now=looked_up_at
    )
    db.commit()
    return looked_up_at


def _listed(client, tenant_id: uuid.UUID, **params) -> list[tuple[str, str]]:
    response = client.get(LIST, params=params, headers=_headers(tenant_id))
    assert response.status_code == 200, response.text
    return [(item["plate"], item["modelDescription"]) for item in response.json()["items"]]


# --- what a line is -----------------------------------------------------------


def test_a_line_is_the_plate_the_car_and_the_moment_of_the_lookup_and_nothing_else(client, db_session):
    """No Stammnummer, VIN or Typenschein leaves with it: the line needs none."""

    tenant = uuid.uuid4()
    looked_up_at = _kept(db_session, tenant, "ZH123456", _car("Golf GTI", "444555666"))

    [item] = client.get(LIST, headers=_headers(tenant)).json()["items"]

    assert dt.datetime.fromisoformat(item.pop("lookedUpAt")) == looked_up_at
    assert item == {"plate": "ZH123456", "brandName": "Volkswagen", "modelDescription": "Golf GTI"}


def test_the_newest_lookup_is_first(client, db_session):
    tenant = uuid.uuid4()
    _kept(db_session, tenant, "ZH1", _car("Golf", "111111111"), ago=dt.timedelta(days=3))
    _kept(db_session, tenant, "ZH2", _car("Polo", "222222222"), ago=dt.timedelta(days=1))
    _kept(db_session, tenant, "ZH3", _car("Passat", "333333333"), ago=dt.timedelta(days=2))

    assert _listed(client, tenant) == [("ZH2", "Polo"), ("ZH3", "Passat"), ("ZH1", "Golf")]


def test_one_line_per_plate_and_car(client, db_session):
    """A car the provider answered with several candidate variants is several
    rows (KAN-919), and two concurrent first lookups can both store the answer:
    one line all the same, on the newer one's day. A Wechselschild's two cars
    are two lines, and one car looked up under two plates is one per plate."""

    tenant = uuid.uuid4()
    golf = "444555666"
    _kept(db_session, tenant, "ZH123456", _car("Golf GTI", golf, variant_id=uuid.uuid4()),
          _car("Golf GTI", golf, variant_id=uuid.uuid4()), ago=dt.timedelta(minutes=5))
    # The other lookup's copy of the same answer, stored beside the first.
    first = db_session.scalars(select(PlateLookupCacheEntry)).first()
    newer = utcnow()
    db_session.add(
        PlateLookupCacheEntry(
            **{c.key: getattr(first, c.key) for c in PlateLookupCacheEntry.__table__.columns if c.key not in {"id", "fetched_at"}},
            fetched_at=newer,
        )
    )
    db_session.commit()
    _kept(db_session, tenant, "ZH999999", _car("Giulietta", "111222333", brand="Alfa Romeo", typenschein="1AB234"),
          _car("Golf GTI", golf), ago=dt.timedelta(days=1))

    response = client.get(LIST, headers=_headers(tenant)).json()

    assert [(i["plate"], i["modelDescription"]) for i in response["items"]] == [
        ("ZH123456", "Golf GTI"), ("ZH999999", "Giulietta"), ("ZH999999", "Golf GTI"),
    ]
    assert dt.datetime.fromisoformat(response["items"][0]["lookedUpAt"]) == newer


def test_the_list_reaches_as_far_back_as_the_answers_are_kept(client, db_session):
    tenant = uuid.uuid4()
    ttl = plate_lookup_cache.PLATE_LOOKUP_CACHE_TTL
    _kept(db_session, tenant, "ZH1", _car("Golf", "111111111"), ago=ttl - dt.timedelta(hours=1))
    # Past its 30 days and not purged yet: never read again, so not listed either.
    _kept(db_session, tenant, "ZH2", _car("Polo", "222222222"), ago=ttl + dt.timedelta(minutes=1))

    assert _listed(client, tenant) == [("ZH1", "Golf")]


def test_the_list_is_paged_newest_first_and_every_line_comes_once(client, db_session):
    """The five newest lines show first, the rest on demand: cursor-paged, also
    across the lines of one answer, which share their moment."""

    tenant = uuid.uuid4()
    for n in range(1, 4):
        _kept(db_session, tenant, f"ZH{n}", _car(f"A{n}", f"{n}00000001"), _car(f"B{n}", f"{n}00000002"), ago=dt.timedelta(days=n))
    whole = _listed(client, tenant)
    assert whole == [(f"ZH{n}", f"{side}{n}") for n in range(1, 4) for side in "AB"]

    paged, cursor = [], None
    while True:
        params = {"limit": 5, **({"cursor": cursor} if cursor else {})}
        page = client.get(LIST, params=params, headers=_headers(tenant)).json()
        paged.append([(i["plate"], i["modelDescription"]) for i in page["items"]])
        cursor = page["nextCursor"]
        if cursor is None:
            break

    assert paged == [whole[:5], whole[5:]]
    refused = client.get(LIST, params={"cursor": "no-cursor"}, headers=_headers(tenant))
    assert refused.status_code == 400 and refused.json()["error"]["details"]["reason"] == "cursor_invalid"


# --- whose list it is -----------------------------------------------------------


def test_a_betrieb_sees_its_own_lookups_and_none_of_its_groups_other_betrieb(client, db_session):
    """Both Betriebe stand in one dealer group; the Betrieb is the token's, and
    a parameter naming the other one changes nothing."""

    ours, theirs = uuid.uuid4(), uuid.uuid4()
    _kept(db_session, ours, "ZH123456", _car("Golf GTI", "444555666"))
    _kept(db_session, theirs, "BE777", _car("Giulietta", "111222333"))

    assert _listed(client, ours) == [("ZH123456", "Golf GTI")]
    assert _listed(client, theirs) == [("BE777", "Giulietta")]
    assert _listed(client, theirs, tenantId=str(ours), dealershipId=str(ours), groupId=str(GROUP)) == [("BE777", "Giulietta")]
    assert _listed(client, uuid.uuid4()) == []


@pytest.mark.parametrize("role", list(AccessRole))
def test_whoever_may_look_up_a_plate_sees_the_list_and_nobody_else(client, db_session, role):
    tenant = uuid.uuid4()
    _kept(db_session, tenant, "ZH123456", _car("Golf GTI", "444555666", typenschein="9ZZ999"))
    headers = _headers(tenant, role)

    may_look_up = client.get(LOOKUP, params={"q": "ZH123456"}, headers=headers).status_code
    listed = client.get(LIST, headers=headers)

    assert may_look_up in {200, 403}
    assert listed.status_code == may_look_up
    assert ("items" in listed.json()) is (may_look_up == 200)
    expected = {AccessRole.SALES, AccessRole.AFTERSALES, AccessRole.INVENTORY, AccessRole.PLATFORM_ADMIN}
    assert (may_look_up == 200) is (role in expected)


def test_without_sales_and_aftersales_there_is_no_list(client, db_session):
    tenant = uuid.uuid4()
    headers = _headers(tenant, entitlements=frozenset({"parts"}))

    assert client.get(LOOKUP, params={"q": "ZH123456"}, headers=headers).status_code == 404
    assert client.get(LIST, headers=headers).status_code == 404


# --- a click on a line -----------------------------------------------------------


def _connected_betrieb(db) -> uuid.UUID:
    provider = IntegrationProvider(
        provider_code="auto_i_dat_mock", category="vehicle_data", display_name="auto-i-dat (mock)", auth_type="none",
        required_secret_slots=[], capability_codes=["fahrzeuge", "optionen", "kontrollschild", "pneu", "bewertung"],
    )
    db.add(provider)
    db.commit()
    tenant_id = uuid.uuid4()
    connection_service.create_connection(
        db, tenant_id=tenant_id, actor_id=uuid.uuid4(),
        data=ConnectionCreate(provider_id=provider.id, display_name="auto-i-dat", environment=ConnectionEnvironment.SANDBOX),
    )
    look_up_demo_variants(db, tenant_id)
    return tenant_id


def _provider_requests(db) -> int:
    return db.scalar(select(func.count()).select_from(IntegrationCallLog))


@NEEDS_ITS_OWN_CONNECTION
@pytest.mark.parametrize("named_variant", [True, False], ids=["variant-named", "typenschein-stored"])
@pytest.mark.parametrize("plate", ["BE 123456", "ZH 999999"], ids=["one-car", "wechselschild"])
def test_a_listed_plate_is_looked_up_again_with_no_provider_request(client, db_session, plate, named_variant):
    """The first lookup asks the provider; looking up the plate a line names
    answers the same car(s) from the kept answer and sends nothing — whether the
    answer named the car's variant or the car continues at a Typenschein whose
    variants are stored."""

    tenant = _connected_betrieb(db_session)
    headers = _headers(tenant)
    before = _provider_requests(db_session)
    first = client.get(LOOKUP, params={"q": plate}, headers=headers).json()
    asked = _provider_requests(db_session)
    assert asked > before, "the first lookup is the provider's to answer"
    if not named_variant:
        for row in db_session.scalars(select(PlateLookupCacheEntry)):
            row.model_variant_id = None
        db_session.commit()

    lines = client.get(LIST, headers=headers).json()["items"]
    assert {line["plate"] for line in lines} == {plate.replace(" ", "")}
    again = [client.get(LOOKUP, params={"q": line["plate"]}, headers=headers).json() for line in lines]

    assert _provider_requests(db_session) == asked
    for answer in again:
        assert answer["notes"] == ["plate_cache_hit"]
        assert answer["outcome"] == first["outcome"]
        assert answer["observed"]["licencePlate"] == plate.replace(" ", "")
        assert [r["stammnummer"] for r in answer["plateRecords"]] == [r["stammnummer"] for r in first["plateRecords"]]


@NEEDS_ITS_OWN_CONNECTION
def test_a_kept_car_with_nothing_stored_at_its_typenschein_asks_again_and_says_so(client, db_session):
    """The one exception to «no provider request» (put to Anto with KAN-1169's hand-over): the kept answer named no
    variant and none is stored for the car's Typenschein. Each lookup then asks the provider for the Typenschein - how
    a failed first call recovers - so the answer may not say «nicht erneut verrechnet»."""

    tenant = _connected_betrieb(db_session)
    headers = _headers(tenant)
    _kept(db_session, tenant, "ZH123456", _car("Golf GTI", "444555666", typenschein="9ZZ999"))
    [line] = client.get(LIST, headers=headers).json()["items"]
    before = _provider_requests(db_session)

    for lookups in (1, 2, 3):
        answer = client.get(LOOKUP, params={"q": line["plate"]}, headers=headers).json()
        assert _provider_requests(db_session) - before == lookups
        assert (answer["outcome"], answer["variants"]) == ("none", [])
        assert "plate_cache_hit" not in answer["notes"]


def test_a_kept_car_with_nothing_stored_keeps_the_note_when_no_provider_could_be_asked(client, db_session):
    """No connection, no request: the kept answer is all there is, and it was not billed again."""

    tenant = uuid.uuid4()
    _kept(db_session, tenant, "ZH123456", _car("Golf GTI", "444555666", typenschein="9ZZ999"))

    answer = client.get(LOOKUP, params={"q": "ZH123456"}, headers=_headers(tenant)).json()

    assert _provider_requests(db_session) == 0
    assert answer["notes"] == ["plate_cache_hit", "no_provider_connection"]
