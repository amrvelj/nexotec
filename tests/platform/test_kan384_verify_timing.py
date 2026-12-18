"""KAN-384: each start of the web service logs what one argon2id verify costs
on the instance it runs on, with the parameters it ran under — so the tuning
against the ~250 ms target is read from the host's own logs, not guessed.
The line never carries a password, a hash or a salt, and a failure never
stops the start."""

import asyncio
import logging

from app import main
from app.platform.identity.services import password_hashing
from app.platform.identity.services.password_hashing import DUMMY_HASH, log_verify_timing
from tests.race_support import LOCK_WAIT_SECONDS


def test_it_logs_the_parameters_and_the_median_once(caplog):
    caplog.set_level(logging.INFO, logger="app.platform.password_hashing")

    figures = log_verify_timing(rounds=3)

    records = [r for r in caplog.records if r.name == "app.platform.password_hashing"]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.INFO
    assert record.getMessage().startswith("argon2id verify timing: median ")
    settings = password_hashing.get_settings()
    assert (record.argon2TimeCost, record.argon2MemoryKib, record.argon2Parallelism) == (
        settings.argon2_time_cost, settings.argon2_memory_kib, settings.argon2_parallelism,
    )
    assert record.rounds == 3
    assert 0 < record.verifyMinMs <= record.verifyMedianMs <= record.verifyMaxMs
    assert figures["verifyMedianMs"] == record.verifyMedianMs


def test_the_line_names_no_secret(caplog):
    caplog.set_level(logging.DEBUG, logger="app.platform.password_hashing")

    log_verify_timing(rounds=1)

    text = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "$argon2" not in text
    assert DUMMY_HASH not in text
    assert "not-the-dummy-secret" not in text


def test_a_failure_is_logged_and_never_raised(caplog, monkeypatch):
    def broken() -> None:
        raise RuntimeError("no memory for the hash")

    monkeypatch.setattr(password_hashing, "burn_verify", broken)
    caplog.set_level(logging.INFO, logger="app.platform.password_hashing")

    assert log_verify_timing(rounds=2) == {}
    assert [r.levelno for r in caplog.records if r.name == "app.platform.password_hashing"] == [logging.ERROR]


def test_the_web_service_starts_it_without_waiting(monkeypatch):
    """The lifespan starts the timing in a daemon thread beside the runners
    and goes on — the start does not wait for the verifies."""

    started: list[str] = []
    monkeypatch.setattr(main.data_export_runner, "start", lambda _factory: started.append("export"))
    monkeypatch.setattr(main.data_export_runner, "stop", lambda: None)
    monkeypatch.setattr(main, "start_business_profile_photo_runner", lambda _factory: started.append("photos"))
    monkeypatch.setattr(main, "stop_business_profile_photo_runner", lambda: None)
    monkeypatch.setattr(main, "start_verify_timing", lambda: started.append("verify timing"))
    # KAN-1226: the freeze is the start's last step; never the test process's heap.
    monkeypatch.setattr(main, "freeze_start_up_heap", lambda: started.append("freeze") or 0)

    async def run() -> None:
        async with main.lifespan(main.app):
            assert "verify timing" in started

    asyncio.run(run())
    assert started == ["export", "photos", "verify timing", "freeze"]


def test_the_timing_runs_in_a_daemon_thread(monkeypatch):
    ran: list[bool] = []
    monkeypatch.setattr(password_hashing, "log_verify_timing", lambda: ran.append(True) or {})

    thread = password_hashing.start_verify_timing()
    thread.join(timeout=LOCK_WAIT_SECONDS)

    assert thread.daemon and thread.name == "argon2-verify-timing"
    assert ran == [True]


def test_every_deployed_web_service_sets_its_argon2_parameters():
    """KAN-384: a deployment does not run on the library defaults — render.yaml
    names the parameters tuned on its instance (aiming at about 250 ms a verify there),
    as plain values the settings accept and never below OWASP's argon2id floor
    (19 MiB with t=2, the weakest of its equivalent sets)."""

    from pathlib import Path

    import yaml

    from app.core.config import Settings

    blueprint = yaml.safe_load((Path(__file__).resolve().parents[2] / "render.yaml").read_text())
    web = [service for service in blueprint["services"] if service.get("type") == "web"]
    assert web
    for service in web:
        env = {var["key"]: var.get("value") for var in service["envVars"]}
        values = {
            name: env[f"DMS_ARGON2_{name.upper()}"] for name in ("time_cost", "memory_kib", "parallelism")
        }
        assert all(isinstance(value, str) and value.isdigit() for value in values.values()), values
        fields = {f"argon2_{name}": int(value) for name, value in values.items()}
        for field, value in fields.items():
            for bound in Settings.model_fields[field].metadata:
                assert value >= bound.ge, (field, value)
        assert fields["argon2_time_cost"] >= 2 and fields["argon2_memory_kib"] >= 19456, fields
