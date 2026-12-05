"""KAN-981 (Anto's ruling, 2026-12-04): the catalogue browse drills down
model → generation → filters. «Modellgruppe» lists each model once; a model
carries its generations (the stored tree's model groups) for the chips, «Alle»
scopes to every one of them; the grid filters on the production years beside
gearbox, fuel, body and power. Everything is read from the brand's stored
tree: one tree request for the whole drill-down (ADR-112 as amended).
"""

import pytest

from app.core.errors import UnprocessableEntityError
from app.vehicle.schemas.catalogue import CatalogueBrowseMode
from app.vehicle.services import catalogue_browse
from app.vehicle.services.catalogue_browse import VariantFilters
from tests import identapi_fixtures as fix
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_catalogue_browse import (
    BRAND,
    KIND,
    TREE_PATH,
    _bearer,
    _browse,
    _connected,
    _fresh_adapter_state,  # noqa: F401 — the autouse fixture resets the adapter between tests
    _tree_requests,
    _v,
)

OLD_KEY = "104001"
NEW_KEY = "104002"


def _generation(name: str, key: str | None, year_from: str | None, year_to: str | None, versions: list[dict]) -> dict:
    return {
        "model": name, "modelFr": None, "modelGroupKey": key, "productionYearFrom": year_from,
        "productionYearTo": year_to, "versions": versions,
    }


def _drilldown_tree() -> dict:
    """«RS3 Limousine» in two keyed generations, «Oldie» in two keyless ones,
    and «A1» in one: the staging shape of 2026-12-04 (Audi)."""

    return fix.tree_body(fix.tree_brand(models=[
        _generation("RS3 Limousine", OLD_KEY, "2014", "2020", [
            _v("01920001", "2.5 TFSI quattro alt", productionFrom="201703", productionTo="202008", fuel="1", gearbox="5", kw=294),
        ]),
        _generation("RS3 Limousine", NEW_KEY, "2020", "0000", [
            _v("01920002", "2.5 TFSI quattro", productionFrom="202010", productionTo="000000", fuel="1", gearbox="5", kw=294),
            _v("01920003", "2.5 TFSI quattro Performance", productionFrom="202303", productionTo="000000", fuel="1", gearbox="5", kw=299),
        ]),
        _generation("Oldie", None, "1982", "1988", [_v("01921001", "105 S", productionFrom="198201", productionTo="198812", fuel="4")]),
        _generation("Oldie", None, "1989", "1994", [_v("01921002", "110 GL", productionFrom="198901", productionTo="199406", fuel="4")]),
        _generation("A1", "104003", "2018", "0000", [
            _v("01922001", "30 TFSI", productionFrom="201811", productionTo="000000", fuel="1", gearbox="1", kw=81),
        ]),
    ]))


def _scope(s) -> dict:
    return {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND}


def test_each_model_is_listed_once_with_its_generations_oldest_first(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    models = catalogue_browse.list_model_groups(db_session, mode=CatalogueBrowseMode.RECORD, **_scope(s)).items

    assert [m.name for m in models] == ["A1", "Oldie", "RS3 Limousine"], "each model once, sorted by name"
    rs3 = models[2]
    assert [(g.model_group_key, g.production_year_from, g.production_year_to) for g in rs3.generations] == [
        (OLD_KEY, 2014, 2020), (NEW_KEY, 2020, None),
    ]
    assert (rs3.production_year_from, rs3.production_year_to) == (2014, None), "the model spans its generations"
    oldie = models[1]
    assert [(g.production_year_from, g.production_year_to) for g in oldie.generations] == [(1982, 1988), (1989, 1994)]
    assert all(g.model_group_key.startswith("m-") for g in oldie.generations), "keyless generations keep keys of ours"
    assert (oldie.production_year_from, oldie.production_year_to) == (1982, 1994)
    assert len(_tree_requests(s)) == 1


def test_current_only_keeps_the_generations_still_produced_and_drops_a_model_without_one(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    models = catalogue_browse.list_model_groups(db_session, mode=CatalogueBrowseMode.BUILD, **_scope(s)).items

    assert [m.name for m in models] == ["A1", "RS3 Limousine"], "«Oldie» has no generation still produced"
    assert [g.model_group_key for g in models[1].generations] == [NEW_KEY]


def test_a_model_scopes_to_every_generation_and_a_generation_narrows_it(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))
    record = CatalogueBrowseMode.RECORD

    def names(**over) -> list[str]:
        return [v.name for v in _browse(db_session, s, mode=record, **over).rows]

    assert names(model="RS3 Limousine") == [
        "2.5 TFSI quattro", "2.5 TFSI quattro alt", "2.5 TFSI quattro Performance",
    ], "«Alle»: both generations"
    assert names(model="RS3 Limousine", model_group_key=OLD_KEY) == ["2.5 TFSI quattro alt"]
    assert names(model="RS3 Limousine", model_group_key=NEW_KEY) == ["2.5 TFSI quattro", "2.5 TFSI quattro Performance"]
    assert names(model="Oldie") == ["105 S", "110 GL"], "keyless generations: both, under keys of ours"
    oldie = catalogue_browse.list_model_groups(db_session, mode=record, **_scope(s)).items[1]
    assert names(model="Oldie", model_group_key=oldie.generations[1].model_group_key) == ["110 GL"]
    assert names(model="Kein Modell") == [], "a name the tree lacks: nothing"
    assert [v.name for v in _browse(db_session, s, model="RS3 Limousine").rows] == [
        "2.5 TFSI quattro", "2.5 TFSI quattro Performance",
    ], "«Nur aktuelle Modelle» still narrows a model to what is produced"
    assert len(_tree_requests(s)) == 1, "the drill-down reads one stored tree"


def test_the_facets_follow_the_model_scope(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    def fuels(**over) -> list[str]:
        result = catalogue_browse.compute_facets(
            db_session, mode=CatalogueBrowseMode.RECORD, model_group_key=None, **_scope(s), **over
        )
        return sorted(result.coded["fuelType"])

    assert fuels() == ["diesel", "petrol"]
    assert fuels(model="RS3 Limousine") == ["petrol"]
    assert fuels(model="Oldie") == ["diesel"]


def test_the_production_years_filter_keeps_a_version_produced_in_the_range(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    def names(year_min: int | None = None, year_max: int | None = None) -> list[str]:
        filters = VariantFilters(year_min=year_min, year_max=year_max)
        return [v.name for v in _browse(db_session, s, filters=filters, mode=CatalogueBrowseMode.RECORD).rows]

    assert names(2019, 2019) == ["30 TFSI", "2.5 TFSI quattro alt"], "built during 2019: still built, and ended 2020-08"
    assert names(year_min=2021) == ["30 TFSI", "2.5 TFSI quattro", "2.5 TFSI quattro Performance"]
    assert names(year_max=1985) == ["105 S"]
    assert names(1988, 1989) == ["105 S", "110 GL"], "ended 1988-12 and started 1989-01: both inside"
    assert names(1995, 2016) == [], "no version produced from 1995 to 2016"


def test_a_model_without_a_brand_is_422_before_anything_is_asked(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    with pytest.raises(UnprocessableEntityError) as refused:
        _browse(db_session, s, brand=None, model_group_key=NEW_KEY, model="RS3 Limousine")
    assert refused.value.details["reason"] == "brand_required"
    assert _tree_requests(s) == []


def test_a_generation_of_another_model_is_422_on_the_page_and_the_facets(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    with pytest.raises(UnprocessableEntityError) as page:
        _browse(db_session, s, model="A1", model_group_key=OLD_KEY, mode=CatalogueBrowseMode.RECORD)
    assert page.value.details == {"reason": "catalogue_generation_not_of_model", "model": "A1", "modelGroupKey": OLD_KEY}
    with pytest.raises(UnprocessableEntityError) as facets:
        catalogue_browse.compute_facets(
            db_session, mode=CatalogueBrowseMode.RECORD, model="A1", model_group_key=OLD_KEY, **_scope(s)
        )
    assert facets.value.details["reason"] == "catalogue_generation_not_of_model"
    with pytest.raises(UnprocessableEntityError):
        _browse(db_session, s, model="Kein Modell", model_group_key=NEW_KEY, mode=CatalogueBrowseMode.RECORD)
    assert len(_tree_requests(s)) == 1


def test_the_endpoints_list_models_and_take_the_model_and_the_years(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    groups = client.get(f"/v1/catalogue/model-groups?brand={BRAND}&mode=record", headers=headers)
    assert groups.status_code == 200, groups.text
    rs3 = groups.json()["items"][2]
    assert rs3 == {
        "name": "RS3 Limousine", "modelSearch": "PRUEFLING", "productionYearFrom": 2014, "productionYearTo": None,
        "generations": [
            {"key": OLD_KEY, "productionYearFrom": 2014, "productionYearTo": 2020},
            {"key": NEW_KEY, "productionYearFrom": 2020, "productionYearTo": None},
        ],
    }

    def variants(query: str) -> list[str]:
        answer = client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record{query}", headers=headers)
        assert answer.status_code == 200, answer.text
        return [v["variantName"] for v in answer.json()["items"]]

    assert variants("&model=RS3%20Limousine") == ["2.5 TFSI quattro", "2.5 TFSI quattro alt", "2.5 TFSI quattro Performance"]
    assert variants(f"&model=RS3%20Limousine&modelGroupKey={OLD_KEY}") == ["2.5 TFSI quattro alt"]
    assert variants("&yearMin=2019&yearMax=2019") == ["30 TFSI", "2.5 TFSI quattro alt"]
    assert variants("&model=RS3%20Limousine&yearMin=2023&kwMin=295") == ["2.5 TFSI quattro Performance"]
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&yearMin=abc", headers=headers).status_code == 422
    assert client.get("/v1/catalogue/variants?model=A1&modelGroupKey=104003", headers=headers).status_code == 422
    other = client.get(f"/v1/catalogue/variants?brand={BRAND}&model=A1&modelGroupKey={OLD_KEY}", headers=headers)
    assert other.status_code == 422 and other.json()["error"]["details"]["reason"] == "catalogue_generation_not_of_model"

    facets = client.get(f"/v1/catalogue/facets?brand={BRAND}&mode=record&model=Oldie", headers=headers)
    assert facets.status_code == 200, facets.text
    assert [f["valueCode"] for f in facets.json()["coded"]["fuelType"]] == ["diesel"]
    assert len(_tree_requests(s)) == 1
