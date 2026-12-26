"""KAN-1670 (Anto): a Betrieb cannot switch off its reservation of ownership and its general
terms on the contract — at either scope, in any language, by hand or by the copy from a sister
Betrieb. One that is off already can be switched on; every other text can still be switched off."""

import uuid

import pytest
from sqlalchemy import select

from app.core.i18n import SwissLanguage
from app.platform.documents.models.standard_text import (
    StandardText,
    StandardTextAppliesTo,
    StandardTextScope,
    StandardTextSlot,
    StandardTextSource,
)
from app.platform.documents.services.standard_text_placeholders import TARGETS
from app.platform.identity.models.standard_text_delegation import StandardTextCategory
from app.platform.organisation.models.dealership import Location
from app.sales.services.contract_terms import CONTRACT_TERM_SLOTS
from tests.membership_support import create_dealership, create_user, manager_of, platform_admin
from tests.platform.test_configuration_copy import _copy, _pair
from tests.platform.test_platform_standard_text_seeds import _put, _row
from tests.platform.test_standard_texts import _seed

ALWAYS_ON = ("title_retention", "general_terms")
REASON = "standard_text_always_on"


@pytest.fixture
def home(client, standard_text_seeds):
    dealership = create_dealership(client)
    return dealership, manager_of(dealership, create_user(client, dealership))


def _code(slot):
    return f"contract.{slot}.standard"


def _create(client, home, payload):
    dealership, manager = home
    return client.post(
        f"/v1/dealerships/{dealership}/standard-texts/document",
        json={"language": "de", "title": "Eigene", "body": "Unser Text.", **payload},
        headers={**manager, "Idempotency-Key": str(uuid.uuid4())},
    )


def _patch(client, home, row, payload):
    dealership, manager = home
    return client.patch(
        f"/v1/dealerships/{dealership}/standard-texts/document/{row['id']}",
        json=payload,
        headers={**manager, "If-Match": str(row["version"])},
    )


def _refused(response, slot):
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"] == {"reason": REASON, "slot": slot}


def _off_row(db, dealership, slot):
    """An adaptation that is off already: no endpoint writes one, so it is written directly."""

    seed = _seed(db, _code(slot), SwissLanguage.DE)
    row = StandardText(
        dealership_id=uuid.UUID(dealership), scope=StandardTextScope.DEALERSHIP, code=_code(slot),
        category=StandardTextCategory.DOCUMENT, applies_to=StandardTextAppliesTo.CONTRACT,
        slot=StandardTextSlot(slot), language=SwissLanguage.DE, title="Eigene", body="Alt.",
        source=StandardTextSource.DEALER, overridden_from_id=seed.id, overridden_seed_version=seed.version,
        is_default=True, active=False, sort_order=10, version=1,
    )
    db.add(row)
    db.commit()
    return {"id": str(row.id), "version": 1}


def test_the_library_keeps_on_exactly_the_texts_sales_always_prints():
    """The library's one declaration and the contract's fixed places are the same set."""

    declared = {(t.category, t.applies_to, slot) for t in TARGETS for slot in t.always_on}
    assert declared == {
        (StandardTextCategory.DOCUMENT, StandardTextAppliesTo.CONTRACT, slot)
        for slot, column in CONTRACT_TERM_SLOTS
        if column is None
    }


@pytest.mark.parametrize("slot", ALWAYS_ON)
@pytest.mark.parametrize("language", ["de", "fr", "it", "en"])
def test_neither_text_is_created_or_switched_off_in_any_language(client, home, slot, language):
    adapted = {"code": _code(slot), "language": language}
    _refused(_create(client, home, {**adapted, "active": False}), slot)
    # A text of the Betrieb's own at that place, not only the adapted sample.
    _refused(_create(client, home, {"language": language, "appliesTo": "contract", "slot": slot, "active": False}), slot)

    row = _create(client, home, adapted).json()
    _refused(_patch(client, home, row, {"active": False}), slot)
    changed = _patch(client, home, row, {"body": "Neu."})
    assert (changed.status_code, changed.json()["active"], changed.json()["body"]) == (200, True, "Neu.")


@pytest.mark.parametrize("slot", ALWAYS_ON)
def test_a_locations_variant_stays_on_too(client, db_session, home, slot):
    location = Location(tenant_id=uuid.UUID(home[0]), name="Filiale", address_country="CH")
    db_session.add(location)
    db_session.commit()
    variant = {"code": _code(slot), "locationId": str(location.id)}
    _refused(_create(client, home, {**variant, "active": False}), slot)
    row = _create(client, home, variant)
    assert (row.status_code, row.json()["scope"]) == (201, "location"), row.text
    _refused(_patch(client, home, row.json(), {"active": False}), slot)


@pytest.mark.parametrize("slot", ALWAYS_ON)
def test_a_text_that_is_off_already_is_switched_on_through_the_api(client, db_session, home, slot):
    row = _off_row(db_session, home[0], slot)
    _refused(_patch(client, home, row, {"body": "Neu."}), slot)
    repaired = _patch(client, home, row, {"body": "Neu.", "active": True})
    assert (repaired.status_code, repaired.json()["active"], repaired.json()["body"]) == (200, True, "Neu.")


@pytest.mark.parametrize(
    "code", ["contract.warranty.without_warranty", "contract.payment.at_handover", "contract.terms.delivery", "offer.terms.trade_in"]
)
def test_every_other_text_is_still_switched_off(client, home, code):
    assert _create(client, home, {"code": code, "language": "fr", "active": False}).status_code == 201
    row = _create(client, home, {"code": code}).json()
    off = _patch(client, home, row, {"active": False})
    assert (off.status_code, off.json()["active"]) == (200, False)


@pytest.mark.parametrize("dry_run", [True, False])
def test_the_copy_skips_a_switched_off_one_and_copies_the_rest(client, engine, db_session, standard_text_seeds, dry_run):
    """New to the target or over the target's own: skipped with the reason, the target's text stays."""

    source, target, _user, in_target, in_source = _pair(client, engine)
    for slot in ALWAYS_ON:
        _off_row(db_session, source, slot)
    kept = _create(client, (target, in_target), {"code": _code("general_terms"), "body": "Ziel."}).json()
    assert _create(client, (source, in_source), {"code": "offer.intro.standard", "active": False}).status_code == 201

    report = _copy(client, target, in_target, source, dry_run=dry_run, subsets=("standard_texts",))

    assert report.status_code == 200, report.text
    items = {item["key"]: (item["outcome"], item["reason"]) for item in report.json()["items"]}
    assert items == {
        _code("title_retention"): ("skipped", REASON),
        _code("general_terms"): ("skipped", REASON),
        "offer.intro.standard": ("created", None),
    }
    db_session.expire_all()
    rows = db_session.scalars(select(StandardText).where(StandardText.dealership_id == uuid.UUID(target))).all()
    own = {row.code: (row.active, row.body, row.version) for row in rows}
    expected = {_code("general_terms"): (True, "Ziel.", kept["version"])}
    if not dry_run:
        expected["offer.intro.standard"] = (False, "Unser Text.", 1)
    assert own == expected


@pytest.mark.parametrize("slot", ALWAYS_ON)
def test_platform_staff_have_no_switch_for_the_sample(client, db_session, standard_text_seeds, slot):
    seed = _row(client, code=_code(slot), language="de")
    _put(client, seed, {"title": "Neu", "active": False}, headers=platform_admin())
    assert db_session.get(StandardText, uuid.UUID(seed["id"])).active is True


def test_the_registry_tells_the_editor_which_places_stay_on(client, home):
    targets = client.get("/v1/standard-text-registry", headers=home[1]).json()["targets"]
    stay_on = {(t["category"], t["appliesTo"]): t["alwaysOnSlots"] for t in targets if t["alwaysOnSlots"]}
    assert stay_on == {("document", "contract"): list(ALWAYS_ON)}
