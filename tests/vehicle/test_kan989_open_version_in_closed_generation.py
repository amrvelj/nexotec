"""KAN-989 (Anto's ruling, 2026-12-05): a version with no production end of
its own ends with its generation. In «Neuwagen» a version whose generation
has an end year is not offered as new, and the page, the generation chips
and the year filter read it the same way — a seller never quotes a new car
the factory no longer builds."""

from app.vehicle.schemas.catalogue import CatalogueBrowseMode
from app.vehicle.services import catalogue_browse
from app.vehicle.services.catalogue_browse import VariantFilters
from tests import identapi_fixtures as fix
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_catalogue_browse import BRAND, KIND, TREE_PATH, _browse, _connected, _tree_requests, _v
from tests.vehicle.test_kan981_browse_drilldown import _generation

BUILD = CatalogueBrowseMode.BUILD
RECORD = CatalogueBrowseMode.RECORD
CLOSED_KEY, OPEN_KEY = "109001", "109002"


def _tree() -> dict:
    """A generation closed at model level (2014–2020) holding a version with
    no end of its own, beside a generation still produced."""

    return fix.tree_body(fix.tree_brand(models=[
        _generation("Prüfling Kombi", CLOSED_KEY, "2014", "2020", [
            _v("01989001", "1.4 TSI ohne Ende", productionFrom="201405", productionTo="000000"),
            _v("01989002", "2.0 TDI mit Ende", productionFrom="201405", productionTo="201912"),
        ]),
        _generation("Prüfling Kombi", OPEN_KEY, "2020", "0000", [
            _v("01989003", "1.5 TSI neu", productionFrom="202009", productionTo="000000"),
        ]),
    ]))


def _scope(s) -> dict:
    return {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND}


def _names(db_session, s, **over) -> list[str]:
    return [v.name for v in _browse(db_session, s, **over).rows]


def test_neuwagen_does_not_offer_an_open_version_of_a_closed_generation(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _tree()}))

    assert _names(db_session, s) == ["1.5 TSI neu"], (
        "«Neuwagen»: the version without an end of its own ends with its generation (2020)"
    )
    assert _names(db_session, s, model="Prüfling Kombi") == ["1.5 TSI neu"], "«Alle» reads it the same way"
    assert _names(db_session, s, model_group_key=CLOSED_KEY) == [], "its generation's chip is not offered either"
    chips = catalogue_browse.list_model_groups(db_session, mode=BUILD, **_scope(s)).items
    assert [g.model_group_key for g in chips] == [OPEN_KEY], "the chips and the page agree"
    assert len(_tree_requests(s)) == 1


def test_the_year_filter_and_neuwagen_agree_on_an_open_version_of_a_closed_generation(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _tree()}))

    def years(mode: CatalogueBrowseMode, year_min: int | None, year_max: int | None = None) -> list[str]:
        return _names(db_session, s, mode=mode, filters=VariantFilters(year_min=year_min, year_max=year_max))

    assert years(RECORD, 2023) == ["1.5 TSI neu"], "after its generation's end the version is not produced"
    assert years(BUILD, 2023) == years(BUILD, None) == ["1.5 TSI neu"], "a year filter changes nothing «Neuwagen» kept"
    assert sorted(years(RECORD, 2018, 2018)) == ["1.4 TSI ohne Ende", "2.0 TDI mit Ende"], (
        "outside «Neuwagen» the version is listed, read by its generation's years"
    )



def test_a_generation_with_an_end_but_no_start_offers_no_chip_under_neuwagen(db_session, monkeypatch):
    """A generation the provider sends with an end year and no start year:
    `model_groups` reads its years from its versions, which have none of
    their own end — still, its own end closes it, so «Neuwagen» offers no
    chip whose page would be empty."""

    tree = fix.tree_body(fix.tree_brand(models=[
        _generation("Prüfling Kombi", CLOSED_KEY, None, "2020", [
            _v("01989004", "1.0 TSI ohne Ende", productionFrom="201405", productionTo="000000"),
        ]),
        _generation("Prüfling Kombi", OPEN_KEY, "2020", "0000", [
            _v("01989005", "1.5 TSI neu", productionFrom="202009", productionTo="000000"),
        ]),
    ]))
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: tree}))

    chips = catalogue_browse.list_model_groups(db_session, mode=BUILD, **_scope(s)).items
    assert [g.model_group_key for g in chips] == [OPEN_KEY]
    assert _names(db_session, s) == ["1.5 TSI neu"], "the page agrees with the chips"
    recorded = catalogue_browse.list_model_groups(db_session, mode=RECORD, **_scope(s)).items
    assert sorted(g.model_group_key for g in recorded) == [CLOSED_KEY, OPEN_KEY], "outside «Neuwagen» both are offered"
