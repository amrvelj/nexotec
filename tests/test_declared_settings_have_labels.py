"""Every setting an area declares in `app/setting_registry.py` has its label
in the SPA's four `settings` bundles (`settings.keys.<area>.<name>.label`) —
the setup checklist names a setting item by it (KAN-805 PR-3), and the
screens that show it do (PR-5), «Grundwerte» titling each area (`areas.<area>`) and
words a number's unit (`units.<unit>`). A setting without one would show «MISSING I18N
KEY» to the manager; this fails first, as test_status_sources_have_labels
does for the status page. A choice's codes need their labels too
(`…<name>.options.<code>`)."""

import json
import re
from pathlib import Path

import pytest

import app.setting_registry  # noqa: F401 — registers every area's declarations
from app.platform.organisation.services.setting_declarations import SettingKind, declared_settings
from tests.spa_routes import app_source, served_addresses

_DMS = Path(__file__).resolve().parents[1] / "frontend" / "apps" / "dms" / "src"
_LOCALES = _DMS / "i18n" / "locales"


def missing_labels(bundle: dict, declarations) -> list[str]:
    keys = bundle.get("keys", {})
    missing = []
    # «Grundwerte» titles an area; a row words a number's unit.
    for area in sorted({declaration.area for declaration in declarations}):
        if not bundle.get("areas", {}).get(area):
            missing.append(f"areas.{area}")
    for unit in sorted({declaration.unit for declaration in declarations if declaration.unit}):
        if not bundle.get("units", {}).get(unit):
            missing.append(f"units.{unit}")
    for declaration in declarations:
        area, name = declaration.key.split(".", 1)
        entry = keys.get(area, {}).get(name, {})
        if not entry.get("label"):
            missing.append(f"{declaration.key}.label")
        if SettingKind(declaration.kind) == SettingKind.CHOICE:
            options = entry.get("options", {})
            missing += [f"{declaration.key}.options.{code}" for code in declaration.choices if not options.get(code)]
    return missing


@pytest.mark.parametrize("language", ["de", "en", "fr", "it"])
def test_every_declared_setting_has_its_label(language):
    bundle = json.loads((_LOCALES / language / "settings.json").read_text(encoding="utf-8"))
    shipped = [d for d in declared_settings() if not d.key.startswith("testarea.")]
    assert missing_labels(bundle, shipped) == [], f"settings.keys lacks labels in {language}"


def test_the_rule_on_a_sample():
    from tests import setting_store_support as samples

    bundle = {"keys": {"testarea": {"time_unit": {"label": "Zeiteinheit", "options": {"hours": "Stunden"}}}}}
    assert missing_labels(bundle, [samples.UNIT, samples.WAIT]) == [
        "areas.testarea",
        "units.minutes",
        "testarea.time_unit.options.work_units",
        "testarea.wait_minutes.label",
    ]
    complete = {**bundle, "areas": {"testarea": "Test"}, "units": {"minutes": "Minuten"}}
    assert missing_labels(complete, [samples.UNIT]) == ["testarea.time_unit.options.work_units"]


def _screens_of_settings() -> list[tuple[str, str]]:
    """(key, screen) as `shared/settingScreens.ts` lists them, a key listed twice included."""

    source = (_DMS / "shared" / "settingScreens.ts").read_text(encoding="utf-8")
    paths = dict(re.findall(r"^export const (\w+) = '(/[^']+)'$", source, flags=re.MULTILINE))
    rows = re.findall(r"\{\s*screen: (\w+),\s*area: '(\w+)',\s*names: \[([^\]]*)\],?\s*\}", source)
    return [(f"{area}.{name}", paths[screen]) for screen, area, names in rows for name in re.findall(r"'(\w+)'", names)]


def test_a_checklist_setting_links_to_a_screen_the_spa_serves():
    """A setting item links to `/administration/settings/<area>` (KAN-805 PR-3), and the SPA
    resolves that address with its one map «stored key -> the screen that shows it» (KAN-910
    criterion 29, D-A-48). So the map names every declared key exactly once and no other, and
    every screen it names is one `App.tsx` serves; then every declared area resolves."""

    listed = _screens_of_settings()
    declared = sorted(d.key for d in declared_settings() if not d.key.startswith("testarea."))
    assert sorted(key for key, _ in listed) == declared, "each declared setting stands once in shared/settingScreens.ts"
    served = served_addresses()
    assert {screen for _, screen in listed} <= set(served)
    alias = '<Route path="/administration/settings/:area" element={<SettingsAreaAddress />} />'
    assert alias in app_source(), "the address the checklist links a setting to"
