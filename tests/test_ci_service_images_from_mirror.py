"""KAN-1220: a job's service container comes from Google's Docker Hub mirror.

The runner's Docker daemon pulls a `services:` image itself, from docker.io, so the
BuildKit mirror PR #600 set (`mirror.gcr.io`) does not cover it: an anonymous 429 from
Docker Hub on that pull turned a night red for a cause that is not the code. Every
service image in every workflow names the mirror, with its Docker Hub path
(`library/<name>` for an official image), so the version stays the one Docker Hub serves.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
MIRROR = "mirror.gcr.io/"


def _service_images() -> list[tuple[str, str, str, str]]:
    found = []
    for workflow in WORKFLOWS:
        jobs = (yaml.safe_load(workflow.read_text(encoding="utf-8")) or {}).get("jobs") or {}
        for job_name, job in jobs.items():
            for service_name, service in (job.get("services") or {}).items():
                image = service["image"] if isinstance(service, dict) else service
                found.append((workflow.name, job_name, service_name, image))
    return found


def test_the_nightly_suite_has_its_postgres_services():
    """The guard below sees the two Postgres services of the nightly run (else it guards nothing)."""

    postgres = [entry for entry in _service_images() if entry[0] == "test.yml" and entry[2] == "postgres"]
    assert len(postgres) == 2, postgres


def test_every_service_image_is_pulled_from_the_mirror():
    elsewhere = [entry for entry in _service_images() if not entry[3].startswith(MIRROR)]
    assert not elsewhere, f"service images pulled from Docker Hub, not {MIRROR}: {elsewhere}"


def test_the_postgres_service_keeps_its_major_version():
    """The ticket's «do not touch»: the mirror changes where it comes from, not what it is."""

    images = {entry[3] for entry in _service_images() if entry[2] == "postgres"}
    assert images == {"mirror.gcr.io/library/postgres:16-alpine"}
