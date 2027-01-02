"""KAN-1015 (ADR-309): a cloud session's test Postgres runs without crash safety; the Mac's
development server keeps it.

Every test starts with a TRUNCATE of the tables it used, and with fsync on that file work was about
a quarter of the backend suite's wall time. A cloud session's machine and every database on it are
thrown away with the session, so scripts/dev/cloud-postgres turns fsync, full_page_writes and
synchronous_commit off there, as the nightly job's tmpfs does. Docker Compose's `db` service holds
the development database `dms_platform`, where a crash with fsync off could destroy every database
on the server: its settings stay as they are (the Mac part of KAN-1015 is measured first).
"""

import pathlib
import re
import subprocess

import yaml

_REPO = pathlib.Path(__file__).resolve().parents[1]
_SCRIPT = _REPO / "scripts" / "dev" / "cloud-postgres"


def test_the_cloud_postgres_turns_the_three_durability_settings_off_and_reloads():
    text = _SCRIPT.read_text()
    for setting in ("fsync", "full_page_writes", "synchronous_commit"):
        assert re.search(rf"^ALTER SYSTEM SET {setting} = off;$", text, re.MULTILINE), setting
    assert "pg_reload_conf()" in text
    # the settings come after the server is up and before the script reports it ready
    assert text.index("pg_up; then") < text.index("ALTER SYSTEM SET fsync") < text.rindex('echo "ok:')


def test_the_script_still_refuses_to_run_outside_a_cloud_session():
    out = subprocess.run(["bash", str(_SCRIPT)], env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, check=False)
    assert out.returncode == 2 and "for cloud sessions" in out.stdout


def test_the_development_server_keeps_its_crash_safety():
    # Only the service holding dms_platform: a second, throwaway test service may well run on tmpfs.
    services = yaml.safe_load((_REPO / "docker-compose.yml").read_text())["services"]
    holders = [name for name, service in services.items()
               if (service.get("environment") or {}).get("POSTGRES_DB") == "dms_platform"]
    assert holders == ["db"], holders
    db = yaml.safe_dump(services["db"])
    assert not re.search(r"fsync|full_page_writes|synchronous_commit|tmpfs", db), (
        "docker-compose.yml's db service holds dms_platform: KAN-1015 keeps its crash safety")


def test_the_cloud_postgres_sizes_the_lock_table_for_parallel_schema_builds():
    # KAN-1146: at the default 64, four workers' schema builds overflow the shared lock table
    # ("out of shared memory"); the setting is read at server start, so a differing running
    # value restarts the server once, and the script reports ready only after that.
    text = _SCRIPT.read_text()
    locks = re.search(r"^LOCKS=(\d+)$", text, re.MULTILINE)
    assert locks and int(locks.group(1)) >= 256
    assert "ALTER SYSTEM SET max_locks_per_transaction = $LOCKS;" in text
    restart = text.index("service postgresql restart")
    assert text.index("SHOW max_locks_per_transaction") < restart < text.rindex('echo "ok:')
    assert "!= \"$LOCKS\" ]" in text, "restart only when the running value differs"


def test_the_nightly_parts_have_at_least_the_sessions_room_in_the_lock_table():
    # KAN-1661: the night's Postgres ran with the default, and three of its eight parts ended «out of shared
    # memory» when their workers dropped the schema together, every test passed.
    jobs = yaml.safe_load((_REPO / ".github" / "workflows" / "test.yml").read_text())["jobs"]
    service = jobs["postgres-part"]["services"]["postgres"]
    given = re.fullmatch(r"-c max_locks_per_transaction=(\d+)", service["env"].get("POSTGRES_INITDB_ARGS", ""))
    session = re.search(r"^LOCKS=(\d+)$", _SCRIPT.read_text(), re.MULTILINE)
    assert given and session and int(given.group(1)) >= int(session.group(1))
    assert "tmpfs" in service["options"], "on a disk, say why initdb and not a restart"
