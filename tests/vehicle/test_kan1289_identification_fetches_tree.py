"""KAN-1289 (Anto, 2026-12-21, «Fetch the tree»): identification fetches the brand's tree
when none is stored, so a discontinued car gets its generation's end at once (KAN-1283 read it
only from a tree a browse had stored).

One request at most, under the browse's own claim (`catalogue_tree.ensure_tree`); none while the
tree is fresh; none when the version has its own end; none when the answer spans two brands
(guard 5). A failed or refused fetch never fails the identification.
"""

from __future__ import annotations

from app.vehicle.services import catalogue_details
from app.vehicle.services import identification as identification_service
from app.vehicle.services.identification_types import IdentificationOutcome
from tests import identapi_fixtures as fix
from tests.colour_tyre_code_map_support import seed_colour_tyre_code_map
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_catalogue_browse import (
    TREE_PATH,
    _connected,
    _fresh_adapter_state,  # noqa: F401 - the autouse fixture that resets the adapter after each test
)
from tests.vehicle.test_kan1283_stored_generation_end import (
    GENERATION_END,
    OPTIONS_IN_2019,
    TYPENSCHEIN_PATH,
    _stored,
    _tree,
)


def _identify(db_session, s):
    result = identification_service.identify(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, query=fix.DEMO_TYPE_APPROVAL
    )
    assert result.outcome is IdentificationOutcome.VARIANTS, result
    return result


def _setup(db_session, monkeypatch, *, catalog: list[dict] | None = None, tree_status: int | None = None):
    bodies = {TYPENSCHEIN_PATH: fix.body(catalog or [fix.catalog_variant()]), TREE_PATH: _tree()}
    status = {TREE_PATH: tree_status} if tree_status is not None else {}
    return _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies, api_status=status))


def test_an_identification_without_a_stored_tree_fetches_it_and_stores_the_generations_end(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch)

    (candidate,) = _identify(db_session, s).variants

    assert len(s.fake.api_requests_to(TREE_PATH)) == 1, "the brand's tree is asked once"
    assert candidate.model_year_to == GENERATION_END
    assert _stored(db_session).model_year_to == GENERATION_END


def test_a_fresh_tree_is_not_asked_again(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch)

    _identify(db_session, s)
    _identify(db_session, s)

    assert len(s.fake.api_requests_to(TREE_PATH)) == 1, "the second identification reads the stored tree"


def test_a_version_with_its_own_end_asks_no_tree(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch, catalog=[fix.catalog_variant(productionEnd="2017-08-01T00:00:00")])

    _identify(db_session, s)

    assert s.fake.api_requests_to(TREE_PATH) == []
    assert _stored(db_session).model_year_to == 2017


def test_an_answer_spanning_two_brands_asks_no_tree(db_session, monkeypatch):
    """One tree request at most (guard 5): two brands would need two, so none is asked."""

    other = fix.catalog_variant(fzkey="01911099", brand="Andere Marke", version="Anders 1.0")
    s = _setup(db_session, monkeypatch, catalog=[fix.catalog_variant(), other])

    _identify(db_session, s)

    assert s.fake.api_requests_to(TREE_PATH) == []
    assert _stored(db_session).model_year_to is None


def test_a_failed_tree_fetch_never_fails_the_identification(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch, tree_status=503)

    (candidate,) = _identify(db_session, s).variants

    assert s.fake.api_requests_to(TREE_PATH), "the tree was asked"
    assert candidate.model_year_to is None and _stored(db_session).model_year_to is None


def test_a_refused_tree_fetch_never_fails_the_identification(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch, tree_status=403)

    (candidate,) = _identify(db_session, s).variants

    assert candidate.model_year_to is None


def test_the_option_list_asks_for_the_generations_end_with_no_browse_before(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch)
    bodies = fix.detail_bodies()
    bodies[OPTIONS_IN_2019] = bodies.pop(fix.OPTIONS_PATH)
    s.fake.api_bodies.update(bodies)
    seed_colour_tyre_code_map(db_session)

    _identify(db_session, s)
    catalogue_details.load_on_open(
        db_session, tenant_id=s.connection.tenant_id, variant=_stored(db_session), actor_id=s.user.id
    )

    assert s.fake.api_requests_to(OPTIONS_IN_2019), "the options are asked for 2019"
    assert not s.fake.api_requests_to(fix.OPTIONS_PATH), "never for year 0"
