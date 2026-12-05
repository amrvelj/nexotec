"""KAN-963 test support for the article: a Betrieb with a unit of each kind and an article
group, and the calls of the article's API."""

import uuid
from dataclasses import dataclass

from tests import parts_support as p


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
