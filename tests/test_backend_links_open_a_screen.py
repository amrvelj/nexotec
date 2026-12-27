"""A link the backend hands out — a notification's, a refusal's, a status or checklist item's —
opens the screen that shows what it speaks of. KAN-910 criterion 36: when a screen of «Verwaltung»
moves, the old address redirects for good, because stored notifications keep it, and the code names
the new one. This fails on a link left at an address that only redirects, or at none."""

import ast
import re
from pathlib import Path

from tests.spa_routes import served_addresses

_APP = Path(__file__).resolve().parents[1] / "app"
# A whole string constant: prose that mentions an address, and the settings alias — an f-string
# whose constant ends in a slash (`test_declared_settings_have_labels.py`) — are no link here.
_LINK = re.compile(r"/administration(?:/[a-z0-9-]+)+")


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
