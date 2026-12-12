"""KAN-909 (ADR-341): pr-light posts `nexotec/check`, the merge gate, so its job holds a token that
can write commit statuses. A job's token is the job's, not a step's: these tests pin that nothing
but the evidence step is handed it.

- checkout does not leave the token in .git/config, where the pip install, pytest or mypy could
  read it;
- the only actions the job uses are GitHub's own and Docker's build actions — no third-party
  action, which could read `github.token` from its own action.yml (the secret scan runs
  TruffleHog's image with nothing passed in);
- no step but the evidence step names the token;
- every step after the evidence step still runs when an earlier one failed.

KAN-1124: every image a pr.yml step runs is pinned by digest, never by a tag that moves
(`:latest`, `:3`, …): the scanner must not change without a commit of ours.
"""

import re
import shlex
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PR_YML = ROOT / ".github" / "workflows" / "pr.yml"

# Owners whose actions every job's token reaches anyway: GitHub's own, and Docker's build actions.
ALLOWED_ACTION_OWNERS = {"actions", "docker"}
# Every spelling of the job token in an expression: github.token, github['token'], the secret.
_TOKEN = re.compile(r"github\s*(\.\s*token|\[\s*['\"]token)|secrets\s*(\.\s*GITHUB_TOKEN|\[)", re.IGNORECASE)
# `docker run [options] <image> [command]`: the options of `docker run` that take a value as the next
# word. The image is the first word after `run` that is neither an option nor such a value.
_DOCKER_RUN_VALUE_OPTIONS = {"-v", "--volume", "-e", "--env", "-w", "--workdir", "--name", "--entrypoint",
                             "--network", "-u", "--user", "--mount", "--platform", "--env-file"}
_PINNED = re.compile(r"^[\w./-]+@sha256:[0-9a-f]{64}$")
EVIDENCE_STEP = "post nexotec/check from a cloud session's evidence commit (KAN-647, KAN-909)"


def _pr_light() -> dict:
    return yaml.safe_load(PR_YML.read_text(encoding="utf-8"))["jobs"]["pr-light"]


def test_pr_light_is_the_job_that_may_write_statuses():
    assert _pr_light()["permissions"] == {"contents": "read", "statuses": "write"}


def test_checkout_does_not_leave_the_token_in_the_git_config():
    steps = _pr_light()["steps"]
    checkouts = [step for step in steps if step.get("uses", "").startswith("actions/checkout@")]
    assert checkouts, "pr-light checks out the repository"
    for step in checkouts:
        assert step.get("with", {}).get("persist-credentials") is False


def test_no_third_party_action_runs_beside_the_token():
    owners = {step["uses"].split("/", 1)[0] for step in _pr_light()["steps"] if "uses" in step}
    assert owners <= ALLOWED_ACTION_OWNERS, f"third-party actions in pr-light: {sorted(owners - ALLOWED_ACTION_OWNERS)}"


def test_only_the_evidence_step_names_the_token():
    naming = [
        step.get("name") or step.get("uses")
        for step in _pr_light()["steps"]
        if _TOKEN.search(yaml.safe_dump(step))
    ]
    assert naming == [EVIDENCE_STEP]


def test_the_token_pattern_knows_every_spelling():
    for spelling in ("${{ github.token }}", "${{ github['token'] }}", '${{ github["token"] }}', "${{ secrets.GITHUB_TOKEN }}",
                     "${{ secrets['GITHUB_TOKEN'] }}"):
        assert _TOKEN.search(spelling), spelling
    assert not _TOKEN.search("${{ github.event.pull_request.head.sha }}")


def test_the_secret_scan_runs_the_image_read_only_and_fails_on_a_finding():
    scan = next(step for step in _pr_light()["steps"] if step.get("name", "").startswith("secret scan"))
    command = scan["run"]
    assert "trufflesecurity/trufflehog" in command
    assert ':/repo:ro"' in command
    assert "--fail" in command and "--only-verified" in command
    assert '--since-commit "$BASE_SHA"' in command and '--branch "$HEAD_SHA"' in command


def test_every_step_after_the_evidence_step_runs_after_a_failure():
    steps = _pr_light()["steps"]
    first = next(i for i, step in enumerate(steps) if step.get("name") == EVIDENCE_STEP) + 1
    left_out = [step.get("name") or step.get("uses") for step in steps[first:] if step.get("if") != "${{ !cancelled() }}"]
    assert left_out == []


def _images_run(command: str) -> list[str]:
    """The image of each `docker run` in a step's shell (line continuations joined)."""
    words = shlex.split(command.replace("\\\n", " "), comments=True)
    images = []
    for i in range(len(words) - 1):
        if words[i] != "docker" or words[i + 1] != "run":
            continue
        j = i + 2
        while j < len(words) and words[j].startswith("-"):
            j += 2 if words[j] in _DOCKER_RUN_VALUE_OPTIONS else 1
        if j < len(words):
            images.append(words[j])
    return images


def test_every_image_a_step_runs_is_pinned_by_digest():
    """KAN-1124: `ghcr.io/trufflesecurity/trufflehog:latest` moved under us; a digest cannot."""
    workflow = yaml.safe_load(PR_YML.read_text(encoding="utf-8"))
    images = [
        image
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        for image in _images_run(step.get("run", ""))
    ]
    assert any("trufflesecurity/trufflehog" in image for image in images), images
    assert [image for image in images if not _PINNED.match(image)] == []


def test_the_image_reading_refuses_a_tag():
    command = 'docker run --rm -v "$PWD:/repo:ro" ghcr.io/trufflesecurity/trufflehog:latest \\\n  git file:///repo'
    assert _images_run(command) == ["ghcr.io/trufflesecurity/trufflehog:latest"]
    assert not _PINNED.match("ghcr.io/trufflesecurity/trufflehog:latest")
    assert not _PINNED.match("ghcr.io/trufflesecurity/trufflehog:3.100.1")
    pinned = "ghcr.io/trufflesecurity/trufflehog@sha256:" + "a" * 64
    assert _images_run(f'docker run --rm -v "$PWD:/repo:ro" \\\n    {pinned} \\\n  git file:///repo') == [pinned]
    assert _PINNED.match(pinned)
