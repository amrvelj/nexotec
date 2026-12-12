"""What bounds the work a refused delivery-report call can cause (KAN-1137; ADR-355, an addendum to ADR-350).

The providers' webhooks (`api/messaging_webhooks.py`) are unauthenticated by a user: whoever holds
a URL can call them as often as they like. Before this guard every forged Meta call on a known
connection resolved the App Secret from the secrets manager and wrote a `secret_resolved` audit row
and a call-log row. Three bounds, all in this process's memory:

- **Per client address and target** (the address is the last `X-Forwarded-For` entry, which the
  platform's proxy appends — the rule of `platform.identity`'s login throttle; the target is what the
  call names: the connection id in a Meta URL, the digest of a Twilio callback token): after
  `REFUSED_PER_ADDRESS` refused calls within `WINDOW_SECONDS`, that address's further calls on that
  target are refused at once — the same bare 404, before any lookup. Keyed by the target too because
  a provider's own calls can be refused (a wrong App Secret, a deleted connection Meta still posts to,
  a Twilio report after the token was used up): those fill only their own target's window and never
  block the provider's genuine reports to another connection or SMS from the same address.
- **Per connection**: at most `LOGGED_REFUSALS_PER_CONNECTION` refused calls within the window write
  their call-log row; the rest are refused alike and write nothing (one WARNING line when the bound is
  first reached in a window, naming the connection only).
- **The App Secret is kept for `SECRET_TTL_SECONDS`**, keyed by the connection's id, `version` and
  `rotated_at` (the auto-i-dat token's key, `vehicle-gateway.md`): a resolution — and its audit row —
  happens at most once per connection in that time, whoever calls; a new secret moves `rotated_at`,
  so it is read at the next call. Genuine reports therefore keep passing during a flood: they are
  verified with the kept secret, never throttled per connection.

Per process, so with N web processes each bound is N times its value; the bounds are about volume,
not an exact count. Nothing here is persisted or logged; the secret never leaves this memory.
"""

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Hashable

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60.0
REFUSED_PER_ADDRESS = 30
LOGGED_REFUSALS_PER_CONNECTION = 10
SECRET_TTL_SECONDS = 300.0
# Beyond this many tracked keys, expired ones are dropped first and the oldest after them, so a
# flood from many addresses cannot grow the memory without bound.
_MAX_TRACKED = 10_000


class WebhookGuard:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._refusals_by_address: dict[tuple[str, str], deque[float]] = {}
        self._refusals_by_connection: dict[uuid.UUID, deque[float]] = {}
        self._secrets: dict[uuid.UUID, tuple[Hashable, float, str]] = {}

    # -- refusals ---------------------------------------------------------------------

    def address_blocked(self, address: str, target: str) -> bool:
        """Whether `address` has used up its refused calls on `target` in the current window."""

        with self._lock:
            return len(self._recent(self._refusals_by_address, (address, target))) >= REFUSED_PER_ADDRESS

    def note_refusal(self, address: str, target: str, connection_id: uuid.UUID | None = None) -> bool:
        """Counts one refused call from `address` on `target`; whether it may still write its
        call-log row (always False without a connection: such a call writes none anyway)."""

        with self._lock:
            self._recent(self._refusals_by_address, (address, target)).append(self._clock())
            if connection_id is None:
                return False
            window = self._recent(self._refusals_by_connection, connection_id)
            window.append(self._clock())
            if len(window) == LOGGED_REFUSALS_PER_CONNECTION + 1:
                logger.warning(
                    "integration.delivery_report: refused calls on connection %s over %s in %ss; "
                    "further refusals in this window are not logged",
                    connection_id, LOGGED_REFUSALS_PER_CONNECTION, int(WINDOW_SECONDS),
                    extra={"connectionId": str(connection_id)},
                )
            return len(window) <= LOGGED_REFUSALS_PER_CONNECTION

    def _recent[K: Hashable](self, store: dict[K, deque[float]], key: K) -> deque[float]:
        now = self._clock()
        window = store.get(key)
        if window is None:
            if len(store) >= _MAX_TRACKED:
                self._prune(store, now)
            window = store[key] = deque()
        while window and window[0] <= now - WINDOW_SECONDS:
            window.popleft()
        return window

    def _prune[K: Hashable](self, store: dict[K, deque[float]], now: float) -> None:
        for key in [k for k, w in store.items() if not w or w[-1] <= now - WINDOW_SECONDS]:
            del store[key]
        while len(store) >= _MAX_TRACKED:
            del store[next(iter(store))]

    # -- the App Secret ---------------------------------------------------------------

    def secret(self, connection_id: uuid.UUID, key: Hashable, resolve: Callable[[], str]) -> str:
        """The connection's App Secret: the one kept under `key` while it is fresh, else
        `resolve()` (which may raise; nothing is kept then)."""

        now = self._clock()
        with self._lock:
            kept = self._secrets.get(connection_id)
            if kept is not None and kept[0] == key and kept[1] > now:
                return kept[2]
        value = resolve()
        with self._lock:
            if len(self._secrets) >= _MAX_TRACKED:
                self._secrets.clear()
            self._secrets[connection_id] = (key, now + SECRET_TTL_SECONDS, value)
        return value

    def reset(self) -> None:
        with self._lock:
            self._refusals_by_address.clear()
            self._refusals_by_connection.clear()
            self._secrets.clear()


GUARD = WebhookGuard()
