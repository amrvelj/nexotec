"""WP-5 PR-2: provider abstraction — resolution and the mapping-gap queue."""

import os
import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.audit import list_audit_events, record_audit_event
from app.core.errors import ConflictError, UnprocessableEntityError
from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
from app.vehicle.models.provider import MappingGap, ProviderCodeMap
from app.vehicle.services import catalogue_admin
from app.vehicle.services import provider as provider_service
from app.vehicle.services.provider import resolve_mapping_gap, resolve_provider_code
from tests.race_support import LOCK_WAIT_SECONDS

# The active values of the seeded `fuel_type` list (platform seed c9654d846ac9).
FUEL_TYPES = ("petrol", "diesel", "electric", "hybrid", "plugin_hybrid", "hydrogen")


def _seed_list(db_session, list_code: str, values: tuple[str, ...], inactive: tuple[str, ...] = ()) -> None:
    ref_list = ReferenceList(list_code=list_code)
    db_session.add(ref_list)
    db_session.flush()
    for code in values + inactive:
        db_session.add(
            ReferenceValue(
                list_id=ref_list.id, value_code=code, label_de=code, label_fr=code, label_it=code, label_en=code,
                active=code not in inactive,
            )
        )
    db_session.commit()


def _open_gap(db_session, provider_code: str, *, code_group: str = "fuel_type") -> MappingGap:
    resolve_provider_code(
        db_session, provider="auto_i_dat", vehicle_kind="01", code_group=code_group, provider_code=provider_code
    )
    gap = db_session.scalar(select(MappingGap).where(MappingGap.provider_code == provider_code))
    assert gap is not None and gap.resolved is False
    return gap


def test_unmapped_code_creates_exactly_one_mapping_gap_row(db_session):
    result = resolve_provider_code(
        db_session, provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="99"
    )
    assert result is None

    # A second, identical miss must not create a second row.
    result_again = resolve_provider_code(
        db_session, provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="99"
    )
    assert result_again is None

    gaps = db_session.scalars(select(MappingGap).where(MappingGap.provider_code == "99")).all()
    assert len(gaps) == 1
    assert gaps[0].occurrences == 2


def test_same_provider_code_maps_differently_per_vehicle_kind(db_session):
    # Treibstoff=3: Diesel for a car (CodeGrpNr 011), petrol for a motorcycle (111) — the
    # PRD's own headline example for why vehicle_kind is part of the key.
    db_session.add(
        ProviderCodeMap(
            provider="auto_i_dat",
            vehicle_kind="01",
            code_group="fuel_type",
            provider_code="3",
            canonical_list_code="fuel_type",
            canonical_value_code="diesel",
        )
    )
    db_session.add(
        ProviderCodeMap(
            provider="auto_i_dat",
            vehicle_kind="03",
            code_group="fuel_type",
            provider_code="3",
            canonical_list_code="fuel_type",
            canonical_value_code="petrol",
        )
    )
    db_session.flush()

    car_result = resolve_provider_code(
        db_session, provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="3"
    )
    moto_result = resolve_provider_code(
        db_session, provider="auto_i_dat", vehicle_kind="03", code_group="fuel_type", provider_code="3"
    )

    assert car_result is not None and car_result.value_code == "diesel"
    assert moto_result is not None and moto_result.value_code == "petrol"


def test_resolving_a_mapping_gap_creates_the_code_map_row(db_session):
    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    resolve_provider_code(
        db_session, provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="12"
    )
    gap = db_session.scalar(select(MappingGap).where(MappingGap.provider_code == "12"))
    assert gap is not None and gap.resolved is False

    resolve_mapping_gap(
        db_session,
        gap=gap,
        canonical_list_code="fuel_type",
        canonical_value_code="plugin_hybrid",
        actor_id=uuid.uuid4(),
    )
    assert gap.resolved is True
    assert gap.resolved_value_code == "plugin_hybrid"

    # The same code must now resolve directly, never surfacing as a gap again.
    result = resolve_provider_code(
        db_session, provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="12"
    )
    assert result is not None and result.value_code == "plugin_hybrid"

    unresolved_gaps = db_session.scalars(select(MappingGap).where(MappingGap.resolved.is_(False))).all()
    assert not any(g.provider_code == "12" for g in unresolved_gaps)


# --- KAN-77: validated, idempotent resolve ------------------------------------


def test_resolve_records_who_created_the_code_map_row(db_session):
    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap = _open_gap(db_session, "12")
    actor_id = uuid.uuid4()

    assert resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=actor_id
    ) is True

    row = db_session.scalar(select(ProviderCodeMap).where(ProviderCodeMap.provider_code == "12"))
    assert row is not None and row.created_by == actor_id


def test_resolving_again_with_the_same_target_changes_nothing(db_session):
    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap = _open_gap(db_session, "12")
    resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=uuid.uuid4()
    )
    resolved_at = gap.resolved_at

    assert resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=uuid.uuid4()
    ) is False
    assert gap.resolved_at == resolved_at
    assert len(db_session.scalars(select(ProviderCodeMap).where(ProviderCodeMap.provider_code == "12")).all()) == 1


def test_resolving_again_with_a_different_target_is_a_conflict_naming_the_mapping(db_session):
    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap = _open_gap(db_session, "12")
    resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=uuid.uuid4()
    )

    with pytest.raises(ConflictError) as exc:
        resolve_mapping_gap(
            db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="diesel", actor_id=uuid.uuid4()
        )
    assert "fuel_type/plugin_hybrid" in exc.value.message
    assert gap.resolved_value_code == "plugin_hybrid"


def test_an_open_gap_whose_key_was_mapped_since_closes_against_the_existing_row(db_session):
    # The gap was recorded before migration 7c4e9a2b6d13 seeded its key.
    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap = _open_gap(db_session, "3")
    db_session.add(
        ProviderCodeMap(
            provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="3",
            canonical_list_code="fuel_type", canonical_value_code="diesel",
        )
    )
    db_session.flush()

    with pytest.raises(ConflictError):
        resolve_mapping_gap(
            db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="petrol", actor_id=uuid.uuid4()
        )
    assert gap.resolved is False

    assert resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="diesel", actor_id=uuid.uuid4()
    ) is True
    assert gap.resolved is True
    assert len(db_session.scalars(select(ProviderCodeMap).where(ProviderCodeMap.provider_code == "3")).all()) == 1


def test_an_insert_that_collides_on_the_natural_key_answers_from_the_existing_row(db_session, engine, monkeypatch):
    """A code map for the key is committed elsewhere (a seed migration) after
    this resolve looked for one: the insert hits
    `uq_vehicle_provider_code_map_natural_key`. The IntegrityError is the
    backstop, never an unhandled 500.
    """

    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap = _open_gap(db_session, "12")
    db_session.commit()

    other = sessionmaker(bind=engine)()
    try:
        other.add(
            ProviderCodeMap(
                provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="12",
                canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid",
            )
        )
        other.commit()
    finally:
        other.close()

    real_find = provider_service._find_code_map
    calls = {"n": 0}

    def _stale_first_read(db, g):
        calls["n"] += 1
        return None if calls["n"] == 1 else real_find(db, g)

    monkeypatch.setattr(provider_service, "_find_code_map", _stale_first_read)

    with pytest.raises(ConflictError):
        resolve_mapping_gap(
            db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="diesel", actor_id=uuid.uuid4()
        )

    calls["n"] = 0
    assert resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=uuid.uuid4()
    ) is True
    assert gap.resolved is True


@pytest.mark.parametrize(
    ("list_code", "value_code"),
    [
        ("transmission", "manual"),  # a real list, but not this gap's own
        ("fuel_type", "unicorn"),  # not in the list at all
        ("fuel_type", "lpg"),  # in the list, but deactivated
    ],
)
def test_resolve_rejects_a_target_outside_the_gaps_own_active_list(db_session, list_code, value_code):
    _seed_list(db_session, "fuel_type", FUEL_TYPES, inactive=("lpg",))
    _seed_list(db_session, "transmission", ("manual", "automatic"))
    gap = _open_gap(db_session, "12")

    with pytest.raises(UnprocessableEntityError):
        resolve_mapping_gap(
            db_session, gap=gap, canonical_list_code=list_code, canonical_value_code=value_code, actor_id=uuid.uuid4()
        )
    assert gap.resolved is False
    assert db_session.scalar(select(ProviderCodeMap).where(ProviderCodeMap.provider_code == "12")) is None


def test_a_gap_whose_code_group_has_no_reference_list_is_refused_not_a_crash(db_session):
    # Gaps recorded before the semantic keys carry a numeric CodeGrpNr. The
    # code can no longer record one (KAN-194), so the stored row is inserted
    # as a database that never ran migration `ff5b97c11665` would hold it.
    gap = MappingGap(provider="auto_i_dat", vehicle_kind="01", code_group="011", provider_code="7")
    db_session.add(gap)
    db_session.flush()

    with pytest.raises(ConflictError) as exc:
        resolve_mapping_gap(
            db_session, gap=gap, canonical_list_code="011", canonical_value_code="petrol", actor_id=uuid.uuid4()
        )
    assert "no reference list" in exc.value.message
    assert gap.resolved is False


def test_a_resolve_over_a_stale_snapshot_sees_the_committed_one(db_session, engine):
    """The second admin loaded the gap before the first committed a full
    resolve. The re-read makes it the no-op: one audit row, the first one's
    `resolved_at` and `resolved_by`. (The overlapping case, where the first
    has not committed yet, is the threaded test below.)
    """

    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap = _open_gap(db_session, "12")
    db_session.commit()
    assert gap.resolved is False  # the loser's snapshot, taken before the winner commits

    winner_id = uuid.uuid4()
    other = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        winner_gap = catalogue_admin.get_mapping_gap_or_404(other, gap.id)
        catalogue_admin.resolve_gap(
            other, gap=winner_gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid",
            actor_id=winner_id,
        )
        winner_resolved_at = winner_gap.resolved_at
    finally:
        other.close()

    catalogue_admin.resolve_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid",
        actor_id=uuid.uuid4(),
    )

    assert gap.resolved_by == winner_id
    assert gap.resolved_at == winner_resolved_at
    events = list_audit_events(db_session, entity_type="vehicle_mapping_gap", entity_id=gap.id, tenant_id=None)
    assert len(events) == 1


def test_a_repeat_after_the_value_was_deactivated_is_still_the_no_op(db_session):
    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap = _open_gap(db_session, "12")
    resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=uuid.uuid4()
    )
    value = db_session.scalar(select(ReferenceValue).where(ReferenceValue.value_code == "plugin_hybrid"))
    value.active = False
    db_session.flush()

    assert resolve_mapping_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=uuid.uuid4()
    ) is False


@pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="row locks and concurrent sessions: Postgres only")
def test_two_overlapping_resolves_of_the_same_gap_write_one_resolve(db_session, engine):
    """Admin A has resolved the gap but not committed; admin B loaded it before
    and resolves the same target. B must wait on the gap row lock, then see A's
    commit and be the no-op — without the lock it inserts over the uncommitted
    map row, recovers from the IntegrityError and resolves a second time.
    """

    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap_id = _open_gap(db_session, "12").id
    db_session.commit()

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session_a, session_b = factory(), factory()
    actor_a = uuid.uuid4()
    errors: list[BaseException] = []
    try:
        stale_gap_b = catalogue_admin.get_mapping_gap_or_404(session_b, gap_id)
        session_b.commit()  # B's snapshot: unresolved

        # A: the body of catalogue_admin.resolve_gap, minus its commit.
        gap_a = catalogue_admin.get_mapping_gap_or_404(session_a, gap_id)
        assert resolve_mapping_gap(
            session_a, gap=gap_a, canonical_list_code="fuel_type", canonical_value_code="plugin_hybrid", actor_id=actor_a
        )
        record_audit_event(
            session_a, entity_type="vehicle_mapping_gap", entity_id=gap_id, tenant_id=None, action="resolve",
            actor_id=actor_a,
        )

        def _resolve_b() -> None:
            try:
                catalogue_admin.resolve_gap(
                    session_b, gap=stale_gap_b, canonical_list_code="fuel_type",
                    canonical_value_code="plugin_hybrid", actor_id=uuid.uuid4(),
                )
            except BaseException as exc:  # noqa: BLE001 — collected and asserted empty below, never swallowed
                errors.append(exc)

        thread_b = threading.Thread(target=_resolve_b)
        thread_b.start()
        thread_b.join(timeout=1.0)
        assert thread_b.is_alive(), "B must wait for A's transaction, not resolve over it"

        session_a.commit()
        thread_b.join(timeout=LOCK_WAIT_SECONDS)
        assert not thread_b.is_alive()
        assert not errors, errors
    finally:
        session_a.close()
        session_b.close()

    gap = db_session.get(MappingGap, gap_id)
    db_session.refresh(gap)
    assert gap.resolved_by == actor_a
    events = list_audit_events(db_session, entity_type="vehicle_mapping_gap", entity_id=gap_id, tenant_id=None)
    assert len(events) == 1


@pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="row locks and concurrent sessions: Postgres only")
def test_a_sync_lookup_racing_a_resolve_sees_the_mapping_the_resolve_wrote(db_session, engine):
    """KAN-250 review: a sync visit that misses the code map while an admin's
    resolve is in flight waits on the gap row the resolve holds, and must then
    answer with the mapping the resolve committed — not report the code as
    still unmapped (which made the sync drop the feature the resolve had just
    added to the options)."""

    _seed_list(db_session, "fuel_type", FUEL_TYPES)
    gap_id = _open_gap(db_session, "13").id
    db_session.commit()

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session_admin, session_sync = factory(), factory()
    answers: list[object] = []
    errors: list[BaseException] = []
    try:
        gap = catalogue_admin.get_mapping_gap_or_404(session_admin, gap_id)
        assert resolve_mapping_gap(
            session_admin, gap=gap, canonical_list_code="fuel_type", canonical_value_code="hydrogen",
            actor_id=uuid.uuid4(),
        )

        def _sync_visit() -> None:
            try:
                answers.append(resolve_provider_code(
                    session_sync, provider="auto_i_dat", vehicle_kind="01", code_group="fuel_type", provider_code="13"
                ))
                session_sync.commit()
            except BaseException as exc:  # noqa: BLE001 — collected and asserted empty below, never swallowed
                errors.append(exc)

        sync = threading.Thread(target=_sync_visit)
        sync.start()
        sync.join(timeout=1.0)
        assert sync.is_alive(), "the sync's gap bump must wait for the resolve holding the gap row"

        session_admin.commit()
        sync.join(timeout=LOCK_WAIT_SECONDS)
        assert not sync.is_alive()
        assert not errors, errors
    finally:
        session_admin.close()
        session_sync.close()

    (answer,) = answers
    assert answer is not None and answer.value_code == "hydrogen"
