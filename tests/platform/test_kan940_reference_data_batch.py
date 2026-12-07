"""KAN-940 — one request reads the values of several reference lists.

A stock detail asked `GET /v1/reference-data/<list>` once per list it labels
(eleven of them, 0.5–1.8 s each on staging), and every label showed «…» until
its own list had landed. `GET /v1/reference-data?listCodes=a,b` answers them
together: every value of each list, retired ones included (a stored code
retired since still finds its label; the client filters to active values for
a picker), grouped by list in the order asked. A code no list carries is
named in `unknownListCodes` instead of failing the whole read, so one legacy
code group cannot blank the labels of every other list — the per-list read's
404, kept per list.
"""

import uuid

from app.core.auth import AccessRole, create_access_token
from app.platform.reference.api.reference_data import MAX_BATCH_LISTS
from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue


def _bearer(role: AccessRole | None = AccessRole.SALES) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        group_id=uuid.uuid4(),
        roles=frozenset({role}) if role is not None else frozenset(),
        is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _seed(db_session, list_code: str, values: list[tuple[str, int, bool]]) -> None:
    ref_list = ReferenceList(list_code=list_code)
    db_session.add(ref_list)
    db_session.flush()
    for value_code, sort_order, active in values:
        db_session.add(
            ReferenceValue(
                list_id=ref_list.id,
                value_code=value_code,
                label_de=f"{value_code} de",
                label_fr=f"{value_code} fr",
                label_it=f"{value_code} it",
                label_en=f"{value_code} en",
                sort_order=sort_order,
                active=active,
            )
        )
    db_session.commit()


def test_one_request_answers_every_list_asked_with_retired_values_in_sort_order(client, db_session):
    _seed(db_session, "kan940_fuel", [("petrol", 2, True), ("diesel", 1, True), ("lpg", 3, False)])
    _seed(db_session, "kan940_body", [("hatchback", 0, True)])
    _seed(db_session, "kan940_empty", [])

    response = client.get(
        "/v1/reference-data", params={"listCodes": "kan940_body,kan940_fuel,kan940_empty"}, headers=_bearer()
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [entry["listCode"] for entry in body["lists"]] == ["kan940_body", "kan940_fuel", "kan940_empty"]
    fuel = body["lists"][1]["items"]
    assert [v["valueCode"] for v in fuel] == ["diesel", "petrol", "lpg"]
    assert fuel[2]["active"] is False
    assert {v["listCode"] for v in fuel} == {"kan940_fuel"}
    assert fuel[0]["labelEn"] == "diesel en"
    assert body["lists"][2]["items"] == []
    assert body["unknownListCodes"] == []


def test_an_unknown_list_is_named_without_failing_the_others(client, db_session):
    _seed(db_session, "kan940_known", [("a", 0, True)])

    response = client.get("/v1/reference-data", params={"listCodes": "kan940_known,kan940_nope"}, headers=_bearer())

    assert response.status_code == 200, response.text
    body = response.json()
    assert [entry["listCode"] for entry in body["lists"]] == ["kan940_known"]
    assert body["unknownListCodes"] == ["kan940_nope"]


def test_a_list_asked_twice_is_answered_once(client, db_session):
    _seed(db_session, "kan940_twice", [("a", 0, True)])

    response = client.get("/v1/reference-data", params={"listCodes": "kan940_twice,kan940_twice"}, headers=_bearer())

    assert response.status_code == 200, response.text
    assert [entry["listCode"] for entry in response.json()["lists"]] == ["kan940_twice"]


def test_list_codes_are_required_and_capped(client, db_session):
    assert client.get("/v1/reference-data", headers=_bearer()).status_code == 422
    assert client.get("/v1/reference-data", params={"listCodes": ""}, headers=_bearer()).status_code == 422
    assert client.get("/v1/reference-data", params={"listCodes": " , "}, headers=_bearer()).status_code == 422

    too_many = ",".join(f"kan940_l{i}" for i in range(MAX_BATCH_LISTS + 1))
    response = client.get("/v1/reference-data", params={"listCodes": too_many}, headers=_bearer())
    assert response.status_code == 422, response.text

    at_cap = ",".join(f"kan940_l{i}" for i in range(MAX_BATCH_LISTS))
    assert client.get("/v1/reference-data", params={"listCodes": at_cap}, headers=_bearer()).status_code == 200


def test_the_batched_read_needs_a_session_and_nothing_more(client, db_session):
    _seed(db_session, "kan940_open", [("a", 0, True)])

    assert client.get("/v1/reference-data", params={"listCodes": "kan940_open"}).status_code == 401
    # Like the per-list read: any authenticated principal, whatever its roles.
    response = client.get("/v1/reference-data", params={"listCodes": "kan940_open"}, headers=_bearer(None))
    assert response.status_code == 200, response.text
