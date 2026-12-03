"""KAN-928 PR-1b (Anto, 2026-12-03: «if a valuation is tied to a contract
then we have a contact behind it — we should map once it's here»).

A signed contract's buyer becomes the contact of its trade-in valuation when
the valuation names none — at the signing, never before, so a confirmation
that fails leaves nothing behind. One that names a contact keeps it
(KAN-929 Q1). `scripts/backfill_valuation_contact_from_signed_contract.py`
gives the valuations of contracts signed before this their buyer. On
Postgres.
"""

import uuid

from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.sales.services.contract import confirm_contract
from app.valuation.models.valuation import Valuation
from scripts.backfill_valuation_contact_from_signed_contract import backfill
from tests.sales.test_sales_lifecycle_reservation import _contact, _session_factory
from tests.sales.test_sales_trade_in_valuation_use import _dealership, _trade_in_contract, _valuation


def _confirm(db_session, engine, contract, group_id):
    return confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine)
    )


def _reload(db_session, valuation_id) -> Valuation:
    db_session.expire_all()
    return db_session.get(Valuation, valuation_id)


def test_signing_hands_the_buyer_to_a_walk_in_valuation(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    assert valuation.contact_id is None
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)
    version = valuation.version

    signed = _confirm(db_session, engine, contract, group_id)

    stored = _reload(db_session, valuation.id)
    assert stored.contact_id == signed.contact_id
    assert stored.contact_label == signed.contact_label == "Didier Perrin"
    assert stored.version == version + 2  # mark_used, then the handover
    audit = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == valuation.id, AuditEvent.action == "valuation_contact_from_contract"
        )
    ).one()
    assert audit.after == {"contactId": str(signed.contact_id)}
    assert signed.contract_number in (audit.reason or "")


def test_a_valuation_that_names_a_contact_keeps_it(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    own = _contact(db_session, group_id)
    valuation = _valuation(db_session, dealership.id, group_id)
    valuation.contact_id, valuation.contact_label = own.id, "Eigener Kontakt"
    db_session.commit()
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)

    signed = _confirm(db_session, engine, contract, group_id)

    stored = _reload(db_session, valuation.id)
    assert signed.contact_id != own.id
    assert stored.contact_id == own.id and stored.contact_label == "Eigener Kontakt"


def test_a_pending_contract_hands_nothing_over(db_session, engine):
    """Only the signing does: a contract that is merely pending names a
    buyer who may still change."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)

    _trade_in_contract(db_session, dealership.id, group_id, valuation)

    assert _reload(db_session, valuation.id).contact_id is None


def _signed_without_handover(db_session, engine, dealership, group_id, valuation):
    """A contract signed before PR-1b: signed, the valuation still naming nobody."""

    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)
    signed = _confirm(db_session, engine, contract, group_id)
    stored = _reload(db_session, valuation.id)
    stored.contact_id = stored.contact_label = None
    db_session.commit()
    return signed


def test_the_backfill_dry_runs_then_takes_the_buyer_once(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    signed = _signed_without_handover(db_session, engine, dealership, group_id, valuation)
    factory = _session_factory(engine)

    dry = backfill(db_session, commit=False, session_factory=factory)
    assert [(v, c) for v, c, _n in dry.taken] == [(valuation.id, signed.contact_id)]
    assert _reload(db_session, valuation.id).contact_id is None

    real = backfill(db_session, commit=True, session_factory=factory)
    assert len(real.taken) == 1
    assert _reload(db_session, valuation.id).contact_id == signed.contact_id

    again = backfill(db_session, commit=True, session_factory=factory)
    assert again.taken == [] and again.ambiguous == [] and again.no_buyer == []


def test_the_backfill_leaves_two_buyers_for_a_person(db_session, engine):
    """One valuation may back several contracts (Anto, 2026-09-29): with two
    different buyers, nobody is picked."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    first = _signed_without_handover(db_session, engine, dealership, group_id, valuation)
    second = _signed_without_handover(db_session, engine, dealership, group_id, valuation)
    assert first.contact_id != second.contact_id

    report = backfill(db_session, commit=True, session_factory=_session_factory(engine))

    assert report.taken == []
    assert [(v, sorted(n)) for v, n in report.ambiguous] == [
        (valuation.id, sorted([first.contract_number, second.contract_number]))
    ]
    assert _reload(db_session, valuation.id).contact_id is None


def test_a_failing_handover_keeps_the_signed_row(db_session, engine):
    """The signed carry commits first; a failure taking the buyer is logged
    and costs nothing else (the backfill repairs it)."""

    from unittest.mock import patch

    from app.valuation.models.contract_carry import ContractCarryState, ValuationContractCarry

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)

    with patch("app.valuation.services.contract_carry.take_buyer_as_contact", side_effect=RuntimeError("boom")):
        signed = _confirm(db_session, engine, contract, group_id)

    db_session.expire_all()
    row = db_session.scalars(
        select(ValuationContractCarry).where(
            ValuationContractCarry.valuation_id == valuation.id, ValuationContractCarry.contract_id == signed.id
        )
    ).one()
    assert row.state == ContractCarryState.SIGNED
    assert _reload(db_session, valuation.id).contact_id is None


def test_reconciliation_reports_a_signed_valuation_without_its_buyer(db_session, engine):
    """Rule 10: a handover that failed (or a contract signed before KAN-928)
    is reported, past the grace; a valuation with its buyer is not."""

    import datetime as dt

    from app.core.reconciliation import find_rows_in_state
    from app.valuation import reconciliation as valuation_reconciliation
    from app.valuation.models.contract_carry import ValuationContractCarry

    check = next(
        c for c in valuation_reconciliation.CHECKS
        if getattr(c, "label", "") == "valuation naming no contact although a signed contract carries it"
    )
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    handed = _valuation(db_session, dealership.id, group_id)
    _confirm(db_session, engine, _trade_in_contract(db_session, dealership.id, group_id, handed)[0], group_id)
    missed = _valuation(db_session, dealership.id, group_id)
    _signed_without_handover(db_session, engine, dealership, group_id, missed)
    assert find_rows_in_state(db_session, check) == []  # inside the grace

    for row in db_session.scalars(select(ValuationContractCarry)):
        row.updated_at = row.updated_at - dt.timedelta(hours=2)
    db_session.commit()

    assert find_rows_in_state(db_session, check) == [(missed.id, missed.id)]


def test_kontakt_zuordnen_waits_for_an_open_contracts_signing(client, db_session, engine):
    """Anto, 2026-12-03 (option 1): while an open contract carries the
    valuation, «Kontakt zuordnen» is refused — its contact comes from that
    contract at signing. The read says so first (`hasPendingContract`)."""

    from app.core.auth import AccessRole, create_access_token

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _valuation(db_session, dealership.id, group_id)
    other = _contact(db_session, group_id)
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)
    headers = {
        "Authorization": "Bearer "
        + create_access_token(
            user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=group_id, roles=frozenset({AccessRole.SALES})
        )
    }

    read = client.get(f"/v1/valuations/{valuation.id}", headers=headers).json()
    assert read["hasPendingContract"] is True and read["hasSignedContract"] is False

    refused = client.post(
        f"/v1/valuations/{valuation.id}/contact",
        json={"contactId": str(other.id)},
        headers={**headers, "If-Match": str(read["version"])},
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["reason"] == "open_contract_carries_it"
    assert _reload(db_session, valuation.id).contact_id is None

    # At signing the buyer arrives, as PR-1b hands it over.
    signed = _confirm(db_session, engine, contract, group_id)
    assert _reload(db_session, valuation.id).contact_id == signed.contact_id
    after = client.get(f"/v1/valuations/{valuation.id}", headers=headers).json()
    assert after["hasPendingContract"] is False and after["hasSignedContract"] is True
