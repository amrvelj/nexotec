"""A link the backend hands out — a notification's, a refusal's, a status or checklist item's —
opens the screen that shows what it speaks of. KAN-910 criterion 36: when a screen of «Verwaltung»
moves, the old address redirects for good, because stored notifications keep it, and the code names
the new one. This fails on a link left at an address that only redirects, or at none. «Zeit»
(KAN-1873) is linked with the absence or the day (KAN-1876) it opens, so the screens at that address, the
desk's and the phone's, have to read that parameter too."""

import ast
import re
from pathlib import Path

from tests.spa_routes import served_addresses

_APP = Path(__file__).resolve().parents[1] / "app"
# A whole string constant: prose that mentions an address, and the settings alias — an f-string
# whose constant ends in a slash (`test_declared_settings_have_labels.py`) — are no link here.
_LINK = re.compile(r"/administration(?:/[a-z0-9-]+)+")
# The first part of an f-string that names what the screen opens: `f"/time?absence={absence_id}"`.
_TIME_LINK = re.compile(r"(/time(?:/[a-z0-9-]+)*)\?(\w+)=")
_TIME_PAGES = [
    _APP.parent / "frontend/apps/dms/src/modules/worktime/pages" / name
    for name in ("TimePage.tsx", "PhoneTimePage.tsx")
]


def _links() -> list[tuple[str, str]]:
    found = []
    for path in sorted(_APP.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if "/administration/" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _LINK.fullmatch(node.value):
                found.append((f"{path.relative_to(_APP.parent)}:{node.lineno}", node.value))
    return found


def test_every_link_into_verwaltung_opens_a_screen():
    links = _links()
    assert len(links) > 10, "the scan reads the links the code hands out"
    served = served_addresses()
    assert [f"{where} {link}" for where, link in links if link not in served] == []


def _time_links() -> list[tuple[str, str, str]]:
    found = []
    for path in sorted(_APP.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if "/time" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if not (isinstance(node, ast.JoinedStr) and isinstance(node.values[0], ast.Constant)):
                continue
            if link := _TIME_LINK.fullmatch(str(node.values[0].value)):
                found.append((f"{path.relative_to(_APP.parent)}:{node.lineno}", link[1], link[2]))
    return found


def test_every_link_to_zeit_opens_a_screen_that_reads_it():
    links = _time_links()
    assert {name for _, _, name in links} >= {"absence", "day"}, "the scan reads the links of both notifications"
    served = served_addresses()
    assert [f"{where} {address}" for where, address, _ in links if served.get(address) != "TimePage"] == []
    for page in _TIME_PAGES:
        source = page.read_text(encoding="utf-8")
        assert [f"{where} ?{name}=" for where, _, name in links if f"searchParams.get('{name}')" not in source] == []


def test_the_route_reader_on_a_sample():
    source = """
      <Route path="/login" element={<LoginPage />} />
      <Route path="/administration/business" element={<Layout />}>
        <Route index element={<MovedAddress to="/administration/business/company" />} />
        <Route path="company" element={<CompanyPage />} />
      </Route>
      <Route path="/administration/advanced">
        <Route index element={<Overview />} />
        <Route element={<Section />}>
          <Route path="setup" element={<SetupPage />} />
        </Route>
      </Route>
      <Route path="/administration/setup" element={<MovedAddress to="/administration/advanced/setup" />} />
    """
    assert served_addresses(source) == {
        "/login": "LoginPage",
        "/administration/business/company": "CompanyPage",
        "/administration/advanced": "Overview",
        "/administration/advanced/setup": "SetupPage",
    }
