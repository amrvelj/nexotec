"""KAN-1647: the nightly staging skill checks that its night is not over and claims the test Betrieb
before anything touches staging, and hands the claim back at its end.

On 26.12.2026 two nightly sessions cut off by a usage limit started again at the same moment and ran on
the test Betrieb at once. The skill is all a scheduled session follows, so its wording is what has to
hold: these tests pin the order of the steps, the way the claim is decided, and that both ends use the
same line of the same page."""

import re
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "staging-nightly" / "SKILL.md"
FREE_CLAIM = "`Running now: none.`"


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def _section(heading: str) -> str:
    """One `##` section, its line breaks read as spaces: a re-wrapped sentence is the same sentence."""
    text = _text()
    start = text.index(heading)
    following = re.search(r"^## ", text[start + len(heading) :], flags=re.MULTILINE)
    section = text[start : start + len(heading) + following.start()] if following else text[start:]
    return re.sub(r"\s+", " ", section)


def test_both_checks_come_before_anything_touches_staging() -> None:
    start = _section("## 1. Start")
    late, claim = start.index("**The night is not over.**"), start.index("**Claim the night.**")
    first_touch = min(start.index("onrender.com"), start.index("drives.yml"), start.index("DMS_TEST_BETRIEB_"))
    assert late < claim < first_touch


def test_a_late_start_stops_when_today_is_after_the_night_not_before_it() -> None:
    start = _section("## 1. Start")
    assert "When today's date in Zurich is later than that night" in start
    assert "no test this night: started late" in start


@pytest.mark.parametrize(
    ("fired_utc", "night"),
    [
        ("2026-12-25 00:41", "2026-12-25"),  # the usual start, 01:41 in winter
        ("2026-07-14 23:41", "2026-07-15"),  # the same start in summer is still the day before in UTC
    ],
)
def test_the_skills_own_command_names_the_night_in_zurich(fired_utc: str, night: str) -> None:
    match = re.search(r"`(TZ=Europe/Zurich date -d '<fire time as YYYY-MM-DD HH:MM> UTC' \+%F)`", _text())
    assert match, "step 1.2 no longer holds the command that names the night"
    command = match.group(1).replace("<fire time as YYYY-MM-DD HH:MM>", fired_utc)
    if subprocess.run(["date", "-d", "2026-01-01", "+%F"], capture_output=True, check=False).returncode:
        pytest.skip("this machine's `date` is not GNU's; the nightly session runs on Linux")
    assert subprocess.check_output(["bash", "-c", command], text=True).strip() == night


def test_the_line_read_back_decides_not_the_answer_of_the_write() -> None:
    start = _section("## 1. Start")
    assert "**fetch the claim page**; the line that stands there decides, never the write's own answer" in start
    assert "sleep 60" in start


def test_a_held_claim_stops_the_session_and_a_dead_one_is_taken_over() -> None:
    start = _section("## 1. Start")
    assert "no test this night: another nightly session is running" in start
    assert "less than three hours old" in start
    assert "three hours old or older" in start


def test_the_claim_is_taken_and_handed_back_on_the_same_line_of_the_named_page() -> None:
    limits, start, end = _section("## Limits, all night"), _section("## 1. Start"), _section("## 8. End")
    assert FREE_CLAIM in start
    assert FREE_CLAIM in end
    # the one more Notion write is named in the limits, so the skill does not contradict itself
    assert "set the one line of the claim page (steps 1.2 and 8)" in limits
    assert "Claim page: «Nightly staging test: running now», https://app.notion.com/p/" in limits
