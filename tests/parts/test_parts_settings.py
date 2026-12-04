"""KAN-963: Parts' settings P1 to P7 (slice 2, section 5; ruling 189; ADR-258) — declared with
the module `aftersales`, P7 a setup-checklist item that refuses while not set, the rest quiet,
and read where the Betrieb or its location set them."""

import uuid
from decimal import Decimal

import pytest

from app.core.errors import ConflictError
from app.core.money import PriceEntry
from app.core.permissions import ModuleCode
from app.parts.services import parts_settings as settings
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.services import setting_store
from app.platform.organisation.services.setting_declarations import (
    SettingKind,
    SettingValueError,
    TextValue,
    WhenNotSet,
    get_declaration,
    validate_value,
)
from tests import setting_store_support as store_support
from tests import setup_checklist_support as s
from tests.identity_support import create_dealership


def _set(db, dealership_id, key, value, *, location_id=None) -> None:
    version = setting_store.get_slot(db, dealership_id=dealership_id, location_id=location_id, key=key).version
    setting_store.change_setting(
        db, dealership_id=dealership_id, location_id=location_id, key=key, value=value, expected_version=version,
        actor_id=None,
    )
    db.commit()


def _betrieb(client, db, *, modules=(ModuleCode.AFTERSALES,)) -> uuid.UUID:
    dealership_id = uuid.UUID(create_dealership(client))
    for module in modules:
        db.add(ModuleEntitlement(dealership_id=dealership_id, module=module))
    db.commit()
    return dealership_id


# --- the declarations --------------------------------------------------------------------------


def test_p1_to_p7_are_declared_as_parts_keys_of_the_module_aftersales():
    import app.setting_registry  # noqa: F401 — the composition root registers them

    assert [declaration.key for declaration in settings.PARTS_SETTINGS] == [
        "parts.prices_entered",
        "parts.order_shelf_name",
        "parts.not_fitted_days",
        "parts.list_price_old_months",
        "parts.date_ahead_days",
        "parts.far_above_factor",
        "parts.cancellation_unanswered_hours",
    ]
    for declaration in settings.PARTS_SETTINGS:
        assert get_declaration(declaration.key) == declaration
        # ADR-258: the switch «Parts» is not the area — never the module `parts`.
        assert declaration.module == "aftersales"
        # Nexotec ships no figure (section 5): nothing acts as a value.
        assert declaration.acts_as is None and declaration.when_not_set is not WhenNotSet.ACTS_AS


def test_p7_is_the_only_checklist_item_and_the_only_one_that_refuses():
    p7 = settings.PRICES_ENTERED
    assert (p7.kind, p7.when_not_set, p7.checklist_item, p7.checklist_blocks) == (
        SettingKind.CHOICE, WhenNotSet.REFUSES, True, None,
    )
    assert p7.choices == ("net", "gross")
    for declaration in settings.PARTS_SETTINGS[1:]:
        assert (declaration.when_not_set, declaration.checklist_item) == (WhenNotSet.QUIET, False), declaration.key


def test_the_numbers_have_their_units():
    units = {declaration.key: declaration.unit for declaration in settings.PARTS_SETTINGS}
    assert units == {
        "parts.prices_entered": None,
        "parts.order_shelf_name": None,
        "parts.not_fitted_days": "days",
        "parts.list_price_old_months": "months",
        "parts.date_ahead_days": "days",
        "parts.far_above_factor": None,
        "parts.cancellation_unanswered_hours": "hours",
    }


@pytest.mark.parametrize(
    "name, lowest, highest, too_fine",
    [
        ("NOT_FITTED_DAYS", "1", "365", "1.5"),
        ("LIST_PRICE_OLD_MONTHS", "1", "120", "1.5"),
        ("DATE_AHEAD_DAYS", "1", "3650", "1.5"),
        ("FAR_ABOVE_FACTOR", "1", "1000", "1.125"),
        ("CANCELLATION_UNANSWERED_HOURS", "1", "720", "1.5"),
    ],
)
def test_a_number_is_taken_from_its_lowest_to_its_highest_and_refused_beyond(name, lowest, highest, too_fine):
    """The bounds refuse what cannot be meant (no shipped value: section 5). Each end is tried
    on both sides, so a bound removed or moved fails here."""

    declaration = getattr(settings, name)
    step = Decimal("0.01") if declaration.decimals else Decimal(1)
    for accepted in (Decimal(lowest), Decimal(highest)):
        assert validate_value(declaration, accepted) == accepted
    for refused in (Decimal(lowest) - step, Decimal(0), Decimal(-1), Decimal(highest) + step, Decimal(too_fine)):
        with pytest.raises(SettingValueError):
            validate_value(declaration, refused)


def test_the_factor_keeps_two_decimals():
    assert validate_value(settings.FAR_ABOVE_FACTOR, Decimal("1.25")) == Decimal("1.25")


def test_every_declared_parts_key_is_one_of_the_seven_and_of_the_module_aftersales():
    """ADR-258 over the registry, not over this module's tuple: a `parts.*` key declared
    elsewhere with the module `parts` would be 404 for a Betrieb that can put a part on an order."""

    import app.setting_registry  # noqa: F401 — the composition root registers them
    from app.platform.organisation.services.setting_declarations import declared_settings

    declared = [declaration for declaration in declared_settings() if declaration.key.startswith("parts.")]
    assert sorted(declaration.key for declaration in declared) == sorted(d.key for d in settings.PARTS_SETTINGS)
    assert {declaration.module for declaration in declared} == {"aftersales"}


# --- the readers -------------------------------------------------------------------------------


def test_not_set_every_quiet_setting_reads_as_none_and_p7_refuses(client, db_session):
    dealership_id = _betrieb(client, db_session)
    location_id = store_support.add_location(db_session, dealership_id)
    at = {"dealership_id": dealership_id, "location_id": location_id}

    assert settings.prices_entered_or_none(db_session, **at) is None
    with pytest.raises(ConflictError) as refused:
        settings.prices_entered(db_session, **at)
    assert refused.value.details == {"reason": "parts_prices_entry_basis_not_set", "setting": "parts.prices_entered"}
    assert settings.order_shelf_name(db_session, **at, language="de") is None
    assert settings.not_fitted_days(db_session, **at) is None
    assert settings.list_price_old_months(db_session, **at) is None
    assert settings.date_ahead_days(db_session, **at) is None
    assert settings.far_above_factor(db_session, **at) is None
    assert settings.cancellation_unanswered_hours(db_session, **at) is None


def test_a_location_reads_its_own_value_else_the_betriebs(client, db_session):
    dealership_id = _betrieb(client, db_session)
    north = store_support.add_location(db_session, dealership_id, name="Nord")
    south = store_support.add_location(db_session, dealership_id, name="Süd")

    _set(db_session, dealership_id, "parts.prices_entered", "gross")
    _set(db_session, dealership_id, "parts.prices_entered", "net", location_id=north)
    _set(db_session, dealership_id, "parts.not_fitted_days", Decimal(14))
    _set(db_session, dealership_id, "parts.list_price_old_months", Decimal(12))
    _set(db_session, dealership_id, "parts.date_ahead_days", Decimal(90))
    _set(db_session, dealership_id, "parts.far_above_factor", Decimal("2.5"))
    _set(db_session, dealership_id, "parts.cancellation_unanswered_hours", Decimal(48), location_id=south)
    _set(
        db_session, dealership_id, "parts.order_shelf_name",
        TextValue(name="Regal A", translations=(("fr", "Étagère A"),)), location_id=north,
    )

    assert settings.prices_entered(db_session, dealership_id=dealership_id, location_id=north) is PriceEntry.NET
    assert settings.prices_entered(db_session, dealership_id=dealership_id, location_id=south) is PriceEntry.GROSS
    assert settings.prices_entered(db_session, dealership_id=dealership_id, location_id=None) is PriceEntry.GROSS
    assert settings.not_fitted_days(db_session, dealership_id=dealership_id, location_id=north) == 14
    assert settings.list_price_old_months(db_session, dealership_id=dealership_id, location_id=south) == 12
    assert settings.date_ahead_days(db_session, dealership_id=dealership_id, location_id=None) == 90
    assert settings.far_above_factor(db_session, dealership_id=dealership_id, location_id=north) == Decimal("2.5")
    assert settings.cancellation_unanswered_hours(db_session, dealership_id=dealership_id, location_id=south) == 48
    assert settings.cancellation_unanswered_hours(db_session, dealership_id=dealership_id, location_id=north) is None
    # P1: the location's own name, in the language asked where it is translated.
    assert settings.order_shelf_name(db_session, dealership_id=dealership_id, location_id=north, language="de") == "Regal A"
    assert settings.order_shelf_name(db_session, dealership_id=dealership_id, location_id=north, language="fr") == "Étagère A"
    assert settings.order_shelf_name(db_session, dealership_id=dealership_id, location_id=south, language="de") is None


# --- the administration (ADR-258; ruling 189) ----------------------------------------------------


def test_the_area_parts_is_there_for_a_betrieb_with_aftersales_and_without_the_switch_parts(client, db_session):
    dealership_id = _betrieb(client, db_session, modules=(ModuleCode.AFTERSALES,))
    boss = s.headers_for(s.manager(client, db_session, dealership_id), dealership_id)

    area = client.get(f"/v1/dealerships/{dealership_id}/setting-areas/parts", headers=boss)
    assert area.status_code == 200, area.text
    assert sorted(item["declaration"]["key"] for item in area.json()["settings"]) == sorted(
        declaration.key for declaration in settings.PARTS_SETTINGS
    )

    path = f"/v1/dealerships/{dealership_id}/setting-values/parts.prices_entered"
    written = client.put(path, json={"value": {"choice": "net"}}, headers={**boss, "If-Match": "0"})
    assert written.status_code == 200, written.text
    db_session.expire_all()
    assert settings.prices_entered(db_session, dealership_id=dealership_id, location_id=None) is PriceEntry.NET


def test_a_betrieb_with_the_switch_parts_and_without_aftersales_has_no_parts_settings(client, db_session):
    dealership_id = _betrieb(client, db_session, modules=(ModuleCode.SALES, ModuleCode.PARTS))
    boss = s.headers_for(s.manager(client, db_session, dealership_id), dealership_id)

    path = f"/v1/dealerships/{dealership_id}/setting-values/parts.prices_entered"
    refused = client.put(path, json={"value": {"choice": "net"}}, headers={**boss, "If-Match": "0"})
    assert refused.status_code == 404, refused.text


def test_p7_is_an_open_item_of_the_setup_checklist_until_the_betrieb_sets_it(client, db_session):
    dealership_id = _betrieb(client, db_session)
    boss = s.headers_for(s.manager(client, db_session, dealership_id), dealership_id)

    def item() -> dict:
        checklist = client.get(f"/v1/dealerships/{dealership_id}/setup-checklist", headers=boss)
        assert checklist.status_code == 200, checklist.text
        [found] = [entry for entry in checklist.json()["items"] if entry["code"] == "parts.prices_entered"]
        return found

    assert item()["complete"] is False
    _set(db_session, dealership_id, "parts.prices_entered", "gross")
    assert item()["complete"] is True
