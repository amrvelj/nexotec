"""KAN-872, Anto's rulings of 24.12.2026 (ADR-370 as amended; Dealer Administration PRD, «Read access
per role»):

- Finanzen reads every figure: its cell is fixed at «darf lesen, mit Preisen» in every module,
  Werkstatt in full; a PUT of «ohne Preise» or «darf nicht lesen» is 422
  `finance_reads_every_figure`; its own state again stores nothing; the screen's read says
  `isFixed`. Platform migration `c8e4f1a2b7d9` audits and deletes the cells stored for it before.
- Q1 A, the two-role case: a person whose only open reading of a module is «ohne Preise» reads
  there and writes nothing (403); the session's `writableCapabilities` leaves those rows out.
- The refusal of «ohne Preise» for a role that writes the module no longer says «not yet».
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import uuid

import sqlalchemy as sa
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    ReadSetting,
    may_read,
    readable_modules,
    require_write,
    writable_capabilities,
)
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.models.role_read_access import RoleReadAccess
from tests.membership_support import bearer
from tests.platform.test_kan872_role_read_access import (
    _betrieb,
    _cell,
    _headers,
    _manager,
    _passes,
    _principal,
    _session,
    _set,
)
from tests.token_support import dealer_group_of

S, F, AU = AccessRole.SALES, AccessRole.FINANCE, AccessRole.AUDITOR
STOCK, SALES, VALUATIONS, WORKSHOP = ReadModule.STOCK, ReadModule.SALES, ReadModule.VALUATIONS, ReadModule.WORKSHOP
_CLOSED = ReadSetting(may_read=False, with_prices=False)
_WITHOUT = ReadSetting(may_read=True, with_prices=False)

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "platform"


def _migration():
    (path,) = sorted(_VERSIONS.glob("c8e4f1a2b7d9_*.py"))
    spec = importlib.util.spec_from_file_location("kan872_finance_reads_every_figure", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Finanzen reads every figure ---------------------------------------------------------------------


def test_finance_reads_every_module_with_prices_whatever_is_stored():
    stored = {(F, module): _CLOSED for module in (STOCK, SALES, VALUATIONS, WORKSHOP)}
    assert readable_modules(roles=frozenset({F}), is_dealer_manager=False, settings=stored) == {
        module: True for module in ReadModule
    }
    # Werkstatt in full: the planner and the purchase prices of parts, which the matrix keeps from it.
    for row in ("planner", "service_packages", "parts_purchase_prices", "service_orders"):
        assert may_read(row, roles=frozenset({F}), is_dealer_manager=False, settings=stored), row


def test_finance_cannot_be_set_ohne_preise_or_closed_and_its_cell_says_it_is_fixed(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)

    for module in ("stock", "sales", "valuations", "workshop"):
        for may, prices in ((True, False), (False, False)):
            refused = _set(client, dealership_id, manager, "finance", module, may_read=may, with_prices=prices)
            assert refused.status_code == 422, (module, may, refused.text)
            assert refused.json()["error"]["details"]["reason"] == "finance_reads_every_figure"
        same = _set(client, dealership_id, manager, "finance", module, may_read=True, with_prices=True)
        assert same.status_code == 200, same.text
        assert (same.json()["isFixed"], same.json()["isDefault"]) == (True, True)
        cell = _cell(client, dealership_id, manager, "finance", module)
        assert (cell["mayRead"], cell["withPrices"], cell["isPartial"], cell["isFixed"]) == (True, True, False, True)
    # Nothing was stored and nothing audited.
    session = _session(engine)
    try:
        assert session.scalars(select(RoleReadAccess).where(
            RoleReadAccess.dealership_id == uuid.UUID(dealership_id))).all() == []
        audited = [row for row in session.scalars(select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(dealership_id))).all() if "role_read_access" in (row.after or {})]
        assert audited == []
    finally:
        session.close()
    # Another role's cell is not fixed.
    assert _cell(client, dealership_id, manager, "auditor", "workshop")["isFixed"] is False

    # Werkstatt in full through the API: the planner's resources, which finance did not read before.
    finance = _headers(engine, dealership_id, F)
    planner = client.get(f"/v1/dealerships/{dealership_id}/planning/resources", headers=finance)
    assert planner.status_code == 200, planner.text
    assert client.get("/v1/service-orders", headers=finance).status_code == 200


def test_the_refusal_for_a_writer_no_longer_says_not_yet(client, engine):
    dealership_id = _betrieb(client, engine)
    refused = _set(client, dealership_id, _manager(engine, dealership_id), "sales", "sales",
                   may_read=True, with_prices=False)
    assert refused.status_code == 422
    body = refused.json()["error"]
    assert body["details"]["reason"] == "read_without_prices_writer"
    assert "not yet" not in body["message"]


def test_the_migration_audits_and_deletes_the_cells_stored_for_finance(client, engine):
    """Platform migration `c8e4f1a2b7d9`'s data step, run for real on seeded rows (a data step is
    proven by a run and a query, `migrations-scripts.md`). The schema allows the rows — the rule is
    the service's — so the step removes what was stored before it."""

    dealership_id = uuid.UUID(_betrieb(client, engine))
    with engine.begin() as conn:
        for role, module, may, prices in (("finance", "workshop", False, False), ("finance", "stock", True, False),
                                          ("auditor", "stock", True, False)):
            conn.execute(
                sa.text(
                    "INSERT INTO role_read_access (id, dealership_id, role, module, may_read, with_prices,"
                    " created_at, updated_at) VALUES (:id, :d, :role, :module, :may, :prices, now(), now())"
                ),
                {"id": uuid.uuid4(), "d": dealership_id, "role": role, "module": module, "may": may, "prices": prices},
            )
    with engine.begin() as conn:
        assert _migration().reset_finance_cells(conn) == 2
    with engine.begin() as conn:
        left = conn.execute(sa.text("SELECT role, module FROM role_read_access")).all()
        audits = conn.execute(
            sa.text(
                "SELECT entity_type, entity_id, tenant_id, actor_id, before, after, reason FROM audit_event"
                " WHERE action = 'role_read_access_reset' ORDER BY created_at, id"
            )
        ).mappings().all()
    assert [tuple(row) for row in left] == [("auditor", "stock")]  # another role's cell stays
    assert len(audits) == 2
    for audit in audits:
        before = audit["before"] if isinstance(audit["before"], dict) else json.loads(audit["before"])
        after = audit["after"] if isinstance(audit["after"], dict) else json.loads(audit["after"])
        assert (audit["entity_type"], audit["entity_id"], audit["tenant_id"], audit["actor_id"]) == (
            "dealership", dealership_id, dealership_id, None)
        assert before["role_read_access"]["role"] == "finance" and before["role_read_access"]["isDefault"] is False
        assert after["role_read_access"]["mayRead"] is True and after["role_read_access"]["withPrices"] is True
        assert audit["reason"] == "KAN-872: Finanzen reads every figure"
    assert {(json.loads(a["before"]) if not isinstance(a["before"], dict) else a["before"])["role_read_access"]["module"]
            for a in audits} == {"workshop", "stock"}
    with engine.begin() as conn:  # run twice: nothing left, nothing written
        assert _migration().reset_finance_cells(conn) == 0


# --- the two-role case (Q1 A) ----------------------------------------------------------------------


def test_who_reads_a_module_only_ohne_preise_writes_nothing_there():
    """A reader role «ohne Preise» beside a writer role whose cell is closed: the gate of a write of
    the module refuses, the session drops the row; with prices in either role it passes again."""

    both = _principal(S, AU)
    gate = require_write("sales_offers")
    two_roles = {(AU, SALES): _WITHOUT, (S, SALES): _CLOSED}
    assert _passes(gate, both, {}) is True  # red first: by default the seller writes the offer
    assert _passes(gate, both, two_roles) is False
    assert "sales_offers" not in writable_capabilities(roles=both.roles, is_dealer_manager=False, settings=two_roles)
    assert "sales_offers" in writable_capabilities(roles=both.roles, is_dealer_manager=False, settings={})
    # A write of another module is untouched; the manager always writes.
    assert _passes(require_write("stock_items"), _principal(AccessRole.INVENTORY, AU), two_roles) is True
    assert _passes(gate, _principal(S, AU, manager=True), two_roles) is True
    # A write outside the four modules never asks the setting.
    assert _passes(require_write("contacts"), both, two_roles) is True


def _token(user: dict, engine, *roles: AccessRole) -> dict[str, str]:
    session = _session(engine)
    try:
        version = session.get(Dealership, uuid.UUID(user["dealershipId"])).entitlements_version
    finally:
        session.close()
    return bearer(create_access_token(
        user_id=uuid.UUID(user["id"]),
        tenant_id=uuid.UUID(user["dealershipId"]),
        group_id=dealer_group_of(user["dealershipId"]),
        roles=frozenset(roles),
        is_dealer_manager=False,
        entitlements={m.value for m in ModuleCode},
        entitlements_version=version,
    ))


def test_a_save_by_a_person_reading_verkauf_only_ohne_preise_is_403_and_erases_nothing(client, engine):
    from tests.identity_support import create_dealership, create_user
    from tests.platform.test_user_deactivation import _as, _offer_for

    dealership_id = create_dealership(client)
    seller = create_user(client, dealership_id, firstName="Sara", lastName="Seller")
    offer = _offer_for(client, seller)
    priced = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={"vehicleSource": "manual", "vehicleLabel": "Škoda Octavia", "manualBasePrice": "30000.00"},
        headers={**_as(seller), "If-Match": str(offer["version"])},
    )
    assert priced.status_code == 200, priced.text

    manager = _manager(engine, dealership_id)
    assert _set(client, dealership_id, manager, "auditor", "sales", may_read=True, with_prices=False).status_code == 200
    assert _set(client, dealership_id, manager, "sales", "sales", may_read=False, with_prices=False).status_code == 200
    both = _token(seller, engine, S, AU)

    read = client.get(f"/v1/sales/offers/{offer['id']}", headers=both)
    assert read.status_code == 200, read.text  # reads, «ohne Preise»
    saved = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={"manualBasePrice": "1.00"},
        headers={**both, "If-Match": str(priced.json()["version"])},
    )
    assert saved.status_code == 403, saved.text
    assert "without prices" in saved.json()["error"]["message"]
    me = client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller, manager=True)).json()
    assert me["version"] == priced.json()["version"] and me["grossPrice"] == priced.json()["grossPrice"]

    # The seller's cell back to its default: the save goes through again.
    assert client.delete(f"/v1/dealerships/{dealership_id}/read-access/sales/sales", headers=manager).status_code == 200
    again = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={"manualBasePrice": "31000.00"},
        headers={**both, "If-Match": str(priced.json()["version"])},
    )
    assert again.status_code == 200, again.text
