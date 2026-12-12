"""What bounds the work a refused delivery-report call can cause (KAN-1137; ADR-355, an addendum to ADR-350).

The providers' webhooks (`api/messaging_webhooks.py`) are unauthenticated by a user: whoever holds
a URL can call them as often as they like. Before this guard every forged Meta call on a known
connection resolved the App Secret from the secrets manager and wrote a `secret_resolved` audit row
and a call-log row. Four bounds, all in this process's memory. The address is the last
`X-Forwarded-For` entry, which the platform's proxy appends (the rule of `platform.identity`'s login
throttle); the target is what a call names — the connection id in a Meta URL, the digest of a Twilio
callback token.

- **Per address and target**: after `REFUSED_PER_TARGET` refused calls within `WINDOW_SECONDS`, that
  address's further calls on that target are refused at once — the same bare 404, before any lookup.
  A provider's own calls can be refused (a wrong App Secret, a deleted connection Meta still posts to,
  a Twilio report after the token was used up): those fill only their own target's window.
- **Per address, over all its targets**: after `REFUSED_PER_ADDRESS` refused calls within the window
  (a caller trying ids or tokens), its further calls are refused before any lookup too — except on a
  target that passed verification in this process within `VERIFIED_TTL_SECONDS`, so a provider's
  genuine reports to a working connection are never cut off, whatever the provider's address also
  carries. A target never verified in this process — the first report after a restart, a new SMS's
  first callback — is cut off while its address is over this bound: Meta retries it; a Twilio status
  callback answered 404 is not retried, so that report is lost (the SMS stays «Gesendet»). The bound
  is far above what a provider's own refusals reach.
- **Per connection**: at most `LOGGED_REFUSALS_PER_CONNECTION` refused calls within the window write
  their call-log row; the rest are refused alike and write nothing (one WARNING line when the bound is
  first reached in a window, naming the connection only).
- **The App Secret is kept for `SECRET_TTL_SECONDS`**, keyed by the connection's id, `version` and
  `rotated_at` (the auto-i-dat token's key, `vehicle-gateway.md`): a resolution — and its audit row —
  happens at most once per connection in that time, whoever calls; a new secret moves `rotated_at`,
  so it is read at the next call. Genuine reports keep passing during a flood: they are verified
  with the kept secret, never throttled per connection.

Per process, so with N web processes each bound is N times its value; the bounds are about volume,
not an exact count. Nothing here is persisted or logged; the secret never leaves this memory. Every
store is bounded by `_MAX_TRACKED` keys: expired ones go first, then the oldest tenth.
"""

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Hashable

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60.0
REFUSED_PER_TARGET = 30
REFUSED_PER_ADDRESS = 300
LOGGED_REFUSALS_PER_CONNECTION = 10
SECRET_TTL_SECONDS = 300.0
VERIFIED_TTL_SECONDS = 24 * 3600.0
_MAX_TRACKED = 10_000


class WebhookGuard:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._by_target: dict[tuple[str, str], deque[float]] = {}
        self._by_address: dict[str, deque[float]] = {}
        self._by_connection: dict[uuid.UUID, deque[float]] = {}
        self._verified: dict[str, float] = {}
        self._secrets: dict[uuid.UUID, tuple[Hashable, float, str]] = {}

    # -- refusals ---------------------------------------------------------------------

    def address_blocked(self, address: str, target: str) -> bool:
        """Whether a call from `address` on `target` is refused before any lookup. Reads only."""

        with self._lock:
            now = self._clock()
            if self._count(self._by_target, (address, target), now) >= REFUSED_PER_TARGET:
                return True
            if self._count(self._by_address, address, now) < REFUSED_PER_ADDRESS:
                return False
            verified_until = self._verified.get(target)
            return verified_until is None or verified_until <= now

    def note_refusal(self, address: str, target: str, connection_id: uuid.UUID | None = None) -> bool:
        """Counts one refused call from `address` on `target`; whether it may still write its
        call-log row (always False without a connection: such a call writes none anyway)."""

        with self._lock:
            now = self._clock()
            self._window(self._by_target, (address, target), now).append(now)
            self._window(self._by_address, address, now).append(now)
            if connection_id is None:
                return False
            window = self._window(self._by_connection, connection_id, now)
            window.append(now)
            if len(window) == LOGGED_REFUSALS_PER_CONNECTION + 1:
                logger.warning(
                    "integration.delivery_report: refused calls on connection %s over %s in %ss; "
                    "further refusals in this window are not logged",
                    connection_id, LOGGED_REFUSALS_PER_CONNECTION, int(WINDOW_SECONDS),
                    extra={"connectionId": str(connection_id)},
                )
            return len(window) <= LOGGED_REFUSALS_PER_CONNECTION

    def note_verified(self, target: str) -> None:
        """`target` passed verification: it stays open while its address is over the address bound."""

        with self._lock:
            now = self._clock()
            # Re-inserted, so a target verified again moves to the end: eviction drops the oldest.
            if self._verified.pop(target, None) is None and len(self._verified) >= _MAX_TRACKED:
                self._evict(self._verified, lambda until: until <= now)
            self._verified[target] = now + VERIFIED_TTL_SECONDS

    def forget_verified(self, target: str) -> None:
        """`target` will not be called genuinely again (a Twilio token used up at its final report)."""

        with self._lock:
            self._verified.pop(target, None)

    @staticmethod
    def _count[K: Hashable](store: dict[K, deque[float]], key: K, now: float) -> int:
        window = store.get(key)
        return 0 if window is None else sum(1 for at in window if at > now - WINDOW_SECONDS)

    def _window[K: Hashable](self, store: dict[K, deque[float]], key: K, now: float) -> deque[float]:
        window = store.get(key)
        if window is None:
            if len(store) >= _MAX_TRACKED:
                self._evict(store, lambda w: not w or w[-1] <= now - WINDOW_SECONDS)
            window = store[key] = deque()
        while window and window[0] <= now - WINDOW_SECONDS:
            window.popleft()
        return window

    @staticmethod
    def _evict[K: Hashable, V](store: dict[K, V], expired: Callable[[V], bool]) -> None:
        """Drops the expired keys, then the oldest tenth if that freed too little — so a full store
        is scanned once per tenth of its size, not on every insert."""

        for key in [k for k, v in store.items() if expired(v)]:
            del store[key]
        if len(store) >= _MAX_TRACKED * 9 // 10:
            for key in list(store)[: max(1, _MAX_TRACKED // 10)]:
                del store[key]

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
            if connection_id not in self._secrets and len(self._secrets) >= _MAX_TRACKED:
                self._evict(self._secrets, lambda entry: entry[1] <= now)
            self._secrets[connection_id] = (key, now + SECRET_TTL_SECONDS, value)
        return value

    def reset(self) -> None:
        with self._lock:
            for store in (self._by_target, self._by_address, self._by_connection, self._verified, self._secrets):
                store.clear()


GUARD = WebhookGuard()
