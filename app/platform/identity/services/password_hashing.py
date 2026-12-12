"""argon2id password hashing (KAN-196, D-A-12; Authentication & Identity,
Credentials). The only module that touches a password hash. Parameters come
from settings and are stored in the encoded hash itself, so changing the
policy never invalidates anyone: `needs_rehash` says a stored hash was
written with other parameters (stronger or weaker) and the login path
rehashes it after a successful verify (KAN-384, ADR-342). Verify is
the library's constant-time compare — never `==`.

`DUMMY_HASH` is a real argon2id hash of a random secret, verified when the
presented e-mail names no account (FR-AU-07): the login then does the same
work whether or not the account exists, so its timing says nothing.

`log_verify_timing` (KAN-384) times a few verifies of a throwaway hash on
the machine it runs on and logs the figure once — the web service calls it
at each start, so the instance a deploy lands on reports what a login costs
there (target about 250 ms) in its own logs, where a session that can only
read the host's logs finds it. No password, hash or salt is logged.
"""

import logging
import os
import secrets
import statistics
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

_settings = get_settings()
logger = logging.getLogger("app.platform.password_hashing")

_hasher = PasswordHasher(
    time_cost=_settings.argon2_time_cost,
    memory_cost=_settings.argon2_memory_kib,
    parallelism=_settings.argon2_parallelism,
    hash_len=32,
    salt_len=16,
)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """True when the password matches; False for a mismatch or a hash the
    library cannot read. Constant time for the mismatch case."""

    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, ValueError):
        return True


DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def burn_verify() -> None:
    """The work of a verify, for a login that names no account."""

    verify_password(DUMMY_HASH, "not-the-dummy-secret")


TIMING_ROUNDS = 5


def log_verify_timing(rounds: int = TIMING_ROUNDS) -> dict[str, float | int | None]:
    """Times `rounds` verifies with the configured parameters, logs one INFO
    line `argon2id verify timing` with the parameters and the median, minimum
    and maximum in milliseconds, and returns the same figures. Never raises:
    a failure is logged and the start goes on."""

    try:
        samples = []
        for _ in range(rounds):
            started = time.perf_counter()
            burn_verify()
            samples.append((time.perf_counter() - started) * 1000)
        figures: dict[str, float | int | None] = {
            "argon2TimeCost": _settings.argon2_time_cost,
            "argon2MemoryKib": _settings.argon2_memory_kib,
            "argon2Parallelism": _settings.argon2_parallelism,
            "verifyMedianMs": round(statistics.median(samples), 1),
            "verifyMinMs": round(min(samples), 1),
            "verifyMaxMs": round(max(samples), 1),
            "rounds": rounds,
            "cpuCount": os.cpu_count(),
        }
    except Exception:
        logger.exception("argon2id verify timing could not run")
        return {}
    logger.info(
        "argon2id verify timing: median %.0f ms (t=%d, m=%d KiB, p=%d; %d rounds)",
        figures["verifyMedianMs"], _settings.argon2_time_cost, _settings.argon2_memory_kib,
        _settings.argon2_parallelism, rounds, extra=figures,
    )
    return figures


def start_verify_timing() -> threading.Thread:
    """Runs `log_verify_timing` once in a daemon thread, so a start (and the
    host's health check) never waits for the few verifies it times."""

    thread = threading.Thread(target=log_verify_timing, name="argon2-verify-timing", daemon=True)
    thread.start()
    return thread
