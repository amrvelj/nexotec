"""KAN-1647: the nightly staging skill checks that its night is not over and claims the night before
anything touches staging, and hands the claim back at its end.

On 26.12.2026 two nightly sessions cut off by a usage limit started again at the same moment and ran
on the test Betrieb at once. The skill is the only thing a scheduled session follows, so its wording is
what has to hold: these tests pin the order of the steps and the one claim line both ends use."""

import re
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "staging-nightly" / "SKILL.md"
FREE_CLAIM = "`Running now: none.`"


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    following = re.search(r"^## ", text[start + len(heading):], flags=re.MULTILINE)
    return text[start: start + len(heading) + following.start()] if following else text[start:]


def test_both_checks_come_before_anything_touches_staging():
    start = _section(_text(), "## 1. Start")
    late, claim = start.index("**The night is not over.**"), start.index("**Claim the night.**")
    first_touch = min(start.index("dms-staging-tb9w.onrender.com"), start.index("drives.yml"))
    assert late < claim < first_touch


def test_a_late_start_and_a_held_claim_each_stop_with_a_line():
    start = _section(_text(), "## 1. Start")
    assert "no test this night: started late" in start
    assert "no test this night: another nightly\n        session is running" in start
    # a claim left by a session that died is taken over, not obeyed for ever
    assert "Three hours or older" in start


def test_the_claim_is_taken_and_handed_back_on_the_same_line():
    text = _text()
    assert FREE_CLAIM in _section(text, "## 1. Start")
    assert FREE_CLAIM in _section(text, "## 8. End")
    # the claim write is named in the limits, so the skill does not contradict itself
    assert "set its claim line (step 1.2)" in _section(text, "## Limits, all night")
