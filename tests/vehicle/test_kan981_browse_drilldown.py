"""KAN-981 (Anto's ruling, 2026-12-04): the catalogue browse drills down
model → generation → filters. The model-group list carries each group's
model name beside its generation, so the screen lists each model once; a
`model` scope reads every generation of it (the «Alle» chip); a year filter
reads the production range. Everything comes from the brand's stored tree
(ADR-112 as amended): one provider request, the first open's, and none after.
"""

import pytest

from app.core.errors import UnprocessableEntityError
from app.vehicle.schemas.catalogue import CatalogueBrowseMode
from app.vehicle.services import catalogue_browse
from app.vehicle.services.catalogue_browse import VariantFilters
from tests import identapi_fixtures as fix
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_catalogue_browse import BRAND, KIND, TREE_PATH, _bearer, _browse, _connected, _tree_requests, _v

RECORD = CatalogueBrowseMode.RECORD
OLD_KEY, NEW_KEY, OTHER_KEY = "105001", "105002", "105003"


def _generation(model: str, key: str, year_from: str | None, year_to: str | None, versions: list[dict]) -> dict:
    return {"model": model, "modelFr": None, "modelGroupKey": key, "productionYearFrom": year_from,
            "productionYearTo": year_to, "versions": versions}


def _drilldown_tree() -> dict:
    """One model in two generations under the provider's keys, and another model."""

    return fix.tree_body(fix.tree_brand(models=[
        _generation("Prüfling Limousine", OLD_KEY, "2014", "2020", [
            _v("01921001", "2.5 TFSI alt", productionFrom="201405", productionTo="202006", fuel="1", gearbox="5"),
            _v("01921002", "2.0 TDI alt", productionFrom="201601", productionTo="201812", fuel="3", gearbox="5"),
        ]),
        _generation("Prüfling Limousine", NEW_KEY, "2020", "0000", [
            _v("01922001", "2.5 TFSI neu", productionFrom="202008", productionTo="000000", fuel="1", gearbox="5"),
        ]),
        _generation("Muster Avant", OTHER_KEY, "1994", "1995", [
            _v("01923001", "2.2 Turbo", productionFrom="199403", productionTo="199507", fuel="4", gearbox="1"),
        ]),
    ]))


def _scope(s) -> dict:
    return {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND}


def _names(db_session, s, **over) -> list[str]:
    return [v.name for v in _browse(db_session, s, mode=RECORD, **over).rows]


def test_each_generation_names_its_model_so_the_model_list_has_each_model_once(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    groups = catalogue_browse.list_model_groups(db_session, mode=RECORD, **_scope(s)).items

    assert sorted((g.model, g.description, g.model_group_key) for g in groups) == [
        ("Muster Avant", "Muster Avant (1994-1995)", OTHER_KEY),
        ("Prüfling Limousine", "Prüfling Limousine (2014-2020)", OLD_KEY),
        ("Prüfling Limousine", "Prüfling Limousine (2020-)", NEW_KEY),
    ]
    assert sorted({g.model for g in groups}) == ["Muster Avant", "Prüfling Limousine"], "each model once"
    built = catalogue_browse.list_model_groups(db_session, mode=CatalogueBrowseMode.BUILD, **_scope(s)).items
    assert [(g.model, g.model_group_key) for g in built] == [("Prüfling Limousine", NEW_KEY)], (
        "«Neuwagen» offers only what is still produced, the generation included"
    )


def test_a_model_scope_reads_every_generation_and_a_generation_narrows_it(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    assert _names(db_session, s, model="Prüfling Limousine") == ["2.0 TDI alt", "2.5 TFSI alt", "2.5 TFSI neu"], (
        "«Alle»: every generation of the model, no other model"
    )
    assert _names(db_session, s, model_group_key=NEW_KEY) == ["2.5 TFSI neu"], "a generation chip narrows to it"
    assert _names(db_session, s, model="Prüfling Limousine", model_group_key=OLD_KEY) == ["2.0 TDI alt", "2.5 TFSI alt"]
    assert _names(db_session, s, model="Muster Avant", model_group_key=OLD_KEY) == [], "both scopes hold"
    assert _names(db_session, s, model="Prüfling") == [], "a model is its exact name, never a prefix"
    assert [v.name for v in _browse(db_session, s, model="Prüfling Limousine").rows] == ["2.5 TFSI neu"], (
        "«Neuwagen» still limits a model to what is in production"
    )
    assert len(_tree_requests(s)) == 1, "one tree, fetched on the first open; the drill-down asks nothing more"


def test_the_year_filter_keeps_the_versions_produced_in_the_range(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    def years(year_min: int | None, year_max: int | None) -> list[str]:
        return _names(db_session, s, filters=VariantFilters(year_min=year_min, year_max=year_max))

    assert years(2019, 2019) == ["2.5 TFSI alt"], "produced 2014-05 to 2020-06; the TDI ended in 2018"
    assert years(2020, 2020) == ["2.5 TFSI alt", "2.5 TFSI neu"], "a year both generations were built in"
    assert years(2023, None) == ["2.5 TFSI neu"], "no end: still produced"
    assert years(None, 1995) == ["2.2 Turbo"]
    assert years(1996, 2013) == [], "no version built in those years"
    assert years(2017, 2016) == [], "an empty range keeps nothing"
    assert len(_tree_requests(s)) == 1


def test_a_version_without_its_own_dates_reads_its_generations_years(db_session, monkeypatch):
    """The year filter's fallbacks: a version the provider sends without its
    own production dates is read by its generation's years — the start and
    the end alike, as `model_groups` shows the generation; one without any
    start is dropped once a year is asked (a filter keeps what is known)."""

    tree = fix.tree_body(fix.tree_brand(models=[
        _generation("Ohne Daten", OLD_KEY, "2010", "2015", [
            _v("01924001", "Generation 2010-2015", productionFrom=None, productionTo=None),
        ]),
        _generation("Ohne Jahre", NEW_KEY, None, None, [
            _v("01924002", "Ganz ohne Daten", productionFrom=None, productionTo=None),
        ]),
    ]))
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: tree}))

    def years(year_min: int | None, year_max: int | None) -> list[str]:
        return _names(db_session, s, filters=VariantFilters(year_min=year_min, year_max=year_max))

    assert sorted(_names(db_session, s)) == ["Ganz ohne Daten", "Generation 2010-2015"], "without a year, both are listed"
    assert years(2012, 2012) == ["Generation 2010-2015"], "the generation's start and end stand in for its own"
    assert years(2009, 2009) == [], "the generation's start: not built before 2010"
    assert years(2016, None) == [], "the generation's end: not built after 2015, though its own end is unknown"
    assert years(None, 2030) == ["Generation 2010-2015"], "no start at all: dropped once a year is asked"
    assert len(_tree_requests(s)) == 1


def test_facets_follow_the_model_scope(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    def gearboxes(**over) -> list[str]:
        args = {**_scope(s), "model_group_key": None, "mode": RECORD, **over}
        facets = catalogue_browse.compute_facets(db_session, **args)
        return sorted(facets.coded["transmission"])

    model = gearboxes(model="Prüfling Limousine")
    assert model == sorted(set(gearboxes(model_group_key=OLD_KEY)) | set(gearboxes(model_group_key=NEW_KEY))), (
        "a model's facets are its generations'"
    )
    assert set(gearboxes(model="Muster Avant")) - set(model), "the other model's gearbox is not offered for this one"
    assert set(gearboxes()) == set(model) | set(gearboxes(model="Muster Avant"))


def test_a_model_without_its_brand_is_422_and_nothing_is_sent(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))

    with pytest.raises(UnprocessableEntityError) as refused:
        _browse(db_session, s, brand=None, model_group_key=NEW_KEY, model="Prüfling Limousine")
    assert refused.value.details["reason"] == "brand_required"
    with pytest.raises(UnprocessableEntityError) as facets:
        catalogue_browse.compute_facets(
            db_session, **{**_scope(s), "brand": None}, model_group_key=None, model="Prüfling Limousine"
        )
    assert facets.value.details["reason"] == "brand_required"
    assert _tree_requests(s) == []


def test_the_endpoints_carry_the_model_and_take_model_and_year(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _drilldown_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    groups = client.get(f"/v1/catalogue/model-groups?brand={BRAND}&mode=record", headers=headers)
    assert groups.status_code == 200, groups.text
    assert sorted((g["model"], g["key"]) for g in groups.json()["items"]) == [
        ("Muster Avant", OTHER_KEY), ("Prüfling Limousine", OLD_KEY), ("Prüfling Limousine", NEW_KEY),
    ]

    def variants(query: str) -> list[str]:
        answer = client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record{query}", headers=headers)
        assert answer.status_code == 200, answer.text
        return [v["variantName"] for v in answer.json()["items"]]

    assert variants("&model=Prüfling Limousine") == ["2.0 TDI alt", "2.5 TFSI alt", "2.5 TFSI neu"]
    assert variants("&model=Prüfling Limousine&yearMin=2019&yearMax=2019") == ["2.5 TFSI alt"]
    facets = client.get(f"/v1/catalogue/facets?brand={BRAND}&mode=record&model=Muster Avant", headers=headers)
    assert facets.status_code == 200, facets.text
    assert len(facets.json()["coded"]["transmission"]) == 1
    assert client.get(f"/v1/catalogue/variants?model=Muster Avant&modelGroupKey={OTHER_KEY}", headers=headers).status_code == 422
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&yearMin=year", headers=headers).status_code == 422
    assert len(_tree_requests(s)) == 1
