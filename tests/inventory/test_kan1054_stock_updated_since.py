"""KAN-1054 (PRD-Stock FR-I-20) — `GET /v1/inventory/stock-items?updatedSince=…`,
the incremental-sync filter: rows whose `updated_at` is at or after the
instant, combined with the grid's filters, sort and cursor; an unparseable or
offset-less value is 422; a configuration-label refresh counts as an update.
On Postgres.
"""

import datetime as dt
import uuid
from urllib.parse import quote

from app.inventory.models.stock_item import StockItem
from app.inventory.public import refresh_configuration_labels
from tests.inventory.test_inventory_configuration_label_refresh import _backdate, _edit_variant, _stocked
from tests.inventory.test_inventory_purchase_configuration_vin import _configuration, _pipeline_item

_BASE = dt.datetime(2026, 11, 1, 8, 0, tzinfo=dt.UTC)


def _set_updated_at(db, item: dict, when: dt.datetime) -> None:
    row = db.get(StockItem, uuid.UUID(item["id"]))
    row.updated_at = when
    db.commit()


def _ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


def _list(client, token: str, query: str):
    return client.get(f"/v1/inventory/stock-items?{query}", headers={"Authorization": f"Bearer {token}"})


def _since(instant: dt.datetime) -> str:
    return "updatedSince=" + quote(instant.isoformat())


def _three_items(client, db_session) -> tuple[str, dict, dict, dict]:
    token, _configuration_id, old = _stocked(client, db_session)
    at = _pipeline_item(client, token, _configuration(db_session, token, vin=None))
    new = _pipeline_item(client, token, _configuration(db_session, token, vin=None))
    _set_updated_at(db_session, old, _BASE - dt.timedelta(seconds=1))
    _set_updated_at(db_session, at, _BASE)
    _set_updated_at(db_session, new, _BASE + dt.timedelta(hours=3))
    return token, old, at, new


def test_only_rows_updated_at_or_after_the_instant_are_listed(client, db_session):
    token, old, at, new = _three_items(client, db_session)

    listed = _ids(_list(client, token, _since(_BASE)))

    assert set(listed) == {at["id"], new["id"]}  # at the instant counts; one second before does not
    assert old["id"] not in listed
    assert set(_ids(_list(client, token, ""))) == {old["id"], at["id"], new["id"]}  # without it: as before


def test_an_offset_other_than_utc_is_the_same_instant(client, db_session):
    token, _old, at, new = _three_items(client, db_session)
    zurich = _BASE.astimezone(dt.timezone(dt.timedelta(hours=1)))  # 09:00+01:00 == 08:00Z

    assert set(_ids(_list(client, token, _since(zurich)))) == {at["id"], new["id"]}
    assert set(_ids(_list(client, token, "updatedSince=2026-11-01T08:00:00Z"))) == {at["id"], new["id"]}


def test_it_combines_with_the_sort_and_the_cursor(client, db_session):
    token, _old, at, new = _three_items(client, db_session)

    first = _list(client, token, f"{_since(_BASE)}&sort=updatedAt:asc&limit=1")
    assert _ids(first) == [at["id"]]
    cursor = first.json()["nextCursor"]
    assert cursor
    second = _list(client, token, f"{_since(_BASE)}&sort=updatedAt:asc&limit=1&cursor={quote(cursor)}")
    assert _ids(second) == [new["id"]]
    assert second.json()["nextCursor"] is None
    assert first.json()["total"] == 2


def test_it_combines_with_a_grid_filter(client, db_session):
    token, _old, _at, _new = _three_items(client, db_session)

    assert _ids(_list(client, token, f"{_since(_BASE)}&filter=lifecycleStatus:is:in_stock")) == []
    assert len(_ids(_list(client, token, f"{_since(_BASE)}&filter=lifecycleStatus:is:pipeline"))) == 2


def test_an_unparseable_or_offsetless_value_is_422(client, db_session):
    token, _configuration_id, _item = _stocked(client, db_session)

    # Not RFC 3339: words, an impossible date, no offset, a Unix timestamp, no seconds, a date alone.
    for value in ("yesterday", "2026-13-01T00:00:00Z", "2026-11-01T08:00:00", "1700000000", "2026-11-01T08:00Z",
                  "2026-11-01"):
        response = _list(client, token, f"updatedSince={quote(value)}")
        assert response.status_code == 422, (value, response.text)


def test_a_configuration_label_refresh_counts_as_an_update(client, db_session):
    token, configuration_id, item = _stocked(client, db_session)
    then = _backdate(db_session, item, hours=30)
    instant = then + dt.timedelta(hours=1)
    assert _ids(_list(client, token, _since(instant))) == []

    _edit_variant(db_session, token, configuration_id, "2.0 TDI Style")
    assert refresh_configuration_labels(db_session) == 1

    assert _ids(_list(client, token, _since(instant))) == [item["id"]]
