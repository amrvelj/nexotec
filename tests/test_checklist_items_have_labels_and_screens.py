"""A setup-checklist item is shown by its title and opened by its link (D-A-21, FR-A-26), so
both must exist in the SPA — KAN-963 added the first item owned above platform
(`parts_article_groups`, ADR-266) and moved the Aftersales screens under
`/administration/workshop/<tab>`.

Pinned for a Betrieb holding every module: every item that is not a setting (a setting is
titled by its declaration's label — `test_declared_settings_have_labels.py`) has
`setup.items.<code>.title` and `.description` in the four bundles; every setting on the
checklist has its own `setup.settingItems.<key>.title` and `.description` there, no two alike
(KAN-1336: three rows shared one sentence that said neither what to do nor why); every link names
a screen `App.tsx` serves at that very address, a tab or a section of «Verwaltung» (KAN-910), so no
item leads to an address that only redirects — but a setting's, which names its area
(`test_declared_settings_have_labels.py`)."""

import json
from pathlib import Path

import pytest

from app.core.permissions import ModuleCode
from app.platform.administration.services import setup_checklist
from app.platform.organisation.models.dealership import Dealership
from tests import setup_checklist_support as s
from tests.spa_routes import served_addresses

_DMS = Path(__file__).resolve().parents[1] / "frontend" / "apps" / "dms" / "src"
_LOCALES = _DMS / "i18n" / "locales"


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


def test_every_link_opens_a_screen_of_verwaltung_and_none_that_redirects(items):
    served = served_addresses()
    links = {item.code: item.link for item in items if item.link and "." not in item.code}
    assert {code: link for code, link in links.items() if link not in served} == {}
    # KAN-910: what is set up once is a section of «Erweitert».
    assert links["branding"] == "/administration/advanced/branding"
    assert links["vat_and_rounding"] == links["bank_account"] == "/administration/advanced/company-data"
    assert links["number_ranges"] == "/administration/advanced/number-ranges"


def test_a_setting_links_to_its_area_not_to_a_screen(items):
    """The API names the area; which screen shows it, the SPA says (KAN-910 criterion 29)."""

    settings = {item.code: item.link for item in items if "." in item.code}
    assert settings and all(link == f"/administration/settings/{code.split('.')[0]}" for code, link in settings.items())
