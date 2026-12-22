"""KAN-1283 (Anto, 2026-12-21, option 1): a stored variant whose version has no end of its own
ends with its generation (KAN-989), wherever it was stored from.

- A browsed row stores the year through `catalogue_tree.to_master` (the KAN-1257 grid test checks
  it, `test_kan461_catalogue_grid.py`).
- Identification's answer names the version's own end only, so an identified variant reads its
  generation's end from a brand tree stored for its provider, vehicle type and FzKey — no provider
  request (fetching the tree when none is stored is KAN-1289).
- What reads the stored end follows it: the option list asks the provider for that year, the
  valuation's model year is capped at it, and identification shows it.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select

from app.integration.adapters import identapi_parse as parse
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.services import catalogue_details, catalogue_sync
from app.vehicle.services import identification as identification_service
from app.vehicle.services.identification_types import IdentificationOutcome
from app.vehicle.services.provider_valuation_input import provider_valuation_input
from tests import identapi_fixtures as fix
from tests.colour_tyre_code_map_support import seed_colour_tyre_code_map
from tests.configuration_test_support import listing_configuration_id
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_catalogue_browse import (
    BRAND,
    TREE_PATH,
    _bearer,
    _connected,
    _fresh_adapter_state,  # noqa: F401 - the autouse fixture that resets the adapter after each test
)

TYPENSCHEIN_PATH = f"/vehiclecatalog/typeapproval/{fix.DEMO_TYPE_APPROVAL}"
GENERATION_END = 2019
OPTIONS_IN_2019 = f"/vehicleoption/catalog/autoi/{fix.DEMO_FZ_KEY}/modelyear/{GENERATION_END}"


def _tree(*, generation_to: str = str(GENERATION_END), production_to: str = "000000") -> dict:
    """The demo version in a generation that ended in 2019, with no end of its own."""

    return fix.tree_body(fix.tree_brand(models=[
        {"model": "Prüfling", "modelFr": None, "modelGroupKey": fix.DEMO_MODEL_GROUP_KEY,
         "productionYearFrom": "2012", "productionYearTo": generation_to,
         "versions": [fix.tree_version(productionFrom="201203", productionTo=production_to)]},
    ]))


def _store_tree_only(client, s) -> None:
    """The brand's tree stored by a browse whose search shows no row, so no variant is stored
    from it: what follows stores the variant through identification alone."""

    answer = client.get(
        f"/v1/catalogue/variants?brand={BRAND}&mode=record&q=nothing-matches",
        headers=_bearer(s.connection.tenant_id, s.user.id),
    )
    assert answer.status_code == 200 and answer.json()["items"] == [], answer.text


def _identify(db_session, s):
    return identification_service.identify(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, query=fix.DEMO_TYPE_APPROVAL
    )


def _stored(db_session) -> ModelVariant:
    variant = db_session.scalar(select(ModelVariant).where(ModelVariant.name == "2.0 TDI Avant quattro"))
    assert variant is not None
    db_session.refresh(variant)
    return variant


def _identified(client, db_session, monkeypatch, *, tree: dict | None, catalog: dict | None = None):
    bodies = {TYPENSCHEIN_PATH: fix.body([catalog or fix.catalog_variant()])}
    if tree is not None:
        bodies[TREE_PATH] = tree
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))
    if tree is not None:
        _store_tree_only(client, s)
    result = _identify(db_session, s)
    assert result.outcome is IdentificationOutcome.VARIANTS, result
    return s, result


def test_an_identified_version_ends_with_its_generation_from_the_stored_tree(client, db_session, monkeypatch):
    s, result = _identified(client, db_session, monkeypatch, tree=_tree())

    (candidate,) = result.variants
    assert candidate.model_year_to == GENERATION_END, "identification shows the generation's end"
    assert _stored(db_session).model_year_to == GENERATION_END
    opened = client.get(f"/v1/catalogue/variants/{candidate.catalogue_variant_id}", headers=_bearer(s.connection.tenant_id, s.user.id))
    assert opened.status_code == 200 and opened.json()["modelYearTo"] == GENERATION_END
    assert opened.json()["inProduction"] is False


def test_the_tree_is_read_never_asked_for_an_identification(client, db_session, monkeypatch):
    """Identification without a stored tree asks the provider nothing more: the end stays empty
    until a browse stores it (fill-NULL)."""

    s, result = _identified(client, db_session, monkeypatch, tree=None)

    (candidate,) = result.variants
    assert candidate.model_year_to is None and _stored(db_session).model_year_to is None
    assert s.fake.api_requests_to(TREE_PATH) == [], "no tree is asked for an identification"

    # A browse later stores the tree and fills the year the identification left empty.
    s.fake.api_bodies[TREE_PATH] = _tree()
    shown = client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record", headers=_bearer(s.connection.tenant_id, s.user.id))
    assert shown.status_code == 200 and [v["modelYearTo"] for v in shown.json()["items"]] == [GENERATION_END]
    assert _stored(db_session).model_year_to == GENERATION_END


def test_a_version_still_produced_keeps_no_end(client, db_session, monkeypatch):
    _identified(client, db_session, monkeypatch, tree=_tree(generation_to="0000"))

    assert _stored(db_session).model_year_to is None


def test_a_version_with_its_own_end_keeps_it(client, db_session, monkeypatch):
    """The answer's own end stands; the tree is not asked to replace it."""

    catalog = fix.catalog_variant(productionEnd="2017-08-01T00:00:00")
    _identified(client, db_session, monkeypatch, tree=_tree(), catalog=catalog)

    assert _stored(db_session).model_year_to == 2017


def test_the_tree_of_another_vehicle_type_is_not_read(db_session, monkeypatch, client):
    """The tree is found by provider, vehicle type and FzKey: a master of another type finds none."""

    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _tree()}))
    _store_tree_only(client, s)
    master = parse.parse_variant(fix.catalog_variant(type="02"))
    variant = catalogue_sync.upsert_model_variant(db_session, provider_code="auto_i_dat", master=master)
    db_session.commit()

    assert variant.model_year_to is None


def test_the_tree_is_found_by_the_fz_key_whatever_the_brand_is_spelt(client, db_session, monkeypatch):
    """The answer may spell the brand otherwise than the tree was asked (KAN-1283 review): the
    FzKey, the provider's own key, finds the version all the same."""

    catalog = fix.catalog_variant(brand="TESTMARKE AG")
    _identified(client, db_session, monkeypatch, tree=_tree(), catalog=catalog)

    assert _stored(db_session).model_year_to == GENERATION_END


def test_the_option_list_asks_for_the_year_the_generation_ended(client, db_session, monkeypatch):
    """`_options_model_year`: a discontinued car's options are asked for the year it ended, not
    year 0 («currently available equipment»)."""

    bodies = fix.detail_bodies()
    bodies[OPTIONS_IN_2019] = bodies.pop(fix.OPTIONS_PATH)
    s, _ = _identified(client, db_session, monkeypatch, tree=_tree())
    s.fake.api_bodies.update(bodies)
    seed_colour_tyre_code_map(db_session)

    variant = _stored(db_session)
    catalogue_details.load_on_open(db_session, tenant_id=s.connection.tenant_id, variant=variant, actor_id=s.user.id)

    assert s.fake.api_requests_to(OPTIONS_IN_2019), "the options are asked for 2019"
    assert not s.fake.api_requests_to(fix.OPTIONS_PATH), "never for year 0"


def test_the_valuation_caps_the_model_year_at_the_generations_end(client, db_session, monkeypatch):
    catalog = fix.catalog_variant(productionStart="2012-03-01T00:00:00")
    s, result = _identified(client, db_session, monkeypatch, tree=_tree(), catalog=catalog)
    (candidate,) = result.variants
    configuration_id = listing_configuration_id(db_session, s.connection.tenant_id)
    _attach_variant(db_session, configuration_id, candidate.catalogue_variant_id)

    valuation = provider_valuation_input(db_session, tenant_id=s.connection.tenant_id, configuration_id=configuration_id)

    assert valuation is not None and valuation.model_year_to == GENERATION_END
    assert valuation.model_year_for(dt.date(2021, 5, 1)) == GENERATION_END, "a car first registered after its end"
    assert valuation.model_year_for(dt.date(2016, 5, 1)) == 2016


def _attach_variant(db_session, configuration_id: uuid.UUID, variant_id: uuid.UUID) -> None:
    configuration = db_session.get(VehicleConfiguration, configuration_id)
    configuration.catalogue_variant_id = variant_id
    db_session.commit()
