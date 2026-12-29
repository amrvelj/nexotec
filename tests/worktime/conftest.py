import pytest

from app.worktime.services import absence_facts, absences
from tests.worktime_absence_support import TODAY, Garage


@pytest.fixture()
def garage(client, db_session, monkeypatch):
    monkeypatch.setattr(absences, "today", lambda: TODAY)
    monkeypatch.setattr(absence_facts, "today_in_session_zone", lambda: (TODAY, None))
    return Garage(client, db_session)
