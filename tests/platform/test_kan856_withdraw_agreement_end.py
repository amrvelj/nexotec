"""KAN-856 (Anto, option A, 2026-11-30): withdrawing a scheduled agreed rate
that a later live end would be left ending nothing asks what becomes of that
end — kept, or withdrawn with it in one transaction (each row audited). An
end that still ends an earlier live rate is never asked about."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError
from app.core.money import PriceEntry
from app.platform.organisation.models.labour_rate import LabourRateAgreement, LabourRateAgreementKind
from app.platform.organisation.services import labour_rates as rates
from app.platform.organisation.services import setting_store as store
from app.platform.organisation.services.labour_rate_settings import RATES_ENTERED_KEY
from tests.identity_support import create_dealership

TODAY = dt.date(2026, 11, 25)
JAN = dt.date(2027, 1, 1)
MAR = dt.date(2027, 3, 1)
JUN = dt.date(2027, 6, 1)


@pytest.fixture()
def betrieb(client, db_session):
    dealership_id = uuid.UUID(create_dealership(client))
    version = store.get_slot(db_session, dealership_id=dealership_id, location_id=None, key=RATES_ENTERED_KEY).version
    store.change_setting(
        db_session, dealership_id=dealership_id, location_id=None, key=RATES_ENTERED_KEY, value="net",
        expected_version=version, actor_id=None,
    )
    db_session.commit()
    return dealership_id


@pytest.fixture()
def category(db_session, betrieb):
    row = rates.create_category(db_session, dealership_id=betrieb, name="Mechanik", name_translations=None, actor_id=None)
    db_session.commit()
    return row


def _agreement(db, dealership_id, category, contact_id, valid_from, kind=LabourRateAgreementKind.RATE):
    is_rate = kind is LabourRateAgreementKind.RATE
    row = rates.create_agreement(
        db, dealership_id=dealership_id, contact=rates.AgreementContact(id=contact_id, label="Helvetia"),
        category_id=category.id, kind=kind, valid_from=valid_from,
        amount=Decimal("140.00") if is_rate else None, entered=PriceEntry.NET if is_rate else None,
        actor_id=None, on=TODAY,
    )
    db.commit()
    return row


def _withdraw(db, dealership_id, row, withdraw_end=None, end_id=None):
    result = rates.withdraw_agreement(
        db, dealership_id=dealership_id, agreement_id=row.id, expected_version=row.version,
        actor_id=None, withdraw_end=withdraw_end, end_id=end_id, on=TODAY,
    )
    db.commit()
    return result


def _withdrawn(db, row_id) -> bool:
    return db.scalar(select(LabourRateAgreement.withdrawn_at).where(LabourRateAgreement.id == row_id)) is not None


def _withdraw_audits(db, row_id) -> int:
    return len(
        db.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_type == "labour_rate_agreement", AuditEvent.entity_id == row_id,
                AuditEvent.action == "withdraw",
            )
        ).all()
    )


def test_without_a_choice_a_lone_end_is_named_and_nothing_is_withdrawn(db_session, betrieb, category):
    insurer = uuid.uuid4()
    rate = _agreement(db_session, betrieb, category, insurer, JAN)
    end = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    with pytest.raises(ConflictError) as caught:
        _withdraw(db_session, betrieb, rate)
    db_session.rollback()
    details = caught.value.details
    assert details["reason"] == "labour_rate_agreement_end_follows"
    assert (details["endId"], details["endValidFrom"]) == (str(end.id), JUN.isoformat())
    assert not _withdrawn(db_session, rate.id)
    assert not _withdrawn(db_session, end.id)


def test_the_lone_end_is_kept_when_asked_to(db_session, betrieb, category):
    insurer = uuid.uuid4()
    rate = _agreement(db_session, betrieb, category, insurer, JAN)
    end = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    _withdraw(db_session, betrieb, rate, withdraw_end=False, end_id=end.id)
    assert _withdrawn(db_session, rate.id)
    assert not _withdrawn(db_session, end.id)
    assert (_withdraw_audits(db_session, rate.id), _withdraw_audits(db_session, end.id)) == (1, 0)


def test_the_lone_end_is_withdrawn_with_the_rate_both_audited(db_session, betrieb, category):
    insurer = uuid.uuid4()
    rate = _agreement(db_session, betrieb, category, insurer, JAN)
    end = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    _withdraw(db_session, betrieb, rate, withdraw_end=True, end_id=end.id)
    assert _withdrawn(db_session, rate.id)
    assert _withdrawn(db_session, end.id)
    assert (_withdraw_audits(db_session, rate.id), _withdraw_audits(db_session, end.id)) == (1, 1)


def test_an_end_that_still_ends_an_earlier_live_rate_is_never_asked_about(db_session, betrieb, category):
    insurer = uuid.uuid4()
    earlier = _agreement(db_session, betrieb, category, insurer, JAN)
    later = _agreement(db_session, betrieb, category, insurer, MAR)
    end = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    # Withdrawing the March rate leaves the January one for the end to end: no 409.
    _withdraw(db_session, betrieb, later)
    assert _withdrawn(db_session, later.id)
    assert not _withdrawn(db_session, end.id)
    assert not _withdrawn(db_session, earlier.id)


def test_a_choice_never_withdraws_an_end_that_still_ends_something(db_session, betrieb, category):
    insurer = uuid.uuid4()
    _agreement(db_session, betrieb, category, insurer, JAN)
    later = _agreement(db_session, betrieb, category, insurer, MAR)
    end = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    _withdraw(db_session, betrieb, later, withdraw_end=True)
    assert not _withdrawn(db_session, end.id)


def test_an_end_already_left_alone_by_a_later_rate_is_not_this_rates_business(db_session, betrieb, category):
    # Rate Jan, end Mar, rate Jun: the March end ends the January rate; withdrawing June asks nothing.
    insurer = uuid.uuid4()
    _agreement(db_session, betrieb, category, insurer, JAN)
    end = _agreement(db_session, betrieb, category, insurer, MAR, LabourRateAgreementKind.END)
    june = _agreement(db_session, betrieb, category, insurer, JUN)
    _withdraw(db_session, betrieb, june)
    assert _withdrawn(db_session, june.id)
    assert not _withdrawn(db_session, end.id)


def test_withdrawing_an_end_or_a_rate_without_a_later_end_asks_nothing(db_session, betrieb, category):
    insurer = uuid.uuid4()
    rate = _agreement(db_session, betrieb, category, insurer, JAN)
    end = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    _withdraw(db_session, betrieb, end)
    assert _withdrawn(db_session, end.id)
    _withdraw(db_session, betrieb, db_session.get(LabourRateAgreement, rate.id))
    assert _withdrawn(db_session, rate.id)


def test_another_contacts_end_is_not_this_agreements(db_session, betrieb, category):
    insurer, fleet = uuid.uuid4(), uuid.uuid4()
    rate = _agreement(db_session, betrieb, category, insurer, JAN)
    _agreement(db_session, betrieb, category, fleet, JAN)
    other_end = _agreement(db_session, betrieb, category, fleet, JUN, LabourRateAgreementKind.END)
    _withdraw(db_session, betrieb, rate)
    assert not _withdrawn(db_session, other_end.id)


def test_a_choice_for_another_end_than_the_one_shown_is_asked_again(db_session, betrieb, category):
    # The user was shown the June end; meanwhile it was withdrawn and a September end entered.
    insurer = uuid.uuid4()
    rate = _agreement(db_session, betrieb, category, insurer, JAN)
    shown = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    _withdraw(db_session, betrieb, shown)
    now = _agreement(db_session, betrieb, category, insurer, dt.date(2027, 9, 1), LabourRateAgreementKind.END)
    with pytest.raises(ConflictError) as caught:
        rates.withdraw_agreement(
            db_session, dealership_id=betrieb, agreement_id=rate.id, expected_version=rate.version,
            actor_id=None, withdraw_end=True, end_id=shown.id, on=TODAY,
        )
    db_session.rollback()
    assert caught.value.details["reason"] == "labour_rate_agreement_end_follows"
    assert caught.value.details["endId"] == str(now.id)
    assert not _withdrawn(db_session, rate.id)
    assert not _withdrawn(db_session, now.id)
    # Answering for the end now named goes through.
    rates.withdraw_agreement(
        db_session, dealership_id=betrieb, agreement_id=rate.id, expected_version=rate.version,
        actor_id=None, withdraw_end=True, end_id=now.id, on=TODAY,
    )
    db_session.commit()
    assert _withdrawn(db_session, rate.id) and _withdrawn(db_session, now.id)


def test_a_choice_that_names_no_end_is_asked_again(db_session, betrieb, category):
    insurer = uuid.uuid4()
    rate = _agreement(db_session, betrieb, category, insurer, JAN)
    end = _agreement(db_session, betrieb, category, insurer, JUN, LabourRateAgreementKind.END)
    with pytest.raises(ConflictError) as caught:
        _withdraw(db_session, betrieb, rate, withdraw_end=True)
    db_session.rollback()
    assert (caught.value.details["reason"], caught.value.details["endId"]) == ("labour_rate_agreement_end_follows", str(end.id))
    assert not _withdrawn(db_session, rate.id) and not _withdrawn(db_session, end.id)
