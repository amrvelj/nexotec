"""KAN-82: an identifier typed into the one search box (FR-V-06) answers
with the vehicle it names — or the picker, or nothing — and never with a
page of other vehicles alongside. Global search (FR-UI-08) renders
`filtered` whenever no hit or picker came back, so an unrelated page there
shows the wrong cars to someone reading a plate off a car at the counter.
"""

import datetime as dt
import uuid

from app.core.auth import create_access_token
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.group_vehicle_support import known_to_group
from tests.plate_support import seed_plate
from tests.token_support import dealer_group_of

TENANT_ID = uuid.uuid4()
# Plates valid from well before today, open-ended: current whenever the
# suite runs (the endpoint resolves against plates valid today).
SINCE = dt.date(2020, 1, 1)

TARGET_VIN = "ZAR94000007123456"
PAIR_VIN = "WVWZZZ1JZXW000001"
UNRELATED_VINS = ["1HGCM82633A004352", "WBA3A5C51CF256985", "VF1RFB00X57123456"]


def _bearer() -> dict[str, str]:
    # A fresh user each time (the plate-read limit counts per user), in the
    # Betrieb whose group's register `_plate` writes (KAN-467).
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=TENANT_ID, group_id=dealer_group_of(str(TENANT_ID)),
        roles=frozenset(), is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def _plate(db_session, vehicle_id, plate, *, valid_to=None, wechselschild_with=None, valid_from=SINCE):
    return seed_plate(
        db_session, vehicle_id=vehicle_id, group_id=dealer_group_of(str(TENANT_ID)), plate=plate,
        valid_from=valid_from, valid_to=valid_to, recording_tenant_id=TENANT_ID,
        wechselschild_with=wechselschild_with,
    )


def _seed(db_session):
    """The target car plus three unrelated ones — what the old code put
    in `filtered` next to every resolved match. The caller's group knows them all (KAN-1339)."""

    target = create_vehicle_mdm(db_session, vin=TARGET_VIN, catalogue_variant_id=None)
    for vin in UNRELATED_VINS:
        create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
    known_to_group(db_session, dealer_group_of(str(TENANT_ID)))
    return target


def _assert_empty_page(filtered: dict) -> None:
    assert filtered == {"items": [], "nextCursor": None, "total": 0, "totalIsEstimate": False}


def test_a_resolved_plate_carries_no_unrelated_page_and_names_its_current_plate(client, db_session):
    target = _seed(db_session)
    _plate(db_session, target.id, "ZH 99001", valid_to=dt.date(2021, 1, 1))
    _plate(db_session, target.id, "ZH 12345", valid_from=dt.date(2021, 1, 2))
    db_session.commit()

    body = client.get("/v1/vehicle-mdm/search?q=ZH 12345", headers=_bearer()).json()

    assert body["resolved"]["id"] == str(target.id)
    assert body["resolved"]["currentPlate"] == "ZH 12345"
    assert body["pickerCandidates"] == []
    _assert_empty_page(body["filtered"])


def test_a_resolved_vin_names_the_plate_valid_today_not_an_expired_one(client, db_session):
    target = _seed(db_session)
    _plate(db_session, target.id, "BE 4711", valid_to=dt.date(2021, 1, 1))
    db_session.commit()

    body = client.get(f"/v1/vehicle-mdm/search?q={TARGET_VIN}", headers=_bearer()).json()

    assert body["resolved"]["id"] == str(target.id)
    assert body["resolved"]["currentPlate"] is None
    _assert_empty_page(body["filtered"])


def test_a_wechselschild_plate_answers_with_the_picker_only(client, db_session):
    target = _seed(db_session)
    pair = create_vehicle_mdm(db_session, vin=PAIR_VIN, catalogue_variant_id=None)
    first = _plate(db_session, target.id, "TG 41277")
    _plate(db_session, pair.id, "TG 41277", wechselschild_with=first)
    db_session.commit()

    body = client.get("/v1/vehicle-mdm/search?q=TG 41277", headers=_bearer()).json()

    assert body["resolved"] is None
    assert {c["id"] for c in body["pickerCandidates"]} == {str(target.id), str(pair.id)}
    assert all(not c["isConflict"] for c in body["pickerCandidates"])
    _assert_empty_page(body["filtered"])


def test_a_real_identifier_that_matches_nothing_filters_to_nothing(client, db_session):
    _seed(db_session)
    db_session.commit()

    for q in ["ZZZZZZZZZZZZZZZZZ", "AG 55555", "F-999999", "999999999"]:
        body = client.get(f"/v1/vehicle-mdm/search?q={q}", headers=_bearer()).json()
        assert body["resolved"] is None, q
        assert body["pickerCandidates"] == [], q
        _assert_empty_page(body["filtered"])


def test_a_brand_fragment_still_filters_and_an_empty_query_still_lists(client, db_session):
    _seed(db_session)
    db_session.commit()

    listed = client.get("/v1/vehicle-mdm/search?q=", headers=_bearer()).json()
    assert len(listed["filtered"]["items"]) == 1 + len(UNRELATED_VINS)
    assert listed["resolved"] is None

    fragment = client.get("/v1/vehicle-mdm/search?q=WBA3A5", headers=_bearer()).json()
    assert fragment["resolved"] is None
    assert [v["vin"] for v in fragment["filtered"]["items"]] == ["WBA3A5C51CF256985"]


def test_a_half_typed_vehicle_number_or_vin_prefix_still_filters(client, db_session):
    """`F-0001` and `VF1` are plate-shaped (`_PLATE_RE` is loose on
    purpose), so they are tried as identifiers first; finding no plate,
    they must still filter — never a false "no match" while matching cars
    exist (KAN-82 review)."""

    target = _seed(db_session)
    db_session.commit()

    by_number = client.get(f"/v1/vehicle-mdm/search?q={target.vehicle_number[:6]}", headers=_bearer()).json()
    assert by_number["resolved"] is None
    assert str(target.id) in {v["id"] for v in by_number["filtered"]["items"]}

    by_vin_prefix = client.get("/v1/vehicle-mdm/search?q=VF1", headers=_bearer()).json()
    assert by_vin_prefix["resolved"] is None
    assert [v["vin"] for v in by_vin_prefix["filtered"]["items"]] == ["VF1RFB00X57123456"]


def test_a_lower_cased_or_spaced_vin_resolves_the_car(client, db_session):
    """KAN-360: the search box normalises a VIN as `NormalisedVin` does
    for every write (KAN-244) — lower case and groups are the same VIN."""

    target = _seed(db_session)
    db_session.commit()

    for q in [TARGET_VIN.lower(), "ZAR94 00000 7123456", " zar 940 000 071 234 56 "]:
        body = client.get("/v1/vehicle-mdm/search", params={"q": q}, headers=_bearer()).json()

        assert body["resolved"]["id"] == str(target.id), q
        assert body["pickerCandidates"] == []
        _assert_empty_page(body["filtered"])


def test_a_non_vin_still_resolves_through_its_own_shape(client, db_session):
    """KAN-360: normalising the VIN branch leaves the other identifier
    shapes and the filter path as they were."""

    target = _seed(db_session)
    _plate(db_session, target.id, "ZH 12345")
    db_session.commit()

    by_plate = client.get("/v1/vehicle-mdm/search", params={"q": "ZH 12345"}, headers=_bearer()).json()
    assert by_plate["resolved"]["id"] == str(target.id)

    by_number = client.get(
        "/v1/vehicle-mdm/search", params={"q": target.vehicle_number.lower()}, headers=_bearer()
    ).json()
    assert by_number["resolved"]["id"] == str(target.id)

    # One character short of a VIN once normalised: no identifier, so the
    # grid filter answers.
    fragment = client.get("/v1/vehicle-mdm/search", params={"q": "wba3a5c51cf25698"}, headers=_bearer()).json()
    assert fragment["resolved"] is None
    assert [v["vin"] for v in fragment["filtered"]["items"]] == ["WBA3A5C51CF256985"]


def test_a_stammnummer_resolves_as_stored_and_as_the_fahrzeugausweis_prints_it(client, db_session):
    """KAN-922: «683.535.588» is how the Fahrzeugausweis prints the
    Stammnummer the record stores as nine digits; ⌘K answered «Keine
    Treffer» for it."""

    target = _seed(db_session)
    target.stammnummer = "683535588"
    db_session.commit()

    for q in ["683535588", "683.535.588", " 683 535 588 "]:
        body = client.get("/v1/vehicle-mdm/search", params={"q": q}, headers=_bearer()).json()

        assert body["resolved"]["id"] == str(target.id), q
        _assert_empty_page(body["filtered"])


def test_a_plate_typed_with_a_gap_in_its_number_resolves_the_same_car(client, db_session):
    """KAN-1631: the register drops spaces, dots and dashes anywhere in a plate
    (`plate.normalise_kontrollschild`); the search box resolves every such
    spelling to the same car, and a part of the plate still to none."""

    target = _seed(db_session)
    _plate(db_session, target.id, "ZH 942001")
    db_session.commit()

    for q in ["ZH 942 001", "zh-942.001", "ZH942001", "ZH 942001", "ZH-942-001"]:
        body = client.get("/v1/vehicle-mdm/search", params={"q": q}, headers=_bearer()).json()
        assert body["resolved"] is not None and body["resolved"]["id"] == str(target.id), q
        _assert_empty_page(body["filtered"])

    for q in ["ZH 942", "ZH 942 00", "942 001"]:
        body = client.get("/v1/vehicle-mdm/search", params={"q": q}, headers=_bearer()).json()
        assert body["resolved"] is None, q
        assert body["pickerCandidates"] == [], q
