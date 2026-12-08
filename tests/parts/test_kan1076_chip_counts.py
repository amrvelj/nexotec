"""KAN-1076: T2's chips say how many articles each holds — «Alle» and the four marks, the
Betrieb's own, read with the list's right (`parts_articles`), whatever the search and the
filters (as the Sales list's «Alle»). Each count is exact below the count threshold and «at
least» above it, as the list's `total` (U-07). A merged article is in none."""

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import update

from app.core.permissions import AccessRole, ModuleCode
from app.parts.models.article import Article
from app.parts.services import article_grid
from tests import parts_support as p
from tests.parts import article_support as a
from tests.parts.test_kan963_article_prices import _age, _prices


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    shop = a.make_shop(client, db_session)
    a.setting(db_session, shop, "parts.prices_entered", "gross")
    return shop


def _counts(client, shop: a.Shop, headers=None):
    return client.get(f"{shop.url}/chip-counts", headers=headers or shop.boss)


def _numbers(counts: dict) -> dict[str, tuple[int, bool]]:
    return {chip: (value["count"], value["isEstimate"]) for chip, value in counts.items()}


def _set(db_session, article: dict, **values) -> None:
    db_session.execute(update(Article).where(Article.id == uuid.UUID(article["id"])).values(**values))
    db_session.commit()


def test_each_chip_counts_the_articles_its_list_holds(client, db_session, shop):
    seat = a.seat(db_session, shop)
    old = a.create(client, shop, "GL-H7-55W", "Glühlampe H7 55 W", **_prices(seat, entered="gross", listPrice="4.90"))
    a.create(client, shop, "FI-OEL-2241", "Ölfilter", **_prices(seat, entered="gross", listPrice="12.00"))
    unchecked = a.create(client, shop, "BB-V-1182", "Bremsbeläge vorne (Satz)")
    inactive = a.create(client, shop, "BS-V-3340", "Bremsscheibe vorne")
    merged = a.create(client, shop, "BS-V-3341", "Bremsscheibe vorne (doppelt)")
    _set(db_session, unchecked, is_unchecked=True)
    _set(db_session, inactive, is_active=False)
    # A merged article is no longer listed (ruling 205), so it is in no chip.
    _set(db_session, merged, merged_into_article_id=uuid.UUID(inactive["id"]), is_active=False)
    _age(db_session, old["id"], "list", 200)
    a.setting(db_session, shop, "parts.list_price_old_months", 6, location_id=seat)

    response = _counts(client, shop)

    assert response.status_code == 200, response.text
    assert _numbers(response.json()) == {
        "all": (4, False),
        "withoutStock": (4, False),
        "unchecked": (1, False),
        "inactive": (1, False),
        "listPriceOld": (1, False),
    }
    # Each count is what its chip's list holds.
    assert len(a.found(client, shop)) == 4
    for chip, key in (("without_stock", "withoutStock"), ("unchecked", "unchecked"), ("inactive", "inactive"),
                      ("list_price_old", "listPriceOld")):
        assert len(a.found(client, shop, chip=chip)) == response.json()[key]["count"], chip


def test_the_counts_do_not_follow_the_search(client, db_session, shop):
    a.create(client, shop, "BB-V-1182", "Bremsbeläge vorne (Satz)")
    a.create(client, shop, "FI-OEL-2241", "Ölfilter")

    counts = client.get(f"{shop.url}/chip-counts", params={"q": "oelfilter"}, headers=shop.boss).json()

    assert counts["all"] == {"count": 2, "isEstimate": False}


def test_a_count_above_the_threshold_is_an_estimate_as_the_lists_total(client, db_session, shop, monkeypatch):
    for index in range(3):
        a.create(client, shop, f"X-{index}", f"Artikel {index}")
    monkeypatch.setattr(article_grid, "get_settings", lambda: SimpleNamespace(count_exact_threshold=2))

    counts = _numbers(_counts(client, shop).json())

    assert counts["all"] == (2, True)
    assert counts["unchecked"] == (0, False)


def test_the_counts_are_the_betriebs_own(client, db_session, shop):
    other = a.make_shop(client, db_session, p.betrieb(client, db_session))
    a.create(client, other, "X-1", "Fremder Artikel")
    a.create(client, shop, "BB-V-1182", "Bremsbeläge vorne (Satz)")

    assert _counts(client, shop).json()["all"]["count"] == 1
    # Another Betrieb's path is 404 (rule 7).
    assert client.get(f"{other.url}/chip-counts", headers=shop.boss).status_code == 404


@pytest.mark.parametrize("roles", [{AccessRole.TECHNICIAN}, {AccessRole.SALES}])
def test_a_role_that_reads_no_article_reads_no_count(client, db_session, shop, roles):
    other = p.headers(client, db_session, shop.dealership_id, roles=frozenset(roles))

    assert _counts(client, shop, other).status_code == 403


def test_the_desk_reads_the_counts(client, db_session, shop):
    desk = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.AFTERSALES}))

    assert _counts(client, shop, desk).status_code == 200


def test_without_aftersales_the_counts_are_404(client, db_session):
    dealership_id = p.betrieb(client, db_session, modules=(ModuleCode.SALES, ModuleCode.PARTS))
    boss = p.headers(client, db_session, dealership_id, manager=True)

    assert client.get(f"{p.base(dealership_id)}/articles/chip-counts", headers=boss).status_code == 404
