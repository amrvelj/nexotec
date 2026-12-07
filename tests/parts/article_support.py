"""KAN-963 test support for the article: a Betrieb with a unit of each kind and an article
group, its locations and settings, and the calls of the article's API."""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from app.platform.organisation.services import setting_store
from tests import parts_support as p
from tests import setting_store_support as store_support
from tests import setup_checklist_support as s


@dataclass(frozen=True)
class Shop:
    dealership_id: uuid.UUID
    boss: dict[str, str]
    # «Stk» takes no decimals, «l» does.
    piece: str
    litre: str
    group: str

    @property
    def url(self) -> str:
        return f"{p.base(self.dealership_id)}/articles"


def _entry(client, dealership_id, headers, path: str, body: dict) -> str:
    response = client.post(f"{p.base(dealership_id)}/{path}", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def unit(client, dealership_id, headers, name: str, *, takes_decimals: bool = False) -> str:
    return _entry(client, dealership_id, headers, "units", {"name": name, "takesDecimals": takes_decimals})


def group(client, dealership_id, headers, name: str) -> str:
    return _entry(client, dealership_id, headers, "article-groups", {"name": name})


def make_shop(client, db_session, dealership_id: uuid.UUID | None = None) -> Shop:
    dealership_id = dealership_id or p.betrieb(client, db_session)
    boss = p.headers(client, db_session, dealership_id, manager=True)
    return Shop(
        dealership_id=dealership_id,
        boss=boss,
        piece=unit(client, dealership_id, boss, "Stk"),
        litre=unit(client, dealership_id, boss, "l", takes_decimals=True),
        group=group(client, dealership_id, boss, "Bremsen"),
    )


def body(shop: Shop, number: str = "BB-V-1182", name: str = "Bremsbeläge vorne (Satz)", **over) -> dict:
    return {"number": number, "name": name, "articleGroupId": shop.group, "unitId": shop.piece, **over}


def create(client, shop: Shop, number: str = "BB-V-1182", name: str = "Bremsbeläge vorne (Satz)", *, headers=None, status=201, **over):
    response = client.post(shop.url, json=body(shop, number, name, **over), headers=headers or shop.boss)
    assert response.status_code == status, response.text
    return response.json()


def change(client, shop: Shop, article: dict, changes: dict, *, headers=None, version=None, status=200):
    response = client.patch(
        f"{shop.url}/{article['id']}",
        json=changes,
        headers={**(headers or shop.boss), "If-Match": str(article["version"] if version is None else version)},
    )
    assert response.status_code == status, response.text
    return response.json()


def reason(refusal: dict) -> str | None:
    return (refusal["error"].get("details") or {}).get("reason")


def found(client, shop: Shop, q: str | None = None, *, headers=None, **params) -> list[str]:
    """The numbers the list answers with, in its order."""

    response = client.get(shop.url, params={**({"q": q} if q is not None else {}), **params}, headers=headers or shop.boss)
    assert response.status_code == 200, response.text
    return [item["number"] for item in response.json()["items"]]


def page(client, shop: Shop, *, headers=None, **params) -> list[dict]:
    """The list's items, in its order."""

    response = client.get(shop.url, params=params, headers=headers or shop.boss)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def read(client, shop: Shop, article: dict, *, headers=None, status=200) -> dict:
    response = client.get(f"{shop.url}/{article['id']}", headers=headers or shop.boss)
    assert response.status_code == status, response.text
    return response.json()


def read_by_number(client, shop: Shop, number: str) -> dict:
    (item,) = [item for item in page(client, shop, q=number) if item["number"] == number]
    return read(client, shop, item)


# --- the shelf -----------------------------------------------------------------------------------


def create_stock(
    client,
    shop: Shop,
    number: str = "BB-V-1182",
    name: str = "Bremsbeläge vorne (Satz)",
    *,
    locations: list[dict],
    headers=None,
    status=201,
    **over,
):
    """A new article kept on the shelf from the start (`POST …/parts/stock-articles`)."""

    response = client.post(
        f"{p.base(shop.dealership_id)}/stock-articles",
        json=body(shop, number, name, locations=locations, **over),
        headers=headers or shop.boss,
    )
    assert response.status_code == status, response.text
    return response.json()


def keep(client, shop: Shop, article: dict, locations: list[dict], *, headers=None, version=None, status=200):
    """«Keep on the shelf» at the locations named."""

    response = client.put(
        f"{shop.url}/{article['id']}/stock-keeping",
        json={"locations": locations},
        headers={**(headers or shop.boss), "If-Match": str(article["version"] if version is None else version)},
    )
    assert response.status_code == status, response.text
    return response.json()


def off_the_shelf(client, shop: Shop, article: dict, location_id: str | None = None, *, headers=None, status=200):
    """Off the shelf at one location, or at every location without one."""

    path = f"{shop.url}/{article['id']}/stock-keeping" + (f"/{location_id}" if location_id else "")
    response = client.delete(path, headers={**(headers or shop.boss), "If-Match": str(article["version"])})
    assert response.status_code == status, response.text
    return response.json()


# --- the Betrieb's locations and settings --------------------------------------------------------


def seat_of(db: Session, dealership_id: uuid.UUID) -> uuid.UUID:
    """The location a new Betrieb is made with."""

    return s.seat_location(db, dealership_id).id


def seat(db: Session, shop: Shop) -> str:
    return str(seat_of(db, shop.dealership_id))


def seat_name(db: Session, shop: Shop) -> str:
    return s.seat_location(db, shop.dealership_id).name


def location(db: Session, shop: Shop, name: str) -> str:
    """A further location of the Betrieb."""

    return str(store_support.add_location(db, shop.dealership_id, name=name))


def setting(db: Session, shop: Shop, key: str, value, *, location_id: str | uuid.UUID | None = None) -> None:
    """The Betrieb's (or a location's) value of `key`, through the store; `None` clears it. A
    number is stored as a decimal."""

    where = uuid.UUID(str(location_id)) if location_id is not None else None
    if value is None:
        stored = setting_store.NOT_SET
    elif isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        stored = Decimal(str(value))
    else:
        stored = value
    version = setting_store.get_slot(db, dealership_id=shop.dealership_id, location_id=where, key=key).version
    setting_store.change_setting(
        db,
        dealership_id=shop.dealership_id,
        location_id=where,
        key=key,
        value=stored,
        expected_version=version,
        actor_id=None,
    )
    db.commit()
