"""KAN-893 (ADR-047's own session): a session of its own is opened on the Engine behind the
caller's session — `app.core.own_session` (`own_session`, `own_session_factory`, `own_bind`) —
never on `db.get_bind()` itself, which is the caller's Connection when the caller is bound to one
(its commit would then join the caller's transaction). `get_bind()` stays allowed for reading the
dialect or reaching `.engine`. In `scripts/` (which inspect the live schema through `get_bind()`), and in
`app/` too, no `Session(...)` or `sessionmaker(...)` is opened on the caller's bind or connection."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
SCRIPTS = ROOT / "scripts"
ALLOWED = {APP / "core" / "own_session.py"}
BARE_GET_BIND = re.compile(r"get_bind\(\)(?!\s*\.\s*(dialect|engine)\b)")
SESSION_ON_CALLERS_BIND = re.compile(
    r"\b(Session|sessionmaker)\(\s*bind\s*=\s*[\w.]*(get_bind\(\)|\.connection\(\))(?!\s*\.\s*engine\b)"
)


def test_no_session_is_opened_on_the_callers_bind():
    offenders = [
        f"{path.relative_to(APP.parent)}:{number}: {line.strip()}"
        for path in sorted(APP.rglob("*.py"))
        if path not in ALLOWED
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if BARE_GET_BIND.search(line)
    ]
    assert offenders == [], "open an own session with app.core.own_session (KAN-893):\n" + "\n".join(offenders)


def test_no_session_is_opened_on_a_callers_bind_or_connection_in_app_or_scripts():
    offenders = [
        f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
        for folder in (APP, SCRIPTS)
        for path in sorted(folder.rglob("*.py"))
        if path not in ALLOWED
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if SESSION_ON_CALLERS_BIND.search(line)
    ]
    assert offenders == [], "open an own session with app.core.own_session (KAN-893):\n" + "\n".join(offenders)
