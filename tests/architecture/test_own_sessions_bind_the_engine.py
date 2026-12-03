"""KAN-893 (ADR-047's own session): a session of its own is opened on the Engine behind the
caller's session — `app.core.own_session` (`own_session`, `own_session_factory`, `own_bind`) —
never on `db.get_bind()` itself, which is the caller's Connection when the caller is bound to one
(its commit would then join the caller's transaction). `get_bind()` stays allowed for reading the
dialect or reaching `.engine`."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
ALLOWED = {APP / "core" / "own_session.py"}
BARE_GET_BIND = re.compile(r"get_bind\(\)(?!\s*\.\s*(dialect|engine)\b)")


def test_no_session_is_opened_on_the_callers_bind():
    offenders = [
        f"{path.relative_to(APP.parent)}:{number}: {line.strip()}"
        for path in sorted(APP.rglob("*.py"))
        if path not in ALLOWED
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if BARE_GET_BIND.search(line)
    ]
    assert offenders == [], "open an own session with app.core.own_session (KAN-893):\n" + "\n".join(offenders)
