"""KAN-1777 (HO-14; ADR-408 (f)) — the handover trial's route: a sample arrives piece by piece, and
the server keeps a count and a hash per sample, per signed-in user, for seven days. Nothing sent
twice counts twice. Removed with the trial. Postgres lane (ADR-011).
"""

import datetime as dt
import hashlib
import uuid

import pytest
from sqlalchemy import func, select, update

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.sales.api import handover_trial as api
from app.sales.models.handover_trial import SalesHandoverTrialSample
from app.sales.services import handover_trial
from tests.token_support import dealer_group_of

SAMPLES = "/v1/sales/handover-trial/samples"
REPORT = {
    "browser": "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X)",
    "installed": False,
    "persisted": None,
    "savedAt": "2026-12-27T20:00:00Z",
    "sentBy": "button",
    "savedInThisLoad": True,
    "openings": ["2026-12-27T19:59:00Z"],
    "damagedParts": [],
    "steps": {"1": True, "2": False},
}


def _headers(tenant_id: uuid.UUID, user_id: uuid.UUID, role: AccessRole = AccessRole.SALES, **flags) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)), roles=frozenset({role}), **flags
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def caller() -> dict[str, str]:
    return _headers(uuid.uuid4(), uuid.uuid4())


def _open(client, headers, sample_id: str, key: str | None = None, **report):
    keyed = {"Idempotency-Key": key} if key else {}
    return client.post(SAMPLES, json={"id": sample_id, "report": REPORT | report}, headers={**headers, **keyed})


def _send(client, headers, sample_id: str, piece: str, data: bytes, key: str | None = None):
    keyed = {"Idempotency-Key": key} if key else {}
    return client.post(
        f"{SAMPLES}/{sample_id}/pieces/{piece}",
        content=data,
        headers={**headers, "Content-Type": "application/octet-stream", **keyed},
    )


def _rows(db_session) -> list[SalesHandoverTrialSample]:
    db_session.expire_all()
    return list(db_session.scalars(select(SalesHandoverTrialSample)))


def test_a_sample_is_kept_as_a_count_and_a_hash_never_its_content(client, db_session, caller):
    sample_id = str(uuid.uuid4())
    opened = _open(client, caller, sample_id)
    assert opened.status_code == 200, opened.text
    assert opened.json()["pieceCount"] == 0
    assert opened.json()["receivedAt"] is None

    photo = b"\xff\xd8\xff\x00photo"
    _send(client, caller, sample_id, "photo-1.0", photo)
    receipt = _send(client, caller, sample_id, "entries.0", b"[1]").json()

    expected = "\n".join(
        [f"entries.0:{hashlib.sha256(b'[1]').hexdigest()}", f"photo-1.0:{hashlib.sha256(photo).hexdigest()}"]
    )
    assert receipt["pieceCount"] == 2
    assert receipt["hash"] == hashlib.sha256(expected.encode()).hexdigest()
    assert receipt["sampleCount"] == 1
    assert receipt["receivedAt"] is not None
    [row] = _rows(db_session)
    assert row.pieces == {
        "entries.0": hashlib.sha256(b"[1]").hexdigest(), "photo-1.0": hashlib.sha256(photo).hexdigest(),
    }
    assert row.report == REPORT


def test_the_same_key_twice_stores_once_and_answers_the_same(client, db_session, caller):
    sample_id = str(uuid.uuid4())
    first, second = (_open(client, caller, sample_id, key="report-1") for _ in range(2))
    assert (first.status_code, first.json()) == (second.status_code, second.json())
    first, second = (_send(client, caller, sample_id, "photo-1.0", b"\xff\x01", key="photo-1") for _ in range(2))
    assert first.status_code == 200, first.text
    assert first.json() == second.json()
    # Another photo under the used key is refused, never stored in its place.
    assert _send(client, caller, sample_id, "photo-1.0", b"another", key="photo-1").status_code == 409

    [row] = _rows(db_session)
    assert row.pieces == {"photo-1.0": hashlib.sha256(b"\xff\x01").hexdigest()}


def test_a_phone_that_lost_its_sample_can_still_report_it(client, db_session, caller):
    response = _open(client, caller, str(uuid.uuid4()), savedAt=None, sentBy=None, steps={"5": False})
    assert response.status_code == 200, response.text
    [row] = _rows(db_session)
    assert (row.report["savedAt"], row.report["steps"], row.pieces) == (None, {"5": False}, {})


def test_a_sample_sent_again_under_new_keys_is_not_doubled(client, db_session, caller):
    sample_id = str(uuid.uuid4())
    _open(client, caller, sample_id)
    first = _send(client, caller, sample_id, "entries.0", b"[1]").json()
    again = _open(client, caller, sample_id, sentBy="start").json()
    assert _send(client, caller, sample_id, "entries.0", b"[1]").json() == first == again
    [row] = _rows(db_session)
    assert row.report["sentBy"] == "start"


def test_another_betriebs_or_users_sample_does_not_exist(client, db_session):
    tenant_id = uuid.uuid4()
    owner = _headers(tenant_id, uuid.uuid4())
    sample_id = str(uuid.uuid4())
    _open(client, owner, sample_id)

    colleague, stranger = _headers(tenant_id, uuid.uuid4()), _headers(uuid.uuid4(), uuid.uuid4())
    for other in (colleague, stranger):
        for response in (_open(client, other, sample_id), _send(client, other, sample_id, "entries.0", b"[1]")):
            assert response.status_code == 404, response.text
    [row] = _rows(db_session)
    assert (row.tenant_id, row.pieces) == (tenant_id, {})


def test_a_user_keeps_a_limited_number_of_samples(client, db_session, caller, monkeypatch):
    monkeypatch.setattr(handover_trial, "MAX_SAMPLES_PER_USER", 2)
    kept = [str(uuid.uuid4()) for _ in range(2)]
    for sample_id in kept:
        assert _open(client, caller, sample_id).status_code == 200

    refused = _open(client, caller, str(uuid.uuid4()))
    assert refused.status_code == 409
    # The samples already there still take their report, and another user has room.
    assert _open(client, caller, kept[0]).status_code == 200
    assert _open(client, _headers(uuid.uuid4(), uuid.uuid4()), str(uuid.uuid4())).status_code == 200
    assert db_session.scalar(select(func.count()).select_from(SalesHandoverTrialSample)) == 3


def test_a_sample_is_gone_after_seven_days(client, db_session, caller):
    old, recent = str(uuid.uuid4()), str(uuid.uuid4())
    _open(client, caller, old)
    _open(client, caller, recent)
    for sample_id, age in ((old, dt.timedelta(days=7, minutes=1)), (recent, dt.timedelta(days=6, hours=23))):
        db_session.execute(
            update(SalesHandoverTrialSample)
            .where(SalesHandoverTrialSample.id == uuid.UUID(sample_id))
            .values(created_at=utcnow() - age)
        )
    db_session.commit()

    # Any user's next call removes it: staging runs no daily job.
    _open(client, _headers(uuid.uuid4(), uuid.uuid4()), str(uuid.uuid4()))
    ids = {str(row.id) for row in _rows(db_session)}
    assert old not in ids
    assert recent in ids
    assert _send(client, caller, old, "entries.0", b"[1]").status_code == 404


def test_an_empty_too_large_or_unknown_piece_is_refused(client, caller, monkeypatch):
    monkeypatch.setattr(handover_trial, "MAX_PIECE_BYTES", 4)
    sample_id = str(uuid.uuid4())
    _open(client, caller, sample_id)
    assert _send(client, caller, sample_id, "photo-1.0", b"1234").status_code == 200
    assert _send(client, caller, sample_id, "photo-1.0", b"12345").status_code == 422
    assert _send(client, caller, sample_id, "photo-1.0", b"").status_code == 422
    for unknown in ("photo-7.0", "photo-1.10", "photo-1"):
        assert _send(client, caller, sample_id, unknown, b"1").status_code == 422


def test_a_manager_may_try_it_and_a_technician_or_a_betrieb_without_sales_may_not(client):
    tenant_id, sample_id = uuid.uuid4(), str(uuid.uuid4())
    manager = _headers(tenant_id, uuid.uuid4(), AccessRole.AUDITOR, is_dealer_manager=True)
    assert _open(client, manager, sample_id).status_code == 200
    technician = _headers(tenant_id, uuid.uuid4(), AccessRole.TECHNICIAN)
    assert _open(client, technician, sample_id).status_code == 403
    unlicensed = _headers(tenant_id, uuid.uuid4(), entitlements=frozenset())
    assert _open(client, unlicensed, sample_id).status_code == 404


def test_production_does_not_have_the_route(client, caller, monkeypatch):
    monkeypatch.setattr(api, "current_deployment_environment", lambda: api.DeploymentEnvironment.PRODUCTION)
    assert _open(client, caller, str(uuid.uuid4())).status_code == 404


def test_two_first_reports_at_once_open_one_sample(client, caller, db_session, monkeypatch):
    """Two tabs: the second request sees no sample yet, and its insert then meets the first one's row."""

    sample_id = str(uuid.uuid4())
    assert _open(client, caller, sample_id).status_code == 200
    look, looks = handover_trial._own_sample, []

    def too_early(*args):
        looks.append(args)
        return None if len(looks) == 1 else look(*args)

    monkeypatch.setattr(handover_trial, "_own_sample", too_early)
    assert _open(client, caller, sample_id, steps={"3": True}).status_code == 200
    assert [row.report["steps"] for row in _rows(db_session)] == [{"3": True}]
