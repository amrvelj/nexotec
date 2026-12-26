"""A setup-checklist item is shown by its title and opened by its link (D-A-21, FR-A-26), so
both must exist in the SPA — KAN-963 added the first item owned above platform
(`parts_article_groups`, ADR-266) and moved the Aftersales screens under
`/administration/workshop/<tab>`.

Pinned for a Betrieb holding every module: every item that is not a setting (a setting is
titled by its declaration's label — `test_declared_settings_have_labels.py`) has
`setup.items.<code>.title` and `.description` in the four bundles; every setting on the
checklist has its own `setup.settingItems.<key>.title` and `.description` there, no two alike
(KAN-1336: three rows shared one sentence that said neither what to do nor why); every link into the menu
«Werkstatt» names a tab of `pages/workshop/workshopTabs.ts` that `App.tsx` routes."""

import json
import re
from pathlib import Path

import pytest

from app.core.permissions import ModuleCode
from app.platform.administration.services import setup_checklist
from app.platform.organisation.models.dealership import Dealership
from tests import setup_checklist_support as s

_DMS = Path(__file__).resolve().parents[1] / "frontend" / "apps" / "dms" / "src"
_LOCALES = _DMS / "i18n" / "locales"
_WORKSHOP = "/administration/workshop/"


@pytest.fixture()
def items(client, db_session):
    dealership_id = s.pending_dealership(client, db_session, modules=tuple(ModuleCode))
    return setup_checklist.derive(db_session, db_session.get(Dealership, dealership_id)).items


def test_every_item_that_is_not_a_setting_has_its_title_and_description_in_four_languages(items):
    codes = sorted(item.code for item in items if "." not in item.code)
    assert "parts_article_groups" in codes and "labour_rates" in codes
    missing = []
    for language in ("de", "fr", "it", "en"):
        bundle = json.loads((_LOCALES / language / "setup.json").read_text())["items"]
        for code in codes:
            for part in ("title", "description"):
                if not bundle.get(code, {}).get(part):
                    missing.append(f"{language}: setup.items.{code}.{part}")
    assert missing == []


@pytest.mark.parametrize("language", ["de", "fr", "it", "en"])
def test_every_setting_on_the_checklist_has_words_of_its_own(items, language):
    codes = sorted(item.code for item in items if "." in item.code and not item.code.startswith("testarea."))
    assert {"labour_rates.rates_entered", "planning.grid_minutes", "planning.slot_minutes"} <= set(codes)
    setup = json.loads((_LOCALES / language / "setup.json").read_text())
    descriptions = [setup["settingItem"]["description"]]
    for code in codes:
        area, name = code.split(".", 1)
        words = setup.get("settingItems", {}).get(area, {}).get(name, {})
        assert words.get("title") and words.get("description"), f"{language}: setup.settingItems.{code}"
        descriptions.append(words["description"])
    assert len(set(descriptions)) == len(descriptions), "each setting says what to do and why in words of its own"


def test_every_link_into_the_menu_werkstatt_names_a_tab_the_app_routes(items):
    tabs = set(re.findall(r"\{ id: '([a-z-]+)', labelKey:", (_DMS / "pages" / "workshop" / "workshopTabs.ts").read_text()))
    assert {"labour-rates", "article-groups"} <= tabs
    app = (_DMS / "App.tsx").read_text()
    layout = app[app.index('<Route path="/administration/workshop"') :]
    layout = layout[: layout.index("</Route>")]
    routed = set(re.findall(r'<Route path="([a-z-]+)" element=', layout))
    assert routed == tabs, "every tab of workshopTabs.ts is a child route of the layout, and no other"

    links = {item.code: item.link for item in items if item.link and item.link.startswith("/administration/workshop")}
    assert set(links) >= {"labour_rates", "parts_article_groups", "planner_resources"}
    for code, link in links.items():
        assert link.startswith(_WORKSHOP) and link[len(_WORKSHOP) :] in tabs, (code, link)
