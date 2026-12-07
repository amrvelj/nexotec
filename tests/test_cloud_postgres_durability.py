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
    compose = (_REPO / "docker-compose.yml").read_text()
    assert not re.search(r"fsync|full_page_writes|synchronous_commit|tmpfs", compose), (
        "docker-compose.yml's db service holds dms_platform: KAN-1015 keeps its crash safety")
