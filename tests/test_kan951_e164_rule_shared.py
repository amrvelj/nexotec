"""KAN-951 — the create dialog checks a phone row before any request (its rows
are held in memory until «Kontakt erstellen»). That check is the API's own
E.164 rule, not a second one: the SPA's pattern is held equal to
`app/core/validators.py`'s here.
"""

import re
from pathlib import Path

from app.core.validators import _E164_RE

FORMAT_FILE = Path(__file__).resolve().parents[1] / "frontend/apps/dms/src/modules/contact/contactPointFormat.ts"


def test_the_create_dialogs_phone_check_is_the_apis_rule():
    source = FORMAT_FILE.read_text(encoding="utf-8")
    match = re.search(r"export const E164_PATTERN = /(.+)/\n", source)
    assert match, "contactPointFormat.ts no longer declares E164_PATTERN as a regex literal"
    assert match.group(1) == _E164_RE.pattern
