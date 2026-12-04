"""KAN-963 (ADR-259; Aftersales build slice 2, section 10; ruling 188): the limit for changes to
accepted work is one function in Aftersales. The line dialog, the booking, the answer to a part
request, «Rechnungsbereit» and the handover record all ask it; no screen and no other module
works it out on its own.

**What this test can say today, and what it cannot.** The limit is built in ticket 6 of the slice
(KAN-968). Until then nothing reads it, and this test is empty of behaviour — it binds the names,
so that the limit cannot be built in two places:

- the limit's settings are O8 `aftersales.addition_limit_amount` and O9
  `aftersales.addition_limit_percent`;
- the only file under `app/` that may read either is `app/aftersales/services/addition_limit.py`;
- any other setting whose key starts with `aftersales.addition_limit` is refused — a third figure
  of the limit read elsewhere would be a second place that works it out.

That every one of the five callers asks that function is ticket 6's own test. That Parts never
names the keys is `test_parts_never_reads_the_order.py`. **The SPA is not scanned:** that no
screen works the limit out on its own is not proved here — the screens get the answer from the
API, and ticket 6 says how that is held.
"""

from __future__ import annotations

from pathlib import Path

from tests.architecture.test_setting_keys_declared_and_read import _app_sources, scan

_REPO_ROOT = Path(__file__).resolve().parents[2]
_HOME = "app/aftersales/services/addition_limit.py"
_KEYS = frozenset({"aftersales.addition_limit_amount", "aftersales.addition_limit_percent"})
_FAMILY = "aftersales.addition_limit"


def offences(reads: dict[str, list[str]]) -> list[str]:
    """`reads` is {setting key: ["path:line", …]} as the settings scan returns it."""

    found: list[str] = []
    for key, places in sorted(reads.items()):
        if not key.startswith(_FAMILY):
            continue
        if key not in _KEYS:
            found.append(f"{key}: not one of the limit's two settings ({', '.join(sorted(_KEYS))})")
        found.extend(f"{place}: reads {key} outside {_HOME}" for place in places if place.rsplit(":", 1)[0] != _HOME)
    return found


def test_only_the_limits_own_module_reads_the_limit():
    reads, _problems = scan(_app_sources())

    found = offences(reads)

    assert not found, (
        "The limit is one function in Aftersales (ADR-259, ruling 188): ask "
        f"{_HOME} instead of reading its settings.\n" + "\n".join(found)
    )


def test_a_second_place_that_works_out_the_limit_would_fail():
    found = offences(
        {
            "aftersales.addition_limit_amount": [f"{_HOME}:12", "app/aftersales/services/positions.py:40"],
            "aftersales.addition_limit_percent": [f"{_HOME}:13", "app/parts/services/part_requests.py:7"],
            "aftersales.addition_limit_per_job": [f"{_HOME}:14"],
            "aftersales.billing_step_minutes": ["app/aftersales/services/billing_settings.py:20"],
        }
    )

    assert found == [
        "app/aftersales/services/positions.py:40: reads aftersales.addition_limit_amount outside " + _HOME,
        (
            "aftersales.addition_limit_per_job: not one of the limit's two settings "
            "(aftersales.addition_limit_amount, aftersales.addition_limit_percent)"
        ),
        "app/parts/services/part_requests.py:7: reads aftersales.addition_limit_percent outside " + _HOME,
    ]
