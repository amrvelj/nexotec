"""KAN-962 PR-8 (ADR-310 as amended): the unattended run, `scripts/staging_test_betrieb_run.py`. It signs
in as the test Betrieb's three users, takes the sale to «Rechnung anfordern» and the workshop order to
«Rechnungsbereit», asks for the reset and carries it out with one staging deploy through Render's deploy
hook (Anto's card, 2026-12-15), waiting for the new Betrieb.

Here the run talks to the application in-process, and its «deploy» is the seed run that a deploy's
start command makes: the seed's own fixtures (tests/test_seed_test_betrieb.py).
"""

import itertools
import uuid
from collections.abc import Callable

import httpx
import pytest
from sqlalchemy import select

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderPosition
from app.core.audit_model import AuditEvent
from app.platform.administration.models.dealership_reset import TestDealershipReset
from app.platform.identity.models.user import User
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from app.sales.models.contract import SalesContract
from scripts import seed_test_betrieb
from scripts import staging_test_betrieb_run as run_script
from tests import test_seed_test_betrieb as base
from tests.test_staging_session import session as staging_session

# The seed's fixtures, as its own tests have them.
seed, catalogue = base.seed, base.catalogue
PASSWORDS = base.PASSWORDS
HOOK = f"https://api.render.com/deploy/{run_script.STAGING_SERVICE_ID}?key=Zq3SecretDeployKey"


def _workshop_order(db, betrieb) -> ServiceOrder:
    """The run's own, on Laura Muster's car; the seed books another, on the fleet customer's (KAN-1874)."""

    mine = select(ServiceOrder).where(ServiceOrder.tenant_id == betrieb.id, ServiceOrder.contact_label == "Laura Muster")
    (order,) = db.scalars(mine).all()
    return order


def _test_betriebe(db_session) -> list[Dealership]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(Dealership).where(Dealership.is_test_dealership.is_(True)).order_by(Dealership.created_at)
        ).all()
    )


def _users_of(db_session, betrieb: Dealership) -> dict[str, uuid.UUID]:
    """The run's three users of a Betrieb by key, also once the archive has suffixed their addresses."""

    local_parts = {user.email.split("@")[0]: user.key for user in run_script.USERS}
    found = db_session.scalars(select(User).where(User.tenant_id == betrieb.id)).all()
    return {
        local_parts[user.email.split("@")[0].split("+")[0]]: user.id
        for user in found
        if user.email.split("@")[0].split("+")[0] in local_parts
    }


class _Deploys:
    """Render's deploy, as the run sees it: the new instance's start command runs the seed."""

    def __init__(self, seed) -> None:
        self.seed = seed
        self.count = 0

    def __call__(self) -> str:
        self.count += 1
        self.seed()
        return f"dep-test{self.count}"


def _run(client, *, deploy, lines: list[str]) -> None:
    run_script.run(
        run_script.Api(client),
        dict(PASSWORDS),
        deploy=deploy,
        report=lines.append,
        sleep=lambda seconds: None,
        clock=itertools.count().__next__,
    )


# --- the run ------------------------------------------------------------------------------------------


def test_the_run_takes_both_flows_and_resets_the_betrieb_through_one_deploy(seed, catalogue, db_session, client):
    seed()
    deploys = _Deploys(seed)
    lines: list[str] = []

    _run(client, deploy=deploys, lines=lines)

    archived, new = _test_betriebe(db_session)
    assert deploys.count == 1
    # The flows ran on the Betrieb the reset archived.
    asked = select(SalesContract.contract_number).where(
        SalesContract.tenant_id == archived.id, SalesContract.invoice_requested_at.is_not(None)
    )
    assert len(db_session.scalars(asked).all()) == 1
    order = _workshop_order(db_session, archived)
    assert order.state.value == "ready_for_billing"
    # Each step as the user whose work it is: the seller asked for the invoice, the technician reported
    # the work done, the Geschäftsführer set «Rechnungsbereit».
    user_of = _users_of(db_session, archived)
    invoice_asked = select(AuditEvent.actor_id).where(
        AuditEvent.entity_type == "sales_contract", AuditEvent.action == "invoice_requested"
    )
    assert db_session.scalars(invoice_asked).all() == [user_of[run_script.SELLER.key]]
    done = select(ServiceOrderPosition.done_by).where(
        ServiceOrderPosition.service_order_id == order.id, ServiceOrderPosition.done_by.is_not(None)
    )
    assert set(db_session.scalars(done).all()) == {user_of[run_script.TECHNICIAN.key]}
    assert order.ready_for_billing_by == user_of[run_script.MANAGER.key]
    # The reset carried out, and a new Betrieb trades, activated through the procedure.
    assert archived.status == DealershipStatus.OFFBOARDED
    assert new.status == DealershipStatus.ACTIVE and new.activated_at is not None
    assert db_session.scalars(select(TestDealershipReset.archived_at)).all() != [None]
    assert [line.split(":")[0].split(" (")[0] for line in lines] == [
        "Signed in as the Geschäftsführer, the seller and the technician of «Claude Testgarage AG».",
        "Sale",
        f"Workshop order {order.order_number}",
        "The Geschäftsführer asked for the reset of the business.",
        "Started a staging deploy",
        "The old business is archived, and the Geschäftsführer signs in to a new one.",
        "The business is reset",
    ]
    assert f"at {run_script.FIRST_MILEAGE} km" in lines[2]
    printed = "\n".join(lines)
    assert not any(password in printed for password in PASSWORDS.values())


def test_without_the_hook_the_run_asks_for_the_reset_and_leaves_it_to_the_next_deploy(
    seed, catalogue, db_session, client
):
    seed()
    lines: list[str] = []

    _run(client, deploy=None, lines=lines)

    (betrieb,) = _test_betriebe(db_session)
    assert betrieb.status == DealershipStatus.ACTIVE
    requests = db_session.scalars(select(TestDealershipReset)).all()
    assert [(r.dealership_id, r.archived_at) for r in requests] == [(betrieb.id, None)]
    assert lines[-1] == run_script.NO_DEPLOY

    seed()  # the next deploy

    archived, new = _test_betriebe(db_session)
    assert (archived.id, archived.status, new.status) == (
        betrieb.id,
        DealershipStatus.OFFBOARDED,
        DealershipStatus.ACTIVE,
    )


def test_a_used_betrieb_not_yet_reset_stops_the_run_without_the_hook(seed, catalogue, db_session, client):
    seed()
    _run(client, deploy=None, lines=[])

    with pytest.raises(run_script.RunStopped, match="waits for its reset. This run starts no staging deploy"):
        _run(client, deploy=None, lines=[])

    assert len(_test_betriebe(db_session)) == 1


def test_a_used_betrieb_is_reset_first_with_the_hook_and_the_car_comes_back_with_more_kilometres(
    seed, catalogue, db_session, client
):
    seed()
    _run(client, deploy=None, lines=[])
    deploys = _Deploys(seed)
    lines: list[str] = []

    _run(client, deploy=deploys, lines=lines)

    first, second, third = _test_betriebe(db_session)
    assert deploys.count == 2
    assert [b.status for b in (first, second, third)] == [
        DealershipStatus.OFFBOARDED,
        DealershipStatus.OFFBOARDED,
        DealershipStatus.ACTIVE,
    ]
    assert lines[1] == "An earlier run used this business and its reset has not been carried out yet."
    order = _workshop_order(db_session, second)
    assert order.state.value == "ready_for_billing"
    # Laura Muster's car keeps its VIN across resets (ADR-013): its second visit reads the first.
    workshop = next(line for line in lines if line.startswith("Workshop order"))
    assert f"at {run_script.FIRST_MILEAGE + run_script.KM_SINCE_LAST_VISIT} km" in workshop


def test_a_wrong_password_stops_the_run_naming_its_variable_and_not_the_password(seed, client):
    seed()
    passwords = {**PASSWORDS, "SELLER": "not-the-sellers-password-2026"}

    with pytest.raises(run_script.RunStopped) as stopped:
        run_script.run(run_script.Api(client), passwords, deploy=None, report=lambda line: None)

    assert "DMS_TEST_BETRIEB_SELLER_PASSWORD" in str(stopped.value)
    assert "not-the-sellers-password-2026" not in str(stopped.value)


def test_a_deploy_that_never_archives_stops_the_run_at_the_deadline(seed, catalogue, client):
    seed()
    lines: list[str] = []
    ticks = itertools.count(step=run_script.POLL_SECONDS)

    with pytest.raises(run_script.RunStopped, match="the old business was not archived within 30 minutes"):
        run_script.run(
            run_script.Api(client),
            dict(PASSWORDS),
            deploy=lambda: "dep-nothing",  # a deploy whose seed carries nothing out
            report=lines.append,
            sleep=lambda seconds: None,
            clock=ticks.__next__,
        )

    assert lines[-1].startswith("Started a staging deploy (dep-nothing)")


# --- how it waits for the deploy ----------------------------------------------------------------------
# On staging the hook answers at once and the new instance's seed reaches the database while the run
# waits: archive and new users, then the set-up and the activation, then the sample records. Here each
# of the run's pauses lets the next stage of that seed happen.


def _pauses(stages: dict[int, Callable[[], None]], taken: list[float]) -> Callable[[float], None]:
    def sleep(seconds: float) -> None:
        stage = stages.get(len(taken))
        taken.append(seconds)
        if stage is not None:
            stage()

    return sleep


def _staged_run(api, sleep, lines: list[str]) -> None:
    run_script.run(
        api,
        dict(PASSWORDS),
        deploy=lambda: "dep-staged",
        report=lines.append,
        sleep=sleep,
        clock=itertools.count().__next__,
    )


def test_the_run_waits_for_each_stage_of_the_deploy_s_seed(seed, catalogue, db_session, client, monkeypatch):
    seed()

    def archived_and_new_users_only() -> None:
        with monkeypatch.context() as stage:
            stage.setattr(seed_test_betrieb, "_set_up", lambda *args: None)
            seed()

    def activated_without_samples() -> None:
        with monkeypatch.context() as stage:
            stage.setattr(base.samples, "add_sample_records", lambda *args: None)
            seed()

    taken: list[float] = []
    lines: list[str] = []
    sleep = _pauses({0: archived_and_new_users_only, 2: activated_without_samples, 3: seed}, taken)

    _staged_run(run_script.Api(client), sleep, lines)

    # Waiting for the archive, one sign-in, waiting for the activation, waiting for the samples.
    assert taken == [
        run_script.POLL_SECONDS,
        run_script.SIGN_IN_PAUSE_SECONDS,
        run_script.POLL_SECONDS,
        run_script.POLL_SECONDS,
    ]
    archived, new = _test_betriebe(db_session)
    assert (archived.status, new.status) == (DealershipStatus.OFFBOARDED, DealershipStatus.ACTIVE)
    assert lines[-1].startswith("The business is reset")


class _RefusingApi(run_script.Api):
    """Staging's API, refusing the Geschäftsführer's next sign-ins (401), as it does while the deploy's
    seed has archived the old users and not yet made the new ones."""

    refusals = 0

    def try_sign_in(self, user, password):
        if self.refusals and user.key == run_script.MANAGER.key:
            self.refusals -= 1
            return None
        return super().try_sign_in(user, password)


def _refusing_deploy(api: _RefusingApi, refusals: int, seed) -> Callable[[], str]:
    def deploy() -> str:
        seed()
        api.refusals = refusals
        return "dep-refusing"

    return deploy


def test_a_refused_sign_in_after_the_archive_is_tried_again_after_a_pause(seed, catalogue, db_session, client):
    seed()
    api = _RefusingApi(client)
    taken: list[float] = []
    lines: list[str] = []

    run_script.run(
        api,
        dict(PASSWORDS),
        deploy=_refusing_deploy(api, 2, seed),
        report=lines.append,
        sleep=taken.append,
        clock=itertools.count().__next__,
    )

    assert taken == [run_script.SIGN_IN_PAUSE_SECONDS] * 3
    assert lines[-1].startswith("The business is reset")
    assert len(_test_betriebe(db_session)) == 2


def test_a_sign_in_refused_every_time_stops_the_run_after_its_attempts(seed, catalogue, client):
    seed()
    api = _RefusingApi(client)
    taken: list[float] = []

    with pytest.raises(run_script.RunStopped, match=f"in {run_script.SIGN_IN_ATTEMPTS} attempts"):
        run_script.run(
            api,
            dict(PASSWORDS),
            deploy=_refusing_deploy(api, 99, seed),
            report=lambda line: None,
            sleep=taken.append,
            clock=itertools.count().__next__,
        )

    assert taken == [run_script.SIGN_IN_PAUSE_SECONDS] * run_script.SIGN_IN_ATTEMPTS


class _MidnightApi(run_script.Api):
    """The API, where the Geschäftsführer's session ends on its own (at midnight, or left idle) before
    the deploy's seed archives the business: the first look at it signs it out."""

    ended_early = False

    def session_ended(self, signed):
        if not self.ended_early:
            self.ended_early = True
            self._send("Signing out", "POST", "/v1/auth/logout", headers=signed.headers)
        return super().session_ended(signed)


def test_a_session_ending_before_the_archive_does_not_pass_for_the_reset(seed, catalogue, db_session, client):
    seed()
    taken: list[float] = []
    lines: list[str] = []

    _staged_run(_MidnightApi(client), _pauses({1: seed}, taken), lines)

    # The sign-in reached the old business again: the run watched that session until the archive.
    assert taken == [run_script.SIGN_IN_PAUSE_SECONDS, run_script.POLL_SECONDS, run_script.SIGN_IN_PAUSE_SECONDS]
    archived, new = _test_betriebe(db_session)
    assert (archived.status, new.status) == (DealershipStatus.OFFBOARDED, DealershipStatus.ACTIVE)
    assert lines[-1].startswith("The business is reset")


class _Outage:
    """Staging between two instances (render.yaml: its disk serves one at a time): Render stops the old
    instance before the new one has run its start command, the seed included. Until it serves, a request
    is refused, times out, or gets Render's own 502, 503 or 504. `answer_for` gives, for each request
    after the deploy started, such an answer, or None for the application's own."""

    def __init__(self, client) -> None:
        self.client, self.cookies = client, client.cookies
        self.answer_for: Callable[[int], httpx.Response | Exception | None] | None = None
        self.sent = 0

    def request(self, method, path, **kwargs):
        if self.answer_for is not None:
            answer = self.answer_for(self.sent)
            self.sent += 1
            if isinstance(answer, Exception):
                raise answer
            if answer is not None:
                return answer
        return self.client.request(method, path, **kwargs)


def _outage_deploy(staging: _Outage, answer_for, seed) -> Callable[[], str]:
    def deploy() -> str:
        staging.answer_for = answer_for  # Render stops the old instance
        seed()  # the new one's start command, before it serves
        return "dep-outage"

    return deploy


def test_the_run_waits_through_the_deploy_s_outage(seed, catalogue, db_session, client):
    seed()
    staging = _Outage(client)
    silence = {
        0: httpx.ConnectError("connection refused"),
        1: httpx.Response(502),
        2: httpx.ReadTimeout("timed out"),
        3: httpx.Response(503),
        4: httpx.Response(504),
        # 5: the old session's 401, from the new instance
        6: httpx.Response(502),  # the first sign-in: Render restarts the instance once more
    }
    taken: list[float] = []
    lines: list[str] = []

    run_script.run(
        run_script.Api(staging),
        dict(PASSWORDS),
        deploy=_outage_deploy(staging, silence.get, seed),
        report=lines.append,
        sleep=taken.append,
        clock=itertools.count().__next__,
    )

    # Five looks at the old session without an answer, then two sign-ins: the silent one is no refusal.
    assert taken == [run_script.POLL_SECONDS] * 5 + [run_script.SIGN_IN_PAUSE_SECONDS] * 2
    archived, new = _test_betriebe(db_session)
    assert (archived.status, new.status) == (DealershipStatus.OFFBOARDED, DealershipStatus.ACTIVE)
    assert lines[-1].startswith("The business is reset")


def test_staging_silent_past_the_deadline_stops_the_run_saying_so(seed, catalogue, client):
    seed()
    staging = _Outage(client)
    ticks = itertools.count(step=run_script.POLL_SECONDS)

    with pytest.raises(run_script.RunStopped, match="staging did not answer again within 30 minutes"):
        run_script.run(
            run_script.Api(staging),
            dict(PASSWORDS),
            deploy=_outage_deploy(staging, lambda sent: httpx.Response(502), seed),
            report=lambda line: None,
            sleep=lambda seconds: None,
            clock=ticks.__next__,
        )


def test_a_sign_in_without_an_answer_is_no_refusal(seed, catalogue, client):
    seed()
    staging = _Outage(client)
    unanswered = run_script.SIGN_IN_ATTEMPTS + 1
    # Request 0 reads the old session (401, from the new instance); the next sign-ins get no answer.
    silence = {sent: httpx.Response(502) for sent in range(1, unanswered + 1)}
    taken: list[float] = []
    lines: list[str] = []

    run_script.run(
        run_script.Api(staging),
        dict(PASSWORDS),
        deploy=_outage_deploy(staging, silence.get, seed),
        report=lines.append,
        sleep=taken.append,
        clock=itertools.count().__next__,
    )

    # More unanswered sign-ins than refusals the run allows, then the one that passes.
    assert taken == [run_script.SIGN_IN_PAUSE_SECONDS] * (unanswered + 1)
    assert lines[-1].startswith("The business is reset")


def test_sign_ins_never_answered_stop_the_run_at_the_deadline(seed, catalogue, client):
    seed()
    staging = _Outage(client)
    ticks = itertools.count(step=run_script.SIGN_IN_PAUSE_SECONDS)
    taken: list[float] = []

    def sleep(seconds: float) -> None:
        taken.append(seconds)
        assert len(taken) < 500, "the run never gave up"

    with pytest.raises(
        run_script.RunStopped, match="staging did not answer the Geschäftsführer's sign-in again within 30 minutes"
    ):
        run_script.run(
            run_script.Api(staging),
            dict(PASSWORDS),
            deploy=_outage_deploy(staging, lambda sent: httpx.Response(503) if sent else None, seed),
            report=lambda line: None,
            sleep=sleep,
            clock=ticks.__next__,
        )

    assert set(taken) == {run_script.SIGN_IN_PAUSE_SECONDS}


SIGNED = run_script.Signed(run_script.MANAGER, {"Cookie": f"{run_script.SESSION_COOKIE}=Zq3SessionToken"})


def _refused_connection(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"cannot reach {request.url}", request=request)


@pytest.mark.parametrize(
    ("answer", "says", "silent"),
    [
        (lambda request: httpx.Response(200, text="<html>maintenance</html>"), "answered 200 without JSON.", False),
        (lambda request: httpx.Response(500, json=["not", "an", "object"]), "the server answered 500.", False),
        (
            lambda request: httpx.Response(403, json={"error": {"code": "forbidden", "details": {"reason": "r"}}}),
            "the server answered 403 (r).",
            False,
        ),
        (_refused_connection, "no answer from the server (ConnectError).", True),
        (
            lambda request: httpx.Response(502, text="Bad Gateway"),
            "no answer from the server (Render answered 502).",
            True,
        ),
    ],
    ids=["no JSON", "JSON not an object", "a refusal", "no connection", "Render's 502"],
)
def test_an_answer_the_run_cannot_use_stops_it_with_a_plain_reason(answer, says, silent):
    api = run_script.Api(httpx.Client(base_url="http://localhost:8000", transport=httpx.MockTransport(answer)))

    with pytest.raises(run_script.RunStopped) as stopped:
        api.call("Reading the session", "GET", "/v1/auth/me", SIGNED)

    message = str(stopped.value)
    assert message.startswith("Reading the session: ") and message.endswith(says)
    assert isinstance(stopped.value, run_script.NoAnswer) is silent  # only silence is waited through
    assert stopped.value.__cause__ is None and (stopped.value.__context__ is None or stopped.value.__suppress_context__)
    assert "Zq3SessionToken" not in message and "localhost" not in message


def test_a_session_never_shows_its_cookie_and_a_url_with_a_user_is_not_repeated():
    assert "Zq3SessionToken" not in repr(SIGNED)
    refusal = run_script.base_url_refusal("https://anna:Zq3Password@dms-staging-tb9w.onrender.com")
    assert refusal is not None and "Zq3Password" not in refusal and "anna" not in refusal


# --- what it accepts -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://dms-staging-tb9w.onrender.com",
        "https://dms-staging-tb9w.onrender.com/",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "https://dms.nexotec.ch",
        "https://dms-staging-tb9w.onrender.com.evil.example",
        "https://dms-staging-tb9w.onrender.com/v1",
        "https://user@dms-staging-tb9w.onrender.com",
        "http://dms-staging-tb9w.onrender.com",
        "https://dms-staging-tb9w.onrender.com?x=1",
    ],
)
def test_it_goes_where_staging_session_goes_and_nowhere_else(url):
    assert (run_script.base_url_refusal(url) is None) == (staging_session.base_url_refusal(url) is None)


def test_it_calls_staging_s_deploy_hook_only_and_never_repeats_one():
    assert run_script.deploy_hook_refusal(HOOK) is None
    service = run_script.STAGING_SERVICE_ID
    wrong = (
        "https://api.render.com/deploy/srv-production0000000000?key=Zq3SecretDeployKey",
        f"http://api.render.com/deploy/{service}?key=Zq3SecretDeployKey",
        f"https://api.render.com.evil.example/deploy/{service}?key=Zq3SecretDeployKey",
        f"https://api.render.com/deploy/{service}",
        f"https://api.render.com/deploy/{service}?key=",
        f"https://api.render.com/deploy/{service}?key=Zq3SecretDeployKey&ref=0123abc",
        f"https://api.render.com/deploy/{service}?key=Zq3SecretDeployKey#x",
        f"https://api.render.com/deploy/{service}/x?key=Zq3SecretDeployKey",
    )
    # One refusal for every wrong value: nothing of the value is in it.
    (refusal,) = {run_script.deploy_hook_refusal(hook) for hook in wrong}
    assert refusal is not None and "Zq3SecretDeployKey" not in refusal


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.Response(200, json={"deploy": {"id": "dep-c3rfdgg6n88pa7t3a6ag"}}), "dep-c3rfdgg6n88pa7t3a6ag"),
        (httpx.Response(202), "a deploy Render had queued already"),
    ],
)
def test_the_deploy_hook_starts_one_deploy_and_names_it(monkeypatch, answer, expected):
    calls: list[str] = []

    def post(url, *, timeout):
        calls.append(url)
        return answer

    monkeypatch.setattr(run_script.httpx, "post", post)

    assert run_script.render_deploy(HOOK) == expected
    assert calls == [HOOK]


@pytest.mark.parametrize(
    "failure",
    [httpx.Response(401), httpx.ConnectError(f"cannot reach {HOOK}")],
    ids=["refused", "unreachable"],
)
def test_a_failed_deploy_hook_stops_the_run_without_repeating_the_hook(monkeypatch, failure):
    def post(url, *, timeout):
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(run_script.httpx, "post", post)

    with pytest.raises(run_script.RunStopped) as stopped:
        run_script.render_deploy(HOOK)

    assert "Zq3SecretDeployKey" not in str(stopped.value) and stopped.value.__cause__ is None


def _environment(monkeypatch, hook: str | None) -> None:
    for user in run_script.USERS:
        monkeypatch.setenv(user.password_var, PASSWORDS[user.key])
    if hook is None:
        monkeypatch.delenv(run_script.DEPLOY_HOOK_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(run_script.DEPLOY_HOOK_VARIABLE, hook)


def _caught_run(monkeypatch) -> dict[str, object]:
    caught: dict[str, object] = {}

    def run(api, passwords, *, deploy):
        caught.update(base_url=str(api.client.base_url), passwords=passwords, deploy=deploy)

    monkeypatch.setattr(run_script, "run", run)
    return caught


def test_main_hands_the_run_staging_s_hook_and_the_three_passwords(monkeypatch, capsys):
    _environment(monkeypatch, HOOK)
    caught = _caught_run(monkeypatch)
    started: list[str] = []
    monkeypatch.setattr(run_script, "render_deploy", lambda hook: started.append(hook) or "dep-1")

    assert run_script.main([]) == 0

    assert caught["base_url"].rstrip("/") == run_script.STAGING_BASE_URL
    assert caught["passwords"] == PASSWORDS
    assert caught["deploy"]() == "dep-1" and started == [HOOK]
    assert "Zq3SecretDeployKey" not in capsys.readouterr().out


def test_main_does_not_deploy_staging_from_a_local_run(monkeypatch, capsys):
    _environment(monkeypatch, HOOK)
    caught = _caught_run(monkeypatch)

    assert run_script.main(["--base-url", "http://localhost:8000"]) == 0

    assert caught["deploy"] is None
    assert "a run against http://localhost:8000 does not deploy" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("argv", "hook", "missing", "says"),
    [
        (["--base-url", "https://dms.nexotec.ch"], None, None, "is not staging"),
        (["--ask-for-reset", "--base-url", "https://dms.nexotec.ch"], None, None, "is not staging"),
        (["--ask-for-reset"], None, "DMS_TEST_BETRIEB_SELLER_PASSWORD", "Not set: DMS_TEST_BETRIEB_SELLER_PASSWORD"),
        ([], None, "DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD", "Not set: DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD"),
        ([], "https://api.render.com/deploy/srv-other?key=Zq3SecretDeployKey", None, "is not the deploy hook"),
    ],
    ids=[
        "foreign base URL",
        "only asking, foreign base URL",
        "only asking, a password missing",
        "a password missing",
        "another service's hook",
    ],
)
def test_main_refuses_a_wrong_setting_before_any_call(monkeypatch, capsys, argv, hook, missing, says):
    _environment(monkeypatch, hook)
    if missing:
        monkeypatch.delenv(missing)
    caught = _caught_run(monkeypatch)
    monkeypatch.setattr(run_script, "ask_for_reset_only", lambda api, passwords: pytest.fail("refused first"))

    assert run_script.main(argv) == 2

    assert caught == {}
    err = capsys.readouterr().err
    assert says in err and "Zq3SecretDeployKey" not in err


def test_ask_for_reset_only_asks_for_it_and_the_next_deploy_carries_it_out(seed, catalogue, db_session, client):
    # KAN-1177: the nightly run ends so after its drives; asked twice (the robot after each merge,
    # KAN-1171, asks too), the one open request answers.
    seed()
    lines: list[str] = []
    contracts = len(db_session.scalars(select(SalesContract)).all())  # the seed's samples have some

    run_script.ask_for_reset_only(run_script.Api(client), dict(PASSWORDS), report=lines.append)
    run_script.ask_for_reset_only(run_script.Api(client), dict(PASSWORDS), report=lines.append)

    (betrieb,) = _test_betriebe(db_session)
    assert betrieb.status == DealershipStatus.ACTIVE
    requests = db_session.scalars(select(TestDealershipReset)).all()
    assert [(r.dealership_id, r.archived_at) for r in requests] == [(betrieb.id, None)]
    assert lines[-1] == run_script.NO_DEPLOY_ASKED
    assert len(db_session.scalars(select(SalesContract)).all()) == contracts  # nothing sold

    seed()  # the next deploy

    archived, new = _test_betriebe(db_session)
    assert (archived.id, archived.status, new.status) == (
        betrieb.id,
        DealershipStatus.OFFBOARDED,
        DealershipStatus.ACTIVE,
    )


def test_main_asking_for_the_reset_only_starts_no_deploy_even_with_the_hook(monkeypatch, capsys):
    _environment(monkeypatch, HOOK)
    caught = _caught_run(monkeypatch)
    asked: list[dict[str, str]] = []
    monkeypatch.setattr(run_script, "ask_for_reset_only", lambda api, passwords: asked.append(passwords))
    monkeypatch.setattr(run_script, "render_deploy", lambda hook: pytest.fail("no deploy when only asking"))

    assert run_script.main(["--ask-for-reset"]) == 0

    assert asked == [PASSWORDS] and caught == {}
    assert "Zq3SecretDeployKey" not in capsys.readouterr().out


def test_main_asking_for_the_reset_only_says_why_it_stopped(monkeypatch, capsys):
    _environment(monkeypatch, None)

    def stopped(api, passwords):
        raise run_script.RunStopped("Signing in as the Geschäftsführer: refused.")

    monkeypatch.setattr(run_script, "ask_for_reset_only", stopped)

    assert run_script.main(["--ask-for-reset"]) == 1

    assert "The run stopped. Signing in as the Geschäftsführer: refused." in capsys.readouterr().err


# --- what it knows of the seed --------------------------------------------------------------------------


def test_it_signs_in_as_the_seed_s_three_users_to_the_seed_s_betrieb():
    assert run_script.LEGAL_NAME == seed_test_betrieb.LEGAL_NAME
    assert [(u.key, u.email, u.password_var) for u in run_script.USERS] == [
        (u.key, u.email, u.password_var) for u in seed_test_betrieb.USERS
    ]


def test_it_takes_the_samples_the_seed_writes():
    (laura,) = [contact for contact in base.samples.SAMPLE_CONTACTS if contact.key == "laura"]
    assert run_script.LAURA_EMAIL == laura.email
    assert run_script.LAURA_CAR_VIN in [car.vin for car in base.samples.CUSTOMER_CARS if car.owner == "laura"]
    assert base.samples.OPEN_OFFER[0] == "laura"
    assert run_script.SERVICE_PACKAGE in [package["name"] for package in base.seed_setup.SERVICE_PACKAGES]
