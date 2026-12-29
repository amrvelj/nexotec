"""KAN-863 (ADR-241): «copy configuration from a sister Betrieb» with the service
catalogue ticked beside the labour-rate categories or the settings copies, in
one go, the packages whose category or time unit arrives in the same copy —
platform's subsets commit first, then the catalogue copier runs — and the dry
run, whose platform part is rolled back, lists exactly what the commit does.
A copier that fails after platform's commit leaves a copy that is safe to run
again; the one summary row counts both sides."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.aftersales.models.service_package import ServicePackage, ServicePackagePosition
from app.aftersales.services import service_packages as catalogue
from app.aftersales.services.service_catalogue_copier import ServiceCatalogueCopier
from app.core.audit_model import AuditEvent
from app.core.permissions import ModuleCode
from app.platform.administration.services.configuration_copy import SUMMARY_ACTION
from app.platform.organisation.models.labour_rate import LabourRateCategory
from app.platform.organisation.services.labour_rate_settings import TIME_UNIT_KEY, WORK_UNITS_PER_HOUR_KEY
from tests.aftersales.service_order_support import set_setting
from tests.aftersales.test_kan818_service_catalogue import _category, _names, _seed_package, _session
from tests.platform.test_configuration_copy import _copy, _entitle, _pair, _rows

CATALOGUE = "service_catalogue"
CATEGORIES = "labour_rate_categories"
SETTINGS = "settings"


def _outcomes(response, subset: str = CATALOGUE) -> dict[str, tuple[str, str | None]]:
    assert response.status_code == 200, response.text
    return {i["key"]: (i["outcome"], i["reason"]) for i in response.json()["items"] if i["subset"] == subset}


def _work_units(engine, dealership: str, per_hour: int) -> None:
    with _session(engine) as db:
        set_setting(db, uuid.UUID(dealership), WORK_UNITS_PER_HOUR_KEY, Decimal(per_hour))
        set_setting(db, uuid.UUID(dealership), TIME_UNIT_KEY, "work_units")


def _summaries(engine, target: str) -> list[AuditEvent]:
    return [e for e in _rows(engine, AuditEvent, tenant_id=uuid.UUID(target)) if e.action == SUMMARY_ACTION]


def _sisters(client, engine):
    source, target, _, in_target, _ = _pair(client, engine)
    _entitle(engine, source, target, modules=(ModuleCode.AFTERSALES,))
    return source, target, in_target


def test_packages_whose_category_arrives_in_the_same_copy_are_copied_and_previewed(client, engine):
    source, target, in_target = _sisters(client, engine)
    mechanik = _category(engine, source, "Mechanik")
    _seed_package(engine, source, "Service 30'000 km", mechanik)
    _seed_package(engine, source, "Klimaservice", _category(engine, source, "Klima"), time="0.75")
    karosserie = _category(engine, source, "Karosserie")
    _seed_package(engine, source, "Delle", karosserie)
    with _session(engine) as db:  # an inactive category is not copied: its package stays skipped
        db.execute(update(LabourRateCategory).where(LabourRateCategory.id == karosserie).values(is_active=False))
        db.commit()
    _category(engine, target, "Elektrik")  # the target holds a category, so the setup is not empty
    subsets = (CATEGORIES, CATALOGUE)
    expected = {
        "Service 30'000 km": ("created", None),
        "Klimaservice": ("created", None),
        "Delle": ("skipped", "labour_category_missing"),
    }

    preview = _copy(client, target, in_target, source, dry_run=True, subsets=subsets)

    assert _outcomes(preview) == expected
    assert _names(engine, target) == {}  # the dry run wrote nothing
    assert {k for k, (o, _) in _outcomes(preview, CATEGORIES).items() if o == "created"} == {"Mechanik", "Klima"}
    assert _summaries(engine, target) == []

    done = _copy(client, target, in_target, source, dry_run=False, subsets=subsets)

    assert _outcomes(done) == expected
    assert [i["subset"] for i in done.json()["items"]][:3] == [CATALOGUE] * 3  # the copier's items lead, as before
    assert done.json()["counts"] == preview.json()["counts"]
    with _session(engine) as db:
        ids = {c.name: c.id for c in db.query(LabourRateCategory).filter_by(dealership_id=uuid.UUID(target)).all()}
        written = {
            p.labour_category_label: p.labour_category_id
            for p in db.query(ServicePackagePosition).filter_by(tenant_id=uuid.UUID(target)).all()
        }
    assert written == {"Mechanik": ids["Mechanik"], "Klima": ids["Klima"]}  # the new categories' ids
    (summary,) = _summaries(engine, target)
    assert summary.after["counts"] == done.json()["counts"]  # both sides counted
    assert summary.after["counts"]["created"] == 4 and "failedSubset" not in summary.after

    again = _copy(client, target, in_target, source, dry_run=False, subsets=subsets)
    assert {k: o for k, (o, _) in _outcomes(again).items()} == {
        "Service 30'000 km": "unchanged", "Klimaservice": "unchanged", "Delle": "skipped",
    }


def test_packages_in_a_time_unit_that_arrives_with_the_settings_are_copied_and_previewed(client, engine):
    source, target, in_target = _sisters(client, engine)
    _work_units(engine, source, 10)
    mechanik = _category(engine, source, "Mechanik")
    _seed_package(engine, source, "Service", mechanik, time="12")  # 12 AW at 10 AW an hour
    _seed_package(engine, source, "Klimaservice", mechanik, time="6")
    in_target_mechanik = _category(engine, target, "Mechanik")  # the target is on hours
    _seed_package(engine, target, "Klimaservice", in_target_mechanik, time="2.00")  # in hours: overwritten
    subsets = (SETTINGS, CATALOGUE)

    preview = _copy(client, target, in_target, source, dry_run=True, subsets=subsets)

    assert _outcomes(preview) == {"Service": ("created", None), "Klimaservice": ("overwritten", None)}
    assert _names(engine, target) == {"Klimaservice": ("2.00", True)}

    done = _copy(client, target, in_target, source, dry_run=False, subsets=subsets)

    assert _outcomes(done) == _outcomes(preview)
    assert done.json()["counts"] == preview.json()["counts"]
    with _session(engine) as db:
        rows = db.query(ServicePackagePosition).filter_by(tenant_id=uuid.UUID(target)).all()
        assert {(r.time_unit.value, r.work_units_per_hour) for r in rows} == {("work_units", Decimal(10))}


def test_the_preview_of_a_package_already_in_the_arriving_unit_is_what_the_commit_does(client, engine):
    """A package typed while the target was on work units keeps that unit
    (ruling 183); back on hours, a copy that brings work units again writes the
    same content — the dry run, which cannot write it, says what the commit's
    own comparison says: unchanged, O19 «10» and the stored «10.00» being one
    number (KAN-871), so the package keeps its version."""

    source, target, in_target = _sisters(client, engine)
    _work_units(engine, source, 10)
    _seed_package(engine, source, "Service", _category(engine, source, "Mechanik"), time="12")
    _work_units(engine, target, 10)
    _seed_package(engine, target, "Service", _category(engine, target, "Mechanik"), time="12")
    with _session(engine) as db:
        set_setting(db, uuid.UUID(target), TIME_UNIT_KEY, "hours")

    preview = _copy(client, target, in_target, source, dry_run=True, subsets=(SETTINGS, CATALOGUE))
    done = _copy(client, target, in_target, source, dry_run=False, subsets=(SETTINGS, CATALOGUE))

    assert _outcomes(done) == {"Service": ("unchanged", None)}
    assert _outcomes(preview) == _outcomes(done)
    with _session(engine) as db:
        version = db.scalar(select(ServicePackage.version).where(ServicePackage.tenant_id == uuid.UUID(target)))
    assert version == 1


def test_a_time_unit_the_copy_does_not_bring_still_skips_the_package(client, engine):
    source, target, in_target = _sisters(client, engine)
    _work_units(engine, source, 10)
    _seed_package(engine, source, "Service", _category(engine, source, "Mechanik"), time="12")
    _work_units(engine, target, 12)  # 12 work units an hour here, 10 in the source
    _category(engine, target, "Mechanik")

    # Only the catalogue: nothing arrives, so the unit still differs.
    preview = _copy(client, target, in_target, source, dry_run=True, subsets=(CATALOGUE,))
    done = _copy(client, target, in_target, source, dry_run=False, subsets=(CATALOGUE,))

    assert _outcomes(preview) == _outcomes(done) == {"Service": ("skipped", "time_unit_differs")}


def test_a_copier_failing_after_platforms_commit_leaves_a_copy_that_is_safe_to_run_again(client, engine, monkeypatch):
    source, target, in_target = _sisters(client, engine)
    _seed_package(engine, source, "Service", _category(engine, source, "Mechanik"))

    def broken(self, db, **_):
        raise RuntimeError("the catalogue copier failed")

    with monkeypatch.context() as patch:
        patch.setattr(ServiceCatalogueCopier, "_copy", broken)
        with pytest.raises(RuntimeError):
            _copy(client, target, in_target, source, dry_run=False, subsets=(CATEGORIES, CATALOGUE))

    with _session(engine) as db:  # platform's part stayed committed
        assert [c.name for c in db.query(LabourRateCategory).filter_by(dealership_id=uuid.UUID(target))] == ["Mechanik"]
    assert _names(engine, target) == {}
    (failed,) = _summaries(engine, target)
    assert failed.after["failedSubset"] == CATALOGUE and failed.after["counts"]["created"] == 1

    done = _copy(client, target, in_target, source, dry_run=False, subsets=(CATEGORIES, CATALOGUE))

    assert _outcomes(done) == {"Service": ("created", None)}
    assert _outcomes(done, CATEGORIES) == {"Mechanik": ("unchanged", None)}


def _target_state(engine, target: str) -> tuple:
    """Everything a dry run must leave as it was: categories, packages with
    their versions and contents, audit rows, settings."""

    with _session(engine) as db:
        categories = sorted(
            (c.name, c.is_active) for c in db.query(LabourRateCategory).filter_by(dealership_id=uuid.UUID(target))
        )
        packages = catalogue.list_packages(db, dealership_id=uuid.UUID(target))
        contents = sorted(
            (p.name, p.version, p.is_active, str(catalogue.snapshot(p, catalogue.positions_of(db, [p.id])[p.id],
                                                              catalogue.needs_of_packages(db, [p])[p.id])))
            for p in packages
        )
    audit = len(_rows(engine, AuditEvent, tenant_id=uuid.UUID(target)))
    return categories, contents, audit


@pytest.mark.parametrize("held_here", ["none", "active", "inactive"])
def test_a_category_and_a_unit_arriving_together_are_previewed_as_the_commit_does(client, engine, held_here):
    source, target, in_target = _sisters(client, engine)
    _work_units(engine, source, 10)
    _seed_package(engine, source, "Service", _category(engine, source, "Mechanik"), time="12")
    _category(engine, target, "Elektrik")
    if held_here != "none":  # a package of that name in the target, in hours, in a category of its own
        _seed_package(engine, target, "Service", _category(engine, target, "Andere"), time="2.00",
                      active=held_here == "active")
    expected = {
        "none": ("created", None), "active": ("overwritten", None), "inactive": ("skipped", "package_inactive_here"),
    }[held_here]
    subsets = (SETTINGS, CATEGORIES, CATALOGUE)
    before = _target_state(engine, target)

    preview = _copy(client, target, in_target, source, dry_run=True, subsets=subsets)

    assert _target_state(engine, target) == before  # the dry run wrote nothing at all
    assert _outcomes(preview) == {"Service": expected}

    done = _copy(client, target, in_target, source, dry_run=False, subsets=subsets)

    assert _outcomes(done) == _outcomes(preview)
    assert done.json()["counts"] == preview.json()["counts"]


def test_a_package_already_equal_in_hours_is_previewed_unchanged_when_hours_arrive_back(client, engine):
    source, target, in_target = _sisters(client, engine)
    with _session(engine) as db:
        set_setting(db, uuid.UUID(source), TIME_UNIT_KEY, "hours")
    _seed_package(engine, source, "Service", _category(engine, source, "Mechanik"), time="1.50")
    _seed_package(engine, target, "Service", _category(engine, target, "Mechanik"), time="1.50")
    _work_units(engine, target, 10)  # the target moved to work units since; the package keeps hours

    preview = _copy(client, target, in_target, source, dry_run=True, subsets=(SETTINGS, CATALOGUE))
    done = _copy(client, target, in_target, source, dry_run=False, subsets=(SETTINGS, CATALOGUE))

    assert _outcomes(preview) == _outcomes(done) == {"Service": ("unchanged", None)}


def test_without_a_registered_subset_the_summary_row_commits_with_platforms_part(client, engine):
    source, target, in_target = _sisters(client, engine)
    _category(engine, source, "Mechanik")

    done = _copy(client, target, in_target, source, dry_run=False, subsets=(CATEGORIES,))

    (summary,) = _summaries(engine, target)
    assert summary.after["counts"] == done.json()["counts"] and "failedSubset" not in summary.after
