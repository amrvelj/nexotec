"""KAN-1378 (HO-04) — what else reads and moves a contract's registration: the contact merge and the
nightly label job (the keeper), the data export, and the nightly reconciliation, whose SQL works out
«Papiere offen» as the deal projection does. Postgres lane (ADR-011)."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import create_engine, insert, select, update

from app.core.export import ExportScope
from app.core.reconciliation import find_orphans, find_rows_in_state
from app.sales import reconciliation
from app.sales.models.contract import ContractStatus, FinancingKind, SalesContract
from app.sales.models.contract_registration import (
    RegistrationMode,
    RegistrationPointCode,
    RegistrationPointState,
    SalesContractRegistration,
    SalesContractRegistrationPoint,
)
from app.sales.models.deal import SalesDeal
from app.sales.public import oldest_contact_label_age_seconds, refresh_contact_labels
from app.sales.services.data_export import SalesExporter
from app.sales.services.deal_projection import upsert_deal_projection
from tests.migration_support import migrated_copy, run_alembic
from tests.sales.test_kan1376_contract_deposit import _signed
from tests.sales.test_kan1378_contract_registration import _edit, _get, _group_of, _ok
from tests.sales.test_sales_contact_merged_consumer import _contact, _deliver, _merge
from tests.sales.test_sales_idempotency import app_sessions_on_the_test_engine  # noqa: F401 - used by name

pytestmark = pytest.mark.usefixtures("app_sessions_on_the_test_engine")


def _with_keeper(client, db_session, name: str = "Nora"):
    contract_id, headers = _signed(client, db_session)
    tenant_id, group_id, _ = _group_of(db_session, contract_id)
    keeper = _contact(db_session, group_id, tenant_id, name)
    _ok(_edit(client, contract_id, headers, 0, keeperContactId=str(keeper.id)))
    return contract_id, headers, keeper, group_id


def _registration(db_session, contract_id) -> SalesContractRegistration:
    db_session.expire_all()
    return db_session.scalars(
        select(SalesContractRegistration).where(SalesContractRegistration.contract_id == contract_id)
    ).one()


def _reported(db_session, label: str) -> set[uuid.UUID]:
    db_session.expire_all()
    check = next(c for c in reconciliation.CHECKS if c.label == label)
    find = find_orphans if hasattr(check, "source_fk_column") else find_rows_in_state
    return {row_id for row_id, _ in find(db_session, check)}


# --- the keeper follows its contact ---------------------------------------------------------------


def test_a_merged_keeper_moves_to_the_survivor_with_its_name(client, db_session):
    contract_id, headers, keeper, group_id = _with_keeper(client, db_session)
    survivor = _contact(db_session, group_id, _registration(db_session, contract_id).tenant_id, "Bleibt")
    message = _merge(db_session, duplicate_id=keeper.id, survivor_id=survivor.id, group_id=group_id)
    label = "sales_contract_registration.keeper_contact_id names a merged contact"
    keeper.updated_at = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)  # past outbox lag
    db_session.commit()
    row_id = _registration(db_session, contract_id).id
    assert row_id in _reported(db_session, label)

    assert _deliver(db_session, message) is True
    moved = _get(client, contract_id, headers)
    assert (moved["keeperContactId"], moved["keeperLabel"], moved["version"]) == (str(survivor.id), "Bleibt Keller", 1)
    assert row_id not in _reported(db_session, label)


@pytest.mark.parametrize(
    ("duplicate", "survivor", "kept"), [("keeper", "buyer", False), ("buyer", "keeper", False), ("buyer", "third", True)]
)
def test_a_keeper_who_turns_out_to_be_the_buyer_is_no_longer_a_differing_one(
    client, db_session, duplicate, survivor, kept
):
    """No keeper means that the buyer is the keeper; naming the buyer by hand is refused."""

    contract_id, headers, keeper, group_id = _with_keeper(client, db_session)
    tenant_id, _, buyer_id = _group_of(db_session, contract_id)
    people = {"keeper": keeper.id, "buyer": buyer_id, "third": _contact(db_session, group_id, tenant_id, "Dritte").id}
    message = _merge(db_session, duplicate_id=people[duplicate], survivor_id=people[survivor], group_id=group_id)
    assert _deliver(db_session, message) is True

    assert db_session.get(SalesContract, contract_id).contact_id == people[survivor]
    row = _registration(db_session, contract_id)
    assert (row.keeper_contact_id, row.keeper_label) == ((keeper.id, "Nora Keller") if kept else (None, None))
    assert (row.keeper_label_refreshed_at is None) is not kept
    assert _get(client, contract_id, headers)["version"] == 1


def test_a_renamed_keeper_is_followed_within_a_day_on_a_signed_contract(client, db_session):
    contract_id, headers, keeper, _ = _with_keeper(client, db_session)
    stale = dt.datetime.now(dt.UTC) - dt.timedelta(hours=30)
    row = _registration(db_session, contract_id)
    row.keeper_label_refreshed_at = stale
    row.updated_at = stale
    db_session.commit()
    assert oldest_contact_label_age_seconds(db_session) >= 29 * 3600

    # An unchanged name is only stamped: the row did not change.
    refresh_contact_labels(db_session)
    row = _registration(db_session, contract_id)
    assert row.keeper_label_refreshed_at > stale and row.updated_at == stale

    keeper.last_name = "Neu"
    db_session.commit()
    assert refresh_contact_labels(db_session) == 1
    renamed = _get(client, contract_id, headers)
    assert (renamed["keeperLabel"], renamed["version"]) == ("Nora Neu", 1)


def test_the_export_carries_both_tables_and_names_the_keeper(client, db_session):
    contract_id, _, keeper, group_id = _with_keeper(client, db_session)
    exporter = SalesExporter()
    assert {"sales_contract_registration", "sales_contract_registration_point"} <= {
        exported.table.name for exported in exporter.exported_tables()
    }
    scope = ExportScope(dealership_id=db_session.get(SalesContract, contract_id).tenant_id, group_id=group_id)
    assert keeper.id in exporter.references(db_session, scope)["contact"]


# --- the reconciliation -----------------------------------------------------------------------------


def _points(contract: SalesContract, **states: str) -> list[SalesContractRegistrationPoint]:
    return [
        SalesContractRegistrationPoint(
            tenant_id=contract.tenant_id, contract_id=contract.id,
            code=RegistrationPointCode(code), state=RegistrationPointState(state),
        )
        for code, state in states.items()
    ]


DONE = {"insurance": "done", "papers_in": "not_applicable", "plates": "done", "new_registration_doc": "done"}


@pytest.mark.parametrize(
    ("mode", "leasing", "points", "is_open"),
    [
        (None, False, {}, True),
        (None, False, DONE, False),
        (None, False, {**DONE, "plates": "open"}, True),
        (None, False, {**DONE, "mfk": "open"}, True),
        (None, False, {**DONE, "mfk": "done"}, False),
        (None, True, DONE, True),
        (None, True, {**DONE, "code_178": "done"}, False),
        ("garage", False, DONE, False),
        ("buyer", False, DONE, True),
        ("buyer", True, {"buyer_papers_given": "done", "mfk": "open"}, False),
        ("none", True, {}, False),
    ],
)
def test_the_nightly_check_works_out_open_papers_as_the_list_does(client, db_session, mode, leasing, points, is_open):
    contract_id, _ = _signed(client, db_session)
    contract = db_session.get(SalesContract, contract_id)
    contract.financing = FinancingKind.LEASING if leasing else None
    if mode is not None:
        db_session.add(
            SalesContractRegistration(tenant_id=contract.tenant_id, contract_id=contract.id, mode=RegistrationMode(mode))
        )
    db_session.add_all(_points(contract, **points))
    db_session.commit()
    deal = upsert_deal_projection(db_session, contract=contract)
    db_session.commit()
    assert deal is not None and deal.papers_open is is_open
    deal_id = deal.id

    def reported() -> bool:
        db_session.expire_all()
        return any(
            (deal_id, deal_id) in find_rows_in_state(db_session, check) for check in reconciliation.deal_row_checks()
        )

    assert reported() is False
    db_session.execute(update(SalesDeal).where(SalesDeal.id == deal_id).values(papers_open=not is_open))
    db_session.commit()
    assert reported() is True


def test_an_unsigned_contracts_row_with_open_papers_is_reported(client, db_session):
    contract_id, _ = _signed(client, db_session)
    contract = db_session.get(SalesContract, contract_id)
    contract.status = ContractStatus.PENDING
    deal = upsert_deal_projection(db_session, contract=contract)
    db_session.commit()
    assert deal is not None and deal.papers_open is False
    checks = reconciliation.deal_row_checks()
    assert all((deal.id, deal.id) not in find_rows_in_state(db_session, check) for check in checks)


def test_stray_rows_beside_no_contract_are_reported(db_session):
    registration = SalesContractRegistration(
        tenant_id=uuid.uuid4(), contract_id=uuid.uuid4(), keeper_contact_id=uuid.uuid4(), keeper_label="Niemand"
    )
    point = SalesContractRegistrationPoint(
        tenant_id=uuid.uuid4(), contract_id=uuid.uuid4(), code=RegistrationPointCode.PLATES,
        state=RegistrationPointState.DONE, closed_by=uuid.uuid4(),
    )
    db_session.add_all([registration, point])
    db_session.commit()
    for row, labels in (
        (registration, ["sales_contract_registration names no contract of its dealership",
                        "sales_contract_registration.tenant_id -> dealership.id",
                        "sales_contract_registration.keeper_contact_id -> contact.id"]),
        (point, ["sales_contract_registration_point names no contract of its dealership",
                 "sales_contract_registration_point.tenant_id -> dealership.id",
                 "sales_contract_registration_point.closed_by -> user.id"]),
    ):
        for label in labels:
            assert row.id in _reported(db_session, label), label


def test_a_keeper_of_another_group_is_reported(client, db_session):
    contract_id, _, _, _ = _with_keeper(client, db_session)
    row = _registration(db_session, contract_id)
    label = "sales_contract_registration.keeper_contact_id names a contact outside its dealership's group"
    foreign = _contact(db_session, uuid.uuid4(), uuid.uuid4(), "Fremd")
    row.keeper_contact_id = foreign.id
    db_session.commit()
    assert row.id in _reported(db_session, label)


# --- the migration ----------------------------------------------------------------------------------


def test_the_migration_marks_the_contracts_signed_before_it_and_its_downgrade_runs():
    rows = {
        ("contract", "confirmed"): True, ("contract", "invoiced"): True,
        ("contract", "pending"): False, ("contract", "cancelled"): False, ("offer", "open"): False,
    }
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                conn.execute(insert(SalesDeal), [
                    {"id": uuid.uuid4(), "tenant_id": uuid.uuid4(), "entity_type": entity, "status": status, "number": f"N-{n}"}
                    for n, (entity, status) in enumerate(rows)
                ])
            run_alembic(url, "downgrade", "551b85fedc98").expect_ok()
            run_alembic(url, "upgrade", "heads").expect_ok()
            with engine.connect() as conn:
                marked = conn.execute(select(SalesDeal.entity_type, SalesDeal.status, SalesDeal.papers_open)).all()
        finally:
            engine.dispose()
    assert {(entity, status): is_open for entity, status, is_open in marked} == rows
