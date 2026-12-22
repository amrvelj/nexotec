"""KAN-1289 (Anto, 2026-12-21, «Fetch the tree»): identification fetches the brand's tree
when none is stored, so a discontinued car gets its generation's end at once (KAN-1283 read it
only from a tree a browse had stored).

One request at most, under the browse's own claim (`catalogue_tree.ensure_tree`); none while the
tree is fresh; none when the version has its own end; none when the answer spans two brands
(guard 5). A failed or refused fetch never fails the identification.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select

from app.integration.models.call_log import CallStatus, IntegrationCallLog
from app.integration.models.entitlement import EntitlementSource, IntegrationEntitlement
from app.integration.models.provider import IntegrationProvider
from app.vehicle.models.catalogue_tree import CatalogueTreeSnapshot
from app.vehicle.services import catalogue_details, catalogue_tree
from app.vehicle.services import identification as identification_service
from app.vehicle.services.identification_types import IdentificationOutcome, NewPriceSource
from tests import identapi_fixtures as fix
from tests import identapi_support as fx
from tests.colour_tyre_code_map_support import seed_colour_tyre_code_map
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_catalogue_browse import (
    BRAND,
    TREE_PATH,
    _bearer,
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

BEST_MATCH_PATH = f"/vehiclematch/typeapproval/{fix.DEMO_TYPE_APPROVAL}/58900"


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

    assert len(s.fake.api_requests_to(TREE_PATH)) == 1, "the tree was asked, and refused"
    assert candidate.model_year_to is None


def _age_last_failure(db_session, by: dt.timedelta) -> None:
    for row in db_session.scalars(select(CatalogueTreeSnapshot)).all():
        db_session.refresh(row)
        row.last_failed_at = row.last_failed_at - by
        row.last_attempt_at = row.last_attempt_at - by
    for call in db_session.scalars(select(IntegrationCallLog)).all():
        db_session.refresh(call)
        call.created_at = call.created_at - by
    db_session.commit()


def test_after_a_refusal_identification_waits_a_day_before_asking_again(db_session, monkeypatch):
    """A brand auto-i-dat will not give costs one counted request a day, not one per identification."""

    s = _setup(db_session, monkeypatch, tree_status=403)
    _identify(db_session, s)
    _identify(db_session, s)
    assert len(s.fake.api_requests_to(TREE_PATH)) == 1, "refused: not asked again straight away"

    _age_last_failure(db_session, catalogue_tree.RETRY_AFTER_FAILURE + dt.timedelta(minutes=1))
    _identify(db_session, s)
    assert len(s.fake.api_requests_to(TREE_PATH)) == 1, "a refusal is no failure: still not asked after 15 minutes"

    _age_last_failure(db_session, catalogue_tree.IDENTIFICATION_RETRY_AFTER_REFUSAL)
    _identify(db_session, s)
    assert len(s.fake.api_requests_to(TREE_PATH)) == 2, "a day later it is asked again"


def test_after_a_failure_identification_waits_before_asking_again(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch, tree_status=503)
    _identify(db_session, s)
    asked = len(s.fake.api_requests_to(TREE_PATH))
    _identify(db_session, s)
    assert len(s.fake.api_requests_to(TREE_PATH)) == asked, "failed: not asked again within 15 minutes"

    _age_last_failure(db_session, catalogue_tree.RETRY_AFTER_FAILURE)
    s.fake.api_status.pop(TREE_PATH)
    _identify(db_session, s)
    assert len(s.fake.api_requests_to(TREE_PATH)) == asked + 1, "after the wait it is asked, and answers"
    assert _stored(db_session).model_year_to == GENERATION_END, "the end the first visit left empty is filled"


def test_after_a_failed_fetch_a_browse_fills_the_end(client, db_session, monkeypatch):
    s = _setup(db_session, monkeypatch, tree_status=503)
    _identify(db_session, s)
    assert _stored(db_session).model_year_to is None

    s.fake.api_status.pop(TREE_PATH)
    shown = client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record", headers=_bearer(s.connection.tenant_id, s.user.id))
    assert shown.status_code == 200, shown.text
    assert _stored(db_session).model_year_to == GENERATION_END


def test_an_unexpected_error_around_the_tree_never_fails_the_identification(db_session, monkeypatch):
    s = _setup(db_session, monkeypatch)

    def boom(*_args, **_kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(catalogue_tree, "ensure_tree", boom)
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


class _Betrieb:
    def __init__(self, fake, connection, user):
        self.fake, self.connection, self.user = fake, connection, user


def test_one_betriebs_refusal_never_holds_back_another_betriebs_fetch(db_session, monkeypatch):
    """A 403 is that request declined, not a licence verdict (KAN-918): Betrieb A's refused tree
    request never stops Betrieb B, whose request auto-i-dat answers, from asking (KAN-1289 review)."""

    a = _setup(db_session, monkeypatch, tree_status=403)
    _identify(db_session, a)
    assert len(a.fake.api_requests_to(TREE_PATH)) == 1

    a.fake.api_status.pop(TREE_PATH)
    provider = db_session.scalar(select(IntegrationProvider))
    connection_b = fx.make_connection(db_session, provider, tenant_id=uuid.uuid4(), secrets=a.secrets)
    user_b = fx.make_user(db_session, tenant_id=connection_b.tenant_id, email="b.kan1289@example.test")
    _identify(db_session, _Betrieb(a.fake, connection_b, user_b))

    assert len(a.fake.api_requests_to(TREE_PATH)) == 2, "Betrieb B asks for itself"
    assert _stored(db_session).model_year_to == GENERATION_END


def _best_match(db_session, s):
    return identification_service.propose_best_match(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id,
        type_approval_number=fix.DEMO_TYPE_APPROVAL, new_price=Decimal(58900), new_price_source=NewPriceSource.DOCUMENT,
    )


def _best_match_setup(db_session, monkeypatch):
    bodies = {BEST_MATCH_PATH: fix.match_body(1), TREE_PATH: _tree()}
    return _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))


def test_the_best_match_stores_the_generations_end(db_session, monkeypatch):
    s = _best_match_setup(db_session, monkeypatch)

    _best_match(db_session, s)

    assert len(s.fake.api_requests_to(TREE_PATH)) == 1
    assert _stored(db_session).model_year_to == GENERATION_END


def test_without_the_catalogue_option_the_best_match_asks_no_tree(db_session, monkeypatch):
    """The best match is asked on its own capability, with no `ident_basis` check: the tree's
    licence check before its counted request is `ensure_generation_tree`'s alone."""

    s = _best_match_setup(db_session, monkeypatch)
    db_session.add(
        IntegrationEntitlement(
            connection_id=s.connection.id, capability_code="ident_basis", granted=False,
            source=EntitlementSource.PROBED, checked_at=dt.datetime.now(dt.UTC),
        )
    )
    db_session.commit()

    _best_match(db_session, s)

    assert s.fake.api_requests_to(TREE_PATH) == []
    assert _stored(db_session).model_year_to is None


def test_a_refusal_of_one_brand_never_holds_back_another_brands_fetch(db_session, monkeypatch):
    """The refusal wait is this connection's and this brand's (KAN-1289 review): a 403 the
    connection got on another brand's tree leaves this brand's fetch alone."""

    s = _setup(db_session, monkeypatch)
    db_session.add(
        IntegrationCallLog(
            connection_id=s.connection.id, tenant_id=s.connection.tenant_id, capability="vehiclecatalog_brands",
            status=CallStatus.ERROR, duration_ms=5, correlation_id=uuid.uuid4(), http_status=403,
            purpose=catalogue_tree.TREE_PURPOSE,
        )
    )
    db_session.commit()

    _identify(db_session, s)

    assert len(s.fake.api_requests_to(TREE_PATH)) == 1, "this brand's tree is asked"
    assert _stored(db_session).model_year_to == GENERATION_END


def test_a_later_refusal_on_another_brand_never_holds_back_this_brands_fetch(db_session, monkeypatch):
    """Betrieb A is refused this brand's tree; Betrieb B, refused another brand's tree later,
    still asks this brand's: only B's own 403 within the minute this brand's row recorded counts."""

    a = _setup(db_session, monkeypatch, tree_status=403)
    _identify(db_session, a)
    _age_last_failure(db_session, dt.timedelta(hours=2))

    a.fake.api_status.pop(TREE_PATH)
    provider = db_session.scalar(select(IntegrationProvider))
    connection_b = fx.make_connection(db_session, provider, tenant_id=uuid.uuid4(), secrets=a.secrets)
    user_b = fx.make_user(db_session, tenant_id=connection_b.tenant_id, email="b2.kan1289@example.test")
    db_session.add(
        IntegrationCallLog(
            connection_id=connection_b.id, tenant_id=connection_b.tenant_id, capability="vehiclecatalog_brands",
            status=CallStatus.ERROR, duration_ms=5, correlation_id=uuid.uuid4(), http_status=403,
            purpose=catalogue_tree.TREE_PURPOSE,
        )
    )
    db_session.commit()

    _identify(db_session, _Betrieb(a.fake, connection_b, user_b))

    assert len(a.fake.api_requests_to(TREE_PATH)) == 2, "Betrieb B asks this brand's tree"
    assert _stored(db_session).model_year_to == GENERATION_END
