"""KAN-1083 (ADR-332): the worker's consumers are registered in `app/consumer_registry.py`, one
function per consuming context, and `app/worker.py::register_handlers` delegates to it.

- Every registered `consumer_name` is a string literal somewhere in `app/` — in the registry or in
  the context module that defines it — never built at run time: redelivery fixtures and
  dead-letter replays are found by grepping the name. Before KAN-1083 the two clock consumers
  were named by an f-string and a grep for either found nothing.
- The one load-bearing order holds: contact's record of a stock booking runs before contact's
  trade-in step on the same event (KAN-632; the transport runs one event type's consumers in
  registration order).
- The worker registers exactly what the registry names (plus the CI probe, only when its
  variable is set). Its room under the file-size ratchet is
  `tests/aftersales/test_kan865_aftersales_hygiene.py`'s, unchanged.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.consumer_registry import register_consumers
from app.core.outbox_transport import InProcessTransport
from app.worker import register_handlers

_APP_ROOT = Path(__file__).resolve().parents[2] / "app"


class _Recording(InProcessTransport):
    def __init__(self) -> None:
        super().__init__(session_factory=None)  # type: ignore[arg-type]
        self.registrations: list[tuple[str, str]] = []

    def register(self, event_type, *, consumer_name, handler) -> None:  # type: ignore[no-untyped-def]
        super().register(event_type, consumer_name=consumer_name, handler=handler)
        self.registrations.append((event_type, consumer_name))


def _registered(register) -> list[tuple[str, str]]:  # type: ignore[no-untyped-def]
    transport = _Recording()
    register(transport)
    return transport.registrations


def _plain_string_literals(source: str) -> set[str]:
    """Every plain string constant of the source; a piece of an f-string is not the name."""

    tree = ast.parse(source)
    in_fstrings = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in in_fstrings
    }


def _string_literals_in_app() -> set[str]:
    literals: set[str] = set()
    for path in _APP_ROOT.rglob("*.py"):
        literals |= _plain_string_literals(path.read_text(encoding="utf-8"))
    return literals


def _missing_literals(consumer_names: list[str], literals: set[str]) -> list[str]:
    return sorted(name for name in consumer_names if name not in literals)


def test_every_consumer_name_is_a_literal_in_app():
    names = [name for _event, name in _registered(register_consumers)]

    assert _missing_literals(names, _string_literals_in_app()) == [], (
        "a consumer name built at run time cannot be found by grep (KAN-1083): write it as a literal"
    )


def test_the_literal_check_refuses_a_name_built_by_an_f_string():
    """The guard itself: a name present only as an f-string's result is reported."""

    source = 'fact = "added"\nname = f"platform.assignment_notification_on_workshop_clock_{fact}"\n'
    literals = _plain_string_literals(source)

    assert _missing_literals(["platform.assignment_notification_on_workshop_clock_added"], literals) == [
        "platform.assignment_notification_on_workshop_clock_added"
    ]


@pytest.mark.parametrize("fact", ["purchased", "storno"])
def test_contacts_booking_record_runs_before_its_trade_in_step(fact):
    consumers = [name for event, name in _registered(register_consumers) if event == f"inventory.stock_item.{fact}"]

    assert consumers.index(f"contact.stock_item_bookings_on_{fact}") < consumers.index(f"contact.trade_in_{fact}")


def test_every_consumer_is_registered_once():
    registrations = _registered(register_consumers)

    assert len(registrations) == len(set(registrations))


def test_the_worker_registers_exactly_what_the_registry_names(monkeypatch):
    monkeypatch.delenv("DMS_OUTBOX_WORKER_CI_SMOKE_TEST_PROBE", raising=False)

    assert _registered(register_handlers) == _registered(register_consumers)
