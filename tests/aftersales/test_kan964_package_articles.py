"""KAN-964 PR-6 and PR-7: the article in the service catalogue, on an accepted job and on the phone
(slice 2, sections 3.7 and 3.10; criteria 4, 5 and 6; checks 124, 136, 142 and 151).

- A package holds article positions: the article and a quantity in its unit (criterion 5). The
  article is the Betrieb's own and active; the quantity follows Parts' one rule.
- Put onto a job, the position is priced like a typed one, with the price of that day, and names
  its source (check 151). The hold «only when the job is accepted» comes with AS2-04 (KAN-965).
- An article on an accepted job is an addition through AS2-11's one function: a package with an
  article lands on the job's «Ergänzung» (check 136); a lower quantity, or lowering and raising
  back, asks nothing (check 142).
- The number and name follow the article overnight; a sister Betrieb's copy finds the article by
  its number.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.aftersales.models.service_package import ServicePackagePosition
from app.aftersales.services import package_labels
from app.aftersales.services import service_packages as catalogue
from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from tests.aftersales.service_order_support import Betrieb, headers, make_betrieb, set_setting
from tests.aftersales.test_kan818_service_catalogue import _session
from tests.aftersales.test_kan964_article_position import (
    PRICES_ENTERED,
    _accept,
    _add_article,
    _article,
    _group,
    _job_order,
    _ok,
    _parts,
    _reason,
    _set_prices,
    _unit,
)
from tests.platform.test_configuration_copy import _copy, _entitle, _pair
from tests.response_text import without_ids_and_times


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    made = make_betrieb(client, db_session)
    set_setting(db_session, made.id, PRICES_ENTERED, "net")
    return made


@pytest.fixture()
def piece(client, betrieb) -> str:
    return _unit(client, betrieb, "Stk")


@pytest.fixture()
def group(client, betrieb) -> str:
    return _group(client, betrieb, "Verschleissteile", markup="40")


def _base(betrieb: Betrieb) -> str:
    return f"/v1/dealerships/{betrieb.id}/aftersales/service-packages"


def _boss(betrieb: Betrieb, **extra) -> dict[str, str]:
    return headers(betrieb, manager=True, **extra)


def _article_position(article: dict, quantity: str = "2", text: str = "") -> dict:
    return {"kind": "article", "text": text, "articleId": article["id"], "quantity": quantity}


def _package(client, betrieb, *positions: dict, name: str = "Wischer vorne") -> dict:
    return _ok(client.post(_base(betrieb), json={"name": name, "positions": list(positions)},
                           headers=_boss(betrieb)), 201)


def _put_on_job(client, betrieb, order: dict, job_id: str, package_id: str):
    return client.post(f"/v1/service-orders/{order['id']}/jobs/{job_id}/service-packages",
                       json={"servicePackageId": package_id}, headers=headers(betrieb, if_match=order["version"]))


def _article_lines(order: dict, job_id: str) -> list[dict]:
    job = next(job for job in order["jobs"] if job["id"] == job_id)
    return [p for p in job["positions"] if p["kind"] == "article"]


def _deactivate(client, betrieb, article: dict) -> dict:
    return _ok(client.patch(_parts(betrieb, f"articles/{article['id']}"), json={"isActive": False},
                            headers={**_boss(betrieb), "If-Match": str(article["version"])}))


# --- criterion 5: the package holds an article --------------------------------------------------


def test_a_package_holds_an_article_and_its_quantity_and_names_it_like_the_article(client, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")

    package = _package(client, betrieb, _article_position(article, "2"),
                       _article_position(article, "1", text="Reserve-Wischerblatt"))

    first, second = package["positions"]
    # An empty text stays empty: the job takes the article's name of that day (ADR-353).
    assert (first["kind"], first["text"]) == ("article", "")
    assert first["article"] == {"articleId": article["id"], "number": "WB-600", "name": "Wischerblatt",
                                "quantity": "2.000", "unitName": "Stk", "unitTakesDecimals": False,
                                "articleActive": True}
    assert (first["labourCategoryId"], first["time"], first["checkNeeded"]) == (None, None, False)
    assert (second["text"], second["article"]["quantity"]) == ("Reserve-Wischerblatt", "1.000")
    # Read back as written.
    again = _ok(client.get(f"{_base(betrieb)}/{package['id']}", headers=headers(betrieb)))
    assert again["positions"] == package["positions"]


@pytest.mark.parametrize(
    ("position", "status", "reason"),
    [
        ({"kind": "article", "text": "", "quantity": "1"}, 422, "service_package_article_required"),
        ({"kind": "article", "text": "", "articleId": "ARTICLE"}, 422, "service_package_article_quantity_required"),
        ({"kind": "article", "text": "", "articleId": "ARTICLE", "quantity": "1.5"}, 422, "parts_quantity_not_whole"),
        ({"kind": "article", "text": "", "articleId": "ARTICLE", "quantity": "0"}, 422,
         "parts_quantity_not_above_zero"),
        ({"kind": "article", "text": "", "articleId": "ARTICLE", "quantity": "1", "time": "1.00"}, 422,
         "service_package_position_incomplete"),
        ({"kind": "text", "text": "Hinweis", "articleId": "ARTICLE", "quantity": "1"}, 422,
         "service_package_position_incomplete"),
        ({"kind": "article", "text": "", "articleId": str(uuid.uuid4()), "quantity": "1"}, 422,
         "service_package_article_unknown"),
    ],
)
def test_criterion_5_refusals(client, betrieb, piece, group, position, status, reason):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    if position.get("articleId") == "ARTICLE":
        position = {**position, "articleId": article["id"]}

    refused = client.post(_base(betrieb), json={"name": "Wischer", "positions": [position]}, headers=_boss(betrieb))

    assert (refused.status_code, _reason(refused)) == (status, reason)


def test_another_betriebs_or_an_inactive_article_is_not_put_into_a_package(client, db_session, betrieb, piece, group):
    other = make_betrieb(client, db_session)
    set_setting(db_session, other.id, PRICES_ENTERED, "net")
    foreign = _article(client, other, unit=_unit(client, other, "Stk"), group=_group(client, other, "G"),
                       listPrice="5.00")
    gone = _deactivate(client, betrieb, _article(client, betrieb, unit=piece, group=group, number="ALT-1",
                                                 listPrice="5.00"))

    refused = client.post(_base(betrieb), json={"name": "X", "positions": [_article_position(foreign)]},
                          headers=_boss(betrieb))
    assert (refused.status_code, _reason(refused)) == (422, "service_package_article_unknown")
    refused = client.post(_base(betrieb), json={"name": "X", "positions": [_article_position(gone)]},
                          headers=_boss(betrieb))
    assert (refused.status_code, _reason(refused)) == (422, "service_package_article_inactive")


def test_a_package_keeps_an_article_set_inactive_since_and_can_still_be_changed(client, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    package = _package(client, betrieb, _article_position(article, "2"))
    _deactivate(client, betrieb, article)

    changed = _ok(client.put(
        f"{_base(betrieb)}/{package['id']}",
        json={"name": "Wischer vorne (alt)", "positions": [_article_position(article, "2")]},
        headers=_boss(betrieb, if_match=package["version"]),
    ))

    assert (changed["name"], changed["positions"][0]["article"]["articleId"]) == ("Wischer vorne (alt)", article["id"])
    assert changed["positions"][0]["article"]["articleActive"] is False


def test_a_package_sent_back_unchanged_keeps_its_version(client, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    package = _package(client, betrieb, _article_position(article, "2.000"))

    again = _ok(client.put(f"{_base(betrieb)}/{package['id']}",
                           json={"name": package["name"], "positions": [_article_position(article, "2")]},
                           headers=_boss(betrieb, if_match=package["version"])))

    assert again["version"] == package["version"]


def test_the_catalogue_searches_the_betriebs_active_articles_and_only_its_writer_may(client, betrieb, piece, group):
    _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    _deactivate(client, betrieb, _article(client, betrieb, unit=piece, group=group, number="WB-ALT",
                                          name="Wischerblatt alt", listPrice="5.00"))

    found = _ok(client.get(f"{_base(betrieb)}/articles", params={"q": "wischer"}, headers=_boss(betrieb)))

    assert found == [{"articleId": found[0]["articleId"], "number": "WB-600", "name": "Wischerblatt",
                      "unitName": "Stk", "unitTakesDecimals": False}]
    assert client.get(f"{_base(betrieb)}/articles", params={"q": "wischer"},
                      headers=headers(betrieb)).status_code == 403


# --- check 151: put onto a job with the price of that day ---------------------------------------


def test_check_151_a_package_puts_the_article_onto_the_job_with_its_quantity_and_the_price_of_that_day(
    client, db_session, betrieb, piece, group
):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00", purchasePrice="11.00")
    package = _package(client, betrieb, _article_position(article, "2"))
    order, job_id = _job_order(client, db_session, betrieb)

    order = _ok(_put_on_job(client, betrieb, order, job_id, package["id"]), 201)

    (line,) = _article_lines(order, job_id)
    assert (line["quantity"], line["article"]["unit"], line["unitPrice"]["amount"], line["priceSource"],
            line["lineNet"]) == ("2.000", "Stk", "20.0000", "list", "40.00")
    assert line["article"]["articleId"] == article["id"]
    assert line["cost"]["unitCost"] == "11.0000"
    # The job waits for its first answer as before; nothing is held before it is accepted (AS2-04).
    job = next(job for job in order["jobs"] if job["id"] == job_id)
    assert job["answerState"] == "draft"

    # The price of that day: a new list price reaches the next copy, never the line that exists.
    _set_prices(client, betrieb, _ok(client.get(_parts(betrieb, f"articles/{article['id']}"), headers=_boss(betrieb))),
                listPrice="25.00")
    order = _ok(_put_on_job(client, betrieb, order, job_id, package["id"]), 201)
    assert [(p["unitPrice"]["amount"], p["lineNet"]) for p in _article_lines(order, job_id)] == [
        ("20.0000", "40.00"), ("25.0000", "50.00")]


def test_check_151_an_article_without_a_price_or_inactive_since_refuses_the_whole_package(
    client, db_session, betrieb, piece, group
):
    priced = _article(client, betrieb, unit=piece, group=group, number="OK-1", listPrice="5.00")
    unpriced = _article(client, betrieb, unit=piece, group=group, number="NP-1", name="Ohne Preis")
    package = _package(client, betrieb, _article_position(priced, "1"), _article_position(unpriced, "1"))
    order, job_id = _job_order(client, db_session, betrieb)

    refused = _put_on_job(client, betrieb, order, job_id, package["id"])
    assert (refused.status_code, _reason(refused)) == (409, "service_package_article_price_missing")

    other = _package(client, betrieb, _article_position(priced, "1"), name="Nur OK")
    _deactivate(client, betrieb, priced)
    refused = _put_on_job(client, betrieb, order, job_id, other["id"])
    assert (refused.status_code, _reason(refused)) == (409, "service_package_article_inactive")

    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert _article_lines(order, job_id) == []  # whole or not at all


def test_an_article_without_its_own_text_lands_with_its_name_of_that_day(client, db_session, betrieb, piece, group):
    """An article position typed without a text keeps it empty: the job takes the article's name on
    the day the package is put on, as a typed line does — never the name of the day it was saved."""

    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    package = _package(client, betrieb, _article_position(article, "2"),
                       _article_position(article, "1", text="Reserve-Wischerblatt"))
    _ok(client.patch(_parts(betrieb, f"articles/{article['id']}"), json={"name": "Wischerblatt 600 mm"},
                     headers={**_boss(betrieb), "If-Match": str(article["version"])}))
    order, job_id = _job_order(client, db_session, betrieb)

    order = _ok(_put_on_job(client, betrieb, order, job_id, package["id"]), 201)

    assert [p["text"] for p in _article_lines(order, job_id)] == ["Wischerblatt 600 mm", "Reserve-Wischerblatt"]


def test_a_unit_that_no_longer_takes_the_packages_quantity_refuses_the_copy(client, db_session, betrieb, group):
    litre = _ok(client.post(_parts(betrieb, "units"), json={"name": "l", "takesDecimals": True},
                            headers=_boss(betrieb)), 201)
    oil = _article(client, betrieb, unit=litre["id"], group=group, number="OEL-5W30", name="Motorenöl",
                   listPrice="24.00")
    package = _package(client, betrieb, _article_position(oil, "4.5"), name="Ölwechsel")
    # Parts' unit takes whole numbers afterwards: Parts never reads the catalogue (decision 92).
    _ok(client.patch(_parts(betrieb, f"units/{litre['id']}"), json={"takesDecimals": False},
                     headers={**_boss(betrieb), "If-Match": str(litre["version"])}))
    order, job_id = _job_order(client, db_session, betrieb)

    refused = _put_on_job(client, betrieb, order, job_id, package["id"])

    assert (refused.status_code, _reason(refused)) == (409, "service_package_article_quantity_unfit")


# --- criterion 4: an article on an accepted job is an addition ---------------------------------


def test_check_136_a_package_with_an_article_on_an_accepted_job_lands_on_its_ergaenzung(
    client, db_session, betrieb, piece, group
):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="1"), 201)
    order = _accept(client, betrieb, order, job_id)
    package = _package(client, betrieb, _article_position(article, "2"))

    order = _ok(_put_on_job(client, betrieb, order, job_id, package["id"]), 201)

    accepted = next(job for job in order["jobs"] if job["id"] == job_id)
    assert (accepted["answerState"], [p["quantity"] for p in _article_lines(order, job_id)]) == ("accepted", ["1.000"])
    (addition,) = [job for job in order["jobs"] if job["additionOfJobId"] == job_id]
    assert (addition["additionNumber"], addition["answerState"]) == (1, "waiting")
    assert [(p["kind"], p["quantity"], p["lineNet"]) for p in addition["positions"]] == [("article", "2.000", "40.00")]


def test_check_142_a_lower_quantity_and_back_again_on_an_accepted_article_line_asks_nothing(
    client, db_session, betrieb, piece, group
):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="4"), 201)
    order = _accept(client, betrieb, order, job_id)
    (line,) = _article_lines(order, job_id)

    for quantity in ("2", "4"):
        order = _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{line['id']}",
                                 json={"quantity": quantity}, headers=headers(betrieb, if_match=order["version"])))
        accepted = next(job for job in order["jobs"] if job["id"] == job_id)
        assert accepted["answerState"] == "accepted"
        assert _article_lines(order, job_id)[0]["quantity"] == f"{quantity}.000"
        assert [job for job in order["jobs"] if job["additionOfJobId"] == job_id] == []

    # A removed article line asks nothing either.
    order = _ok(client.delete(f"/v1/service-orders/{order['id']}/positions/{line['id']}",
                              headers=headers(betrieb, if_match=order["version"])))
    accepted = next(job for job in order["jobs"] if job["id"] == job_id)
    assert (accepted["answerState"], _article_lines(order, job_id)) == ("accepted", [])


# --- the nightly label refresh and the sister Betrieb's copy ------------------------------------


def test_a_packages_article_takes_the_articles_new_name_overnight(client, db_session, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    package = _package(client, betrieb, _article_position(article, "2"))
    _ok(client.patch(_parts(betrieb, f"articles/{article['id']}"), json={"name": "Wischerblatt 600 mm"},
                     headers={**_boss(betrieb), "If-Match": str(article["version"])}))

    report = package_labels.refresh_package_labels(db_session)

    db_session.expire_all()
    row = db_session.scalars(select(ServicePackagePosition).where(
        ServicePackagePosition.id == uuid.UUID(package["positions"][0]["id"]))).one()
    assert (row.article_label, row.article_number) == ("Wischerblatt 600 mm", "WB-600")
    assert (row.id, "Wischerblatt", "Wischerblatt 600 mm") in report.changed
    # The version of the package does not move for a label (rule 2).
    assert _ok(client.get(f"{_base(betrieb)}/{package['id']}", headers=headers(betrieb)))["version"] == package["version"]
    assert package_labels.oldest_package_label_age_seconds(db_session) is not None


def _seed_article_package(engine, dealership: str, name: str, article_id: uuid.UUID, quantity: str = "2") -> None:
    with _session(engine) as db:
        catalogue.create_package(
            db, dealership_id=uuid.UUID(dealership), actor_id=None,
            data=catalogue.PackageInput(name=name, positions=[catalogue.PackagePositionInput(
                kind=catalogue.PackagePositionKind.ARTICLE, text="", article_id=article_id,
                quantity=Decimal(quantity))]),
        )


def _parts_article(client, dealership: str, request_headers: dict, number: str, name: str = "Wischerblatt",
                   takes_decimals: bool = False) -> uuid.UUID:
    base = f"/v1/dealerships/{dealership}/parts"
    unit = _ok(client.post(f"{base}/units", json={"name": f"Stk {number}", "takesDecimals": takes_decimals},
                           headers=request_headers), 201)["id"]
    group = _ok(client.post(f"{base}/article-groups", json={"name": f"Teile {number}"}, headers=request_headers),
                201)["id"]
    created = _ok(client.post(f"{base}/articles", json={"number": number, "name": name,
                                                        "articleGroupId": group, "unitId": unit},
                              headers=request_headers), 201)
    return uuid.UUID(created["id"])


def test_a_sister_betriebs_copy_finds_the_article_by_its_number_or_skips_the_package(client, engine):
    source, target, _, in_target, in_source = _pair(client, engine)
    _entitle(engine, source, target, modules=(ModuleCode.AFTERSALES,))
    in_source_article = _parts_article(client, source, in_source, "WB-600")
    only_in_source = _parts_article(client, source, in_source, "NUR-QUELLE", name="Nur in der Quelle")
    in_target_article = _parts_article(client, target, in_target, "wb 600")  # the same number, folded
    _seed_article_package(engine, source, "Wischer vorne", in_source_article)
    _seed_article_package(engine, source, "Nur Quelle", only_in_source)

    done = _copy(client, target, in_target, source, dry_run=False, subsets=("service_catalogue",))

    assert done.status_code == 200, done.text
    items = {item["key"]: (item["outcome"], item["reason"]) for item in done.json()["items"]}
    assert items == {"Wischer vorne": ("created", None), "Nur Quelle": ("skipped", "article_missing")}
    with _session(engine) as db:
        (package,) = catalogue.list_packages(db, dealership_id=uuid.UUID(target))
        (position,) = catalogue.positions_of(db, [package.id])[package.id]
        assert (position.article_id, position.quantity) == (in_target_article, Decimal("2.000"))
        # No text of its own: the source's article name is not carried into the target.
        assert position.text == ""


def test_a_sister_copy_skips_a_package_whose_quantity_the_targets_unit_does_not_take(client, engine):
    """One unfit package is skipped by name; the rest of the catalogue is copied (ADR-353 (3)),
    in the preview as in the commit — never a refusal of the whole copy."""

    source, target, _, in_target, in_source = _pair(client, engine)
    _entitle(engine, source, target, modules=(ModuleCode.AFTERSALES,))
    oil_in_source = _parts_article(client, source, in_source, "OEL-1", name="Motorenöl", takes_decimals=True)
    wiper_in_source = _parts_article(client, source, in_source, "WB-600")
    _parts_article(client, target, in_target, "OEL-1", name="Motorenöl")  # whole numbers only here
    _parts_article(client, target, in_target, "WB-600")
    _seed_article_package(engine, source, "Ölwechsel", oil_in_source, quantity="4.5")
    _seed_article_package(engine, source, "Wischer vorne", wiper_in_source)

    for dry_run in (True, False):
        done = _copy(client, target, in_target, source, dry_run=dry_run, subsets=("service_catalogue",))
        assert done.status_code == 200, done.text
        items = {item["key"]: (item["outcome"], item["reason"]) for item in done.json()["items"]}
        assert items == {"Ölwechsel": ("skipped", "article_quantity_unfit"), "Wischer vorne": ("created", None)}
    with _session(engine) as db:
        assert [p.name for p in catalogue.list_packages(db, dealership_id=uuid.UUID(target))] == ["Wischer vorne"]


# --- criterion 6: the parts of the job on the phone (P7) ----------------------------------------


def test_check_124_the_job_on_the_phone_lists_its_parts_with_number_and_quantity_and_no_price(
    client, db_session, betrieb, piece, group
):
    """KAN-964 PR-7 (P7; checks 124 and 152): P2 lists each article line with our number, its name
    and the quantity in its unit — never a price or a cost. Its state and place come with AS2-03
    and AS2-04, which build them."""

    litre = _unit(client, betrieb, "l", takes_decimals=True)
    oil = _article(client, betrieb, unit=litre, group=group, number="OEL-5W30", name="Motorenöl 5W-30",
                   listPrice="24.35", purchasePrice="11.15")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, oil, quantity="4.5"), 201)
    technician = headers(betrieb, AccessRole.TECHNICIAN)

    response = client.get(f"/v1/technician/jobs/{job_id}", headers=technician)

    job = _ok(response)
    (part,) = [p for p in job["positions"] if p["kind"] == "article"]
    assert (part["text"], part["article"], part["quantity"]) == (
        "Motorenöl 5W-30", {"number": "OEL-5W30", "name": "Motorenöl 5W-30", "unit": "l"}, "4.500")
    # Check 152: no price and no cost reaches the phone, in any form.
    said = without_ids_and_times(response.text)  # a timestamp may hold «24.35» (KAN-1836)
    for figure in ("24.35", "11.15", "109.58", "50.18"):
        assert figure not in said
    assert part["time"] is None
