"""KAN-1435 (UIR-32; PRD Vehicles FR-V-19, PRD Dealer Administration FR-A-67): the Betrieb's own list of
deductions for valuations, over both of its addresses: by the token for whoever values a car, by the
Betrieb in the path for Verwaltung (Nexotec's staff included, D-A-52). Postgres lane (ADR-011)."""

import threading
import uuid

import pytest
from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.core.permissions import CONFIGURABLE_READ_ROLES, ModuleCode
from app.platform.organisation.models.dealership import DealerGroup
from app.valuation.models.deduction_preset import ValuationDeductionPreset
from app.valuation.models.valuation import ValuationDeduction
from app.valuation.services import deduction_presets
from tests.identity_support import create_dealership as create_trading_dealership
from tests.platform.test_kan872_role_read_access import _betrieb, _headers, _manager, _set
from tests.platform_tenant_support import create_staff, staff_session_headers
from tests.postgres_only import ROW_LOCKS
from tests.race_support import hold_until_released, wait_until_a_backend_waits_on_a_lock, wait_until_paused
from tests.token_support import dealer_group_of

TOKEN = "/v1/valuations/deduction-presets"
SCRATCH, DENT, TYRES = "Kratzer, Lackschaden", "Delle", "Reifen abgefahren"


class Presets:
    """The list of one Betrieb over one of its two addresses."""

    def __init__(self, client, engine, dealership_id: str, *, in_path: bool) -> None:
        self.client, self.engine, self.dealership_id = client, engine, dealership_id
        self.base = f"/v1/dealerships/{dealership_id}/valuations/deduction-presets" if in_path else TOKEN
        self.headers = _manager(engine, dealership_id)

    def items(self) -> list[dict]:
        response = self.client.get(self.base, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()["items"]

    def labels(self) -> list[str]:
        items = self.items()
        assert [item["sortIndex"] for item in items] == list(range(len(items)))
        return [item["label"] for item in items]

    def post(self, **body):
        return self.client.post(self.base, json=body, headers=self.headers)

    def add(self, label: str, amount: str | None = None) -> dict:
        response = self.post(label=label, amount=amount)
        assert response.status_code == 201, response.text
        return response.json()

    def patch(self, row: dict, **body):
        return self.client.patch(
            f"{self.base}/{row['id']}", json=body, headers={**self.headers, "If-Match": str(row["version"])}
        )

    def change(self, row: dict, **body) -> dict:
        response = self.patch(row, **body)
        assert response.status_code == 200, response.text
        return response.json()

    def delete(self, row: dict):
        return self.client.delete(f"{self.base}/{row['id']}", headers={**self.headers, "If-Match": str(row["version"])})


@pytest.fixture()
def dealership_id(client, engine) -> str:
    return _betrieb(client, engine)


@pytest.fixture(params=[False, True], ids=["by-token", "by-path"])
def presets(client, engine, dealership_id, request) -> Presets:
    return Presets(client, engine, dealership_id, in_path=request.param)


def test_a_new_betrieb_has_none_and_adds_its_own_at_the_end(presets):
    assert presets.items() == []

    first = presets.add(f"  {SCRATCH.replace(' ', '   ')} ", "600.00")
    presets.add(DENT)

    assert first == {"id": first["id"], "label": SCRATCH, "amount": "600.00", "sortIndex": 0, "version": 1}
    assert [(row["label"], row["amount"]) for row in presets.items()] == [(SCRATCH, "600.00"), (DENT, None)]


def test_both_addresses_answer_the_same_list(client, engine, dealership_id):
    by_token = Presets(client, engine, dealership_id, in_path=False)
    by_path = Presets(client, engine, dealership_id, in_path=True)
    by_token.add(SCRATCH, "600")
    by_path.add(DENT)

    assert by_token.items() == by_path.items()
    assert by_token.items()[0]["amount"] == "600.00"


def test_name_and_amount_change_and_the_amount_can_be_emptied(presets):
    row = presets.add(SCRATCH, "600.00")

    row = presets.change(row, label=f"{SCRATCH.upper()}", amount="650.5")
    assert (row["label"], row["amount"], row["version"]) == (SCRATCH.upper(), "650.50", 2)
    row = presets.change(row, amount=None)
    assert (row["label"], row["amount"], row["version"]) == (SCRATCH.upper(), None, 3)


@pytest.mark.parametrize(
    ("moved", "to", "expected"),
    [
        (0, 1, [DENT, SCRATCH, TYRES]),
        (2, 1, [SCRATCH, TYRES, DENT]),
        (2, 0, [TYRES, SCRATCH, DENT]),
        (0, 2, [DENT, TYRES, SCRATCH]),
        (0, 49, [DENT, TYRES, SCRATCH]),  # past the end is the end
    ],
)
def test_a_move_renumbers_the_others_and_leaves_their_versions(presets, moved, to, expected):
    rows = [presets.add(label) for label in (SCRATCH, DENT, TYRES)]

    presets.change(rows[moved], sortIndex=to)

    assert presets.labels() == expected
    versions = {row["label"]: row["version"] for row in presets.items()}
    assert versions == {label: 2 if label == rows[moved]["label"] else 1 for label in expected}


def test_a_removed_row_leaves_no_gap(presets):
    rows = [presets.add(label) for label in (SCRATCH, DENT, TYRES)]

    assert presets.delete(rows[1]).status_code == 204

    assert presets.labels() == [SCRATCH, TYRES]
    assert presets.delete(rows[1]).status_code == 404
    presets.add(DENT)
    assert presets.labels() == [SCRATCH, TYRES, DENT]


def test_a_stale_page_is_refused_and_a_neighbours_move_makes_none_stale(presets):
    first, second = presets.add(SCRATCH), presets.add(DENT)
    presets.change(first, sortIndex=1)

    for response in (presets.patch(first, amount="10"), presets.delete(first)):
        assert response.status_code == 409, response.text
        assert response.json()["error"]["details"]["currentVersion"] == 2
    presets.change(second, amount="10")  # renumbered by the move, still at the version the page read


@pytest.mark.parametrize("twin", ["Delle Tür", "delle tür", "  DELLE   TÜR ", "Delle Tu\u0308r"])
def test_a_name_is_there_once_however_it_is_typed(presets, twin):
    presets.add("Delle Tür")
    other = presets.add(SCRATCH)

    for response in (presets.post(label=twin), presets.patch(other, label=twin)):
        assert response.status_code == 409, response.text
        details = response.json()["error"]["details"]
        assert details == {"reason": "valuation_deduction_preset_label_taken", "field": "label"}
    assert presets.labels() == ["Delle Tür", SCRATCH]


@pytest.mark.parametrize("label", ["", "   ", "x" * 201, None])
def test_a_name_needs_one_to_200_characters(presets, label):
    row = presets.add("x" * 200)

    assert presets.post(label=label).status_code == 422
    assert presets.patch(row, label=label).status_code == 422


@pytest.mark.parametrize("amount", ["0", "0.00", "-1", "12.345", "10000000000.00", 600, "viel"])
def test_an_amount_is_above_zero_with_two_decimals_at_most(presets, amount):
    row = presets.add(SCRATCH)

    assert presets.post(label=DENT, amount=amount).status_code == 422
    assert presets.patch(row, amount=amount).status_code == 422
    assert presets.items()[0]["amount"] is None


@pytest.mark.parametrize("body", [{"sortIndex": -1}, {"sortIndex": 50}, {"sortIndex": None}, {"position": 1}])
def test_a_place_outside_the_list_and_an_unknown_field_are_refused(presets, body):
    assert presets.patch(presets.add(SCRATCH), **body).status_code == 422


def _fill(db_session, dealership_id: str, count: int) -> None:
    db_session.add_all(
        ValuationDeductionPreset(tenant_id=uuid.UUID(dealership_id), label=f"Abzug {n}", sort_index=n)
        for n in range(count)
    )
    db_session.commit()


def test_the_51st_row_is_refused(presets, db_session):
    _fill(db_session, presets.dealership_id, 49)
    presets.add("der fünfzigste")

    refused = presets.post(label="der einundfünfzigste")

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {"reason": "valuation_deduction_preset_limit", "limit": 50}


@ROW_LOCKS
def test_two_adds_at_49_rows_give_one_row_and_one_refusal(client, engine, db_session, dealership_id, monkeypatch):
    _fill(db_session, dealership_id, 49)
    presets = Presets(client, engine, dealership_id, in_path=False)
    reached, release, answers, errors = threading.Event(), threading.Event(), {}, []
    judge = deduction_presets._refuse_taken_label

    def pause(rows, label, **kwargs):
        judge(rows, label, **kwargs)
        if label == "erster":
            reached.set()
            hold_until_released(release)

    monkeypatch.setattr(deduction_presets, "_refuse_taken_label", pause)

    def add(label: str) -> None:
        try:
            answers[label] = presets.post(label=label)
        except Exception as error:  # noqa: BLE001 - read by the test, which fails with it
            errors.append(error)

    first = threading.Thread(target=add, args=("erster",), name="first")
    second = threading.Thread(target=add, args=("zweiter",), name="second")
    first.start()
    try:
        wait_until_paused(reached, first, errors, "the first add never held the list")
        second.start()
        wait_until_a_backend_waits_on_a_lock(engine)
    finally:
        release.set()
        first.join()
        if second.ident is not None:
            second.join()

    assert errors == []
    assert (answers["erster"].status_code, answers["zweiter"].status_code) == (201, 409)
    assert answers["zweiter"].json()["error"]["details"]["reason"] == "valuation_deduction_preset_limit"
    assert len(presets.labels()) == 50


def test_only_the_manager_writes_and_a_technician_does_not_read(presets):
    row = presets.add(SCRATCH, "600.00")
    manager = presets.headers
    for role in (role for role in CONFIGURABLE_READ_ROLES if role is not AccessRole.TECHNICIAN):
        presets.headers = _headers(presets.engine, presets.dealership_id, role)
        assert presets.items()[0]["amount"] == "600.00", role
        for response in (presets.post(label=DENT), presets.patch(row, amount="1"), presets.delete(row)):
            assert response.status_code == 403, (role, response.text)
    presets.headers = _headers(presets.engine, presets.dealership_id, AccessRole.TECHNICIAN)
    assert presets.client.get(presets.base, headers=presets.headers).status_code == 403
    presets.headers = manager
    assert presets.items() == [row]


@pytest.mark.parametrize("sister", [False, True], ids=["another-group", "same-group"])
@pytest.mark.parametrize("in_path", [False, True], ids=["by-token", "by-path"])
def test_another_betriebs_list_is_not_there(client, engine, db_session, dealership_id, in_path, sister):
    """Also inside a group whose Betriebe read each other's stock (ADR-029)."""
    presets = Presets(client, engine, dealership_id, in_path=in_path)
    row = presets.add(SCRATCH, "600.00")
    of_the_group = {}
    if sister:
        group = db_session.get(DealerGroup, dealer_group_of(dealership_id))
        group.group_read_enabled = True
        db_session.commit()
        of_the_group = {"dealerGroupId": str(group.id)}
    other_id = create_trading_dealership(client, legalName="Garage Anders AG", **of_the_group)
    assert (dealer_group_of(other_id) == dealer_group_of(dealership_id)) is sister
    other = Presets(client, engine, other_id, in_path=in_path)

    assert other.items() == []
    assert other.patch(row, amount="1").status_code == 404
    assert other.delete(row).status_code == 404
    if in_path:  # the first Betrieb's address, asked by the other's manager
        other.base = presets.base
        calls = (
            client.get(other.base, headers=other.headers),
            other.post(label=DENT),
            other.patch(row, amount="1"),
            other.delete(row),
        )
        assert [response.status_code for response in calls] == [404] * 4
    assert presets.items() == [row]


def test_without_the_module_there_is_no_list(engine, client, presets):
    row = presets.add(SCRATCH, "600.00")

    presets.headers = _headers(
        engine, presets.dealership_id, AccessRole.SALES, manager=True, entitlements={ModuleCode.AFTERSALES.value}
    )
    calls = (
        client.get(presets.base, headers=presets.headers),
        presets.post(label=DENT),
        presets.patch(row, amount="1"),
        presets.delete(row),
    )
    assert [response.status_code for response in calls] == [404] * 4


def test_staff_keep_the_list_by_the_betriebs_address_only(client, engine, dealership_id):
    staff = staff_session_headers(create_staff(client))
    by_path = Presets(client, engine, dealership_id, in_path=True)
    by_path.headers = staff

    row = by_path.add(SCRATCH, "600.00")

    assert by_path.change(row, amount="650.00")["amount"] == "650.00"
    # Their own token names Nexotec's tenant, which values no car.
    assert client.get(TOKEN, headers=staff).status_code == 404
    assert client.post(TOKEN, json={"label": DENT}, headers=staff).status_code == 404


def test_a_reader_without_prices_gets_the_names_without_amounts(client, engine, presets):
    presets.add(SCRATCH, "600.00")
    manager = presets.headers
    presets.headers = _headers(engine, presets.dealership_id, AccessRole.AUDITOR)
    shown = []
    for module in ("valuations", "stock", "sales"):
        stored = _set(client, presets.dealership_id, manager, "auditor", module, may_read=True, with_prices=False)
        assert stored.status_code == 200, stored.text
        shown.append([(row["label"], row["amount"]) for row in presets.items()])

    # The looser setting decides (ADR-370): withheld once Bestand, Verkauf and Bewertungen all are.
    assert shown == [[(SCRATCH, "600.00")], [(SCRATCH, "600.00")], [(SCRATCH, None)]]


def test_the_read_setting_of_bewertungen_closes_the_list(client, engine, presets):
    presets.add(SCRATCH)
    stored = _set(
        client, presets.dealership_id, presets.headers, "auditor", "valuations", may_read=False, with_prices=False
    )
    assert stored.status_code == 200, stored.text

    auditor = _headers(engine, presets.dealership_id, AccessRole.AUDITOR)
    assert client.get(presets.base, headers=auditor).status_code == 403


def test_every_write_is_audited_and_none_is_published(presets, db_session):
    facts = db_session.scalar(select(func.count()).select_from(OutboxMessage))
    row = presets.add(SCRATCH, "600.00")
    presets.add(DENT)
    row = presets.change(row, label="Kratzer", amount=None, sortIndex=1)
    row = presets.change(row, label="Kratzer", amount=None, sortIndex=1)  # nothing new: writes nothing
    assert row["version"] == 2
    presets.delete(row)

    rows = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.entity_id == uuid.UUID(row["id"]))
        .order_by(AuditEvent.created_at, AuditEvent.id)
    ).all()
    before = {"label": SCRATCH, "amount": "600.00", "sortIndex": 0}
    after = {"label": "Kratzer", "amount": None, "sortIndex": 1}
    assert [(entry.action, entry.before, entry.after) for entry in rows] == [
        ("deduction_preset_created", None, before),
        ("deduction_preset_changed", before, after),
        ("deduction_preset_deleted", after, None),
    ]
    assert {entry.entity_type for entry in rows} == {"valuation_deduction_preset"} and all(
        entry.actor_id for entry in rows
    )
    assert db_session.scalar(select(func.count()).select_from(OutboxMessage)) == facts


def test_a_retried_add_under_its_key_makes_one_row(presets):
    headers = {**presets.headers, "Idempotency-Key": str(uuid.uuid4())}
    answers = [presets.client.post(presets.base, json={"label": SCRATCH}, headers=headers) for _ in range(2)]

    assert [response.status_code for response in answers] == [201, 201]
    assert answers[0].json() == answers[1].json()
    assert presets.labels() == [SCRATCH]


def test_a_valuation_keeps_its_own_copy(client, presets, db_session):
    row = presets.add(SCRATCH, "600.00")
    body = {
        "vin": "WVWZZZCDZMW000001", "vehicleMake": "VW", "vehicleModel": "Golf", "providerValue": "9000.00", "finalOffer": "8400.00",
        "deductions": [{"label": row["label"], "amount": row["amount"]}],
    }  # fmt: skip
    created = client.post("/v1/valuations", json=body, headers=presets.headers)
    assert created.status_code == 201, created.text

    presets.change(row, label="Kratzer", amount="10.00")
    presets.delete({**row, "version": 2})

    valuation = client.get(f"/v1/valuations/{created.json()['id']}", headers=presets.headers).json()
    assert [(d["label"], d["amount"]) for d in valuation["deductions"]] == [(SCRATCH, "600.00")]
    assert not {column.name for column in ValuationDeduction.__table__.columns if "preset" in column.name}
