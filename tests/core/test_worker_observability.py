"""The outbox worker sets up logging, Sentry and the OTLP providers the way
the web process does (KAN-248, P-10).

Before KAN-248 `python -m app.worker` called none of them: an ERROR log —
the nightly reconciliation alarm, a failing daily job, a failed reservation
release — stayed in the process log, and the heartbeat's alarm gauges were
recorded against OTel's no-op meter, so nothing was ever exported.

No network: Sentry gets a capturing transport, and the OTLP exporters and
the metric reader are swapped for in-memory ones. The metrics test runs the
worker's set-up in a subprocess: OTel's global providers can be set once per
process, and no other test should run under them.
"""

import ast
import datetime as dt
import json
import logging
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from app import worker
from app.core import observability
from app.core.config import get_settings
from app.core.daily_scheduler import (
    _REGISTRY,
    RETRY_BACKOFF_CAP,
    register_daily_job,
    reset_failure_episodes,
    run_due_daily_jobs,
)

_FAKE_DSN = "https://public@sentry.example.invalid/1"


class _CapturingTransport(Transport):
    def __init__(self, options=None):
        super().__init__(options)
        self.events: list[dict] = []

    def capture_envelope(self, envelope):
        event = envelope.get_event()
        if event is not None:
            self.events.append(event)


@pytest.fixture(autouse=True)
def _isolated_process_state():
    """configure_logging replaces the root handlers and configure_sentry binds
    a global client; the scheduler registry is module-global. Put all three
    back so no other test runs under this one's set-up."""

    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    _REGISTRY.clear()
    reset_failure_episodes()
    yield
    _REGISTRY.clear()
    reset_failure_episodes()
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)
    root.handlers, root.level = handlers, level


def _settings(monkeypatch, **overrides):
    settings = get_settings().model_copy(update=overrides)
    monkeypatch.setattr(observability, "get_settings", lambda: settings)


def _capture_sentry(monkeypatch) -> _CapturingTransport:
    transport = _CapturingTransport()
    real_init = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda *a, **kw: real_init(*a, transport=transport, **kw))
    return transport


def test_an_error_logged_by_a_failing_daily_job_in_the_worker_becomes_a_sentry_event(db_session, monkeypatch):
    _settings(monkeypatch, sentry_dsn=_FAKE_DSN, otel_exporter_otlp_endpoint=None)
    transport = _capture_sentry(monkeypatch)

    worker.configure_observability()

    def _failing_job(db):
        raise RuntimeError("kan-248 induced fault")

    register_daily_job("kan248.failing", _failing_job)
    ran = run_due_daily_jobs(db_session, today=dt.date(2026, 10, 11))

    assert ran == []
    [event] = transport.events
    assert event["level"] == "error"
    assert event["logger"] == "app.core.daily_scheduler"
    [exception] = event["exception"]["values"]
    assert exception["type"] == "RuntimeError"
    assert exception["value"] == "kan-248 induced fault"


def test_a_daily_job_that_keeps_failing_sends_one_sentry_event_not_one_per_poll_cycle(db_session, monkeypatch):
    """KAN-303: with Sentry on, a job that raises on every attempt for an
    hour of poll cycles is one event; the retries log at WARNING, which
    Sentry keeps as breadcrumbs only (event_level=ERROR)."""

    _settings(monkeypatch, sentry_dsn=_FAKE_DSN, otel_exporter_otlp_endpoint=None)
    transport = _capture_sentry(monkeypatch)
    worker.configure_observability()

    attempts = []

    def _failing_job(db):
        attempts.append(1)
        raise RuntimeError("kan-303 provider outage")

    register_daily_job("kan303.failing", _failing_job)
    start = dt.datetime(2026, 10, 11, 6, 0, tzinfo=dt.UTC)
    for second in range(0, int(RETRY_BACKOFF_CAP.total_seconds() * 2), 1):
        run_due_daily_jobs(db_session, today=start.date(), now=start + dt.timedelta(seconds=second))

    assert len(attempts) > 1  # retried, on the backoff
    [event] = transport.events
    assert event["level"] == "error"
    assert event["exception"]["values"][0]["value"] == "kan-303 provider outage"


def test_the_worker_writes_json_log_lines_with_extra_fields(monkeypatch, capsys):
    """configure_logging, as app/main.py runs it: the worker's `extra` fields
    (the poll counts, the heartbeat's gauges) reach the log line."""

    _settings(monkeypatch, sentry_dsn=None, otel_exporter_otlp_endpoint=None)

    worker.configure_observability()
    logging.getLogger("app.worker").info("outbox poll", extra={"claimed": 3, "dead": 0})

    [line] = [json.loads(raw) for raw in capsys.readouterr().err.splitlines() if '"outbox poll"' in raw]
    assert line["logger"] == "app.worker"
    assert (line["claimed"], line["dead"]) == (3, 0)


def test_a_sentry_event_carries_no_secret_from_a_frame_or_an_extra_field(monkeypatch):
    """Secrets are never logged (CLAUDE.md): no stack-frame locals, and
    app.core.redact's SECRET_FIELDS scrubbed by name."""

    _settings(monkeypatch, sentry_dsn=_FAKE_DSN, otel_exporter_otlp_endpoint=None)
    transport = _capture_sentry(monkeypatch)
    worker.configure_observability()

    # Made at run time: the event carries source-context lines, so a literal
    # would be found there whether or not a value leaked.
    local_secret, extra_secret = f"local-{uuid.uuid4().hex}", f"extra-{uuid.uuid4().hex}"

    def _adapter_call(value):
        client_secret = value  # noqa: F841 - the frame local under test
        raise RuntimeError("provider refused")

    try:
        _adapter_call(local_secret)
    except RuntimeError:
        logging.getLogger("app.integration").exception(
            "provider call failed", extra={"client_secret": extra_secret, "provider": "auto_i_dat"}
        )

    [event] = transport.events
    serialized = json.dumps(event, default=str)
    assert local_secret not in serialized
    assert extra_secret not in serialized
    assert "auto_i_dat" in serialized  # an ordinary extra field still arrives


def test_a_web_500_sends_no_camel_case_secret_from_the_request_body(monkeypatch):
    """The web process's events carry the request body, camelCase on the wire
    (SecretWriteRequest's `secretValue`, a contact's `taxId`)."""

    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    _settings(monkeypatch, sentry_dsn=_FAKE_DSN, otel_exporter_otlp_endpoint=None)
    transport = _capture_sentry(monkeypatch)
    observability.configure_sentry()

    app = FastAPI()

    @app.put("/probe")
    async def probe(request: Request):
        await request.json()
        raise RuntimeError("kan-248 web fault")

    secret_value, tax_id = f"live-{uuid.uuid4().hex}", f"CHE-{uuid.uuid4().hex[:9]}"
    response = TestClient(app, raise_server_exceptions=False).put(
        "/probe", json={"secretValue": secret_value, "taxId": tax_id, "provider": "auto_i_dat"}
    )

    assert response.status_code == 500
    [event] = [e for e in transport.events if e.get("request")]
    serialized = json.dumps(event, default=str)
    assert secret_value not in serialized
    assert tax_id not in serialized
    assert event["request"]["data"]["provider"] == "auto_i_dat"  # the body is still there, scrubbed


def test_without_a_dsn_the_worker_leaves_sentry_inert(monkeypatch):
    _settings(monkeypatch, sentry_dsn=None, otel_exporter_otlp_endpoint=None)
    transport = _capture_sentry(monkeypatch)

    worker.configure_observability()
    logging.getLogger("app.worker").error("not reported anywhere")

    assert not sentry_sdk.get_client().is_active()
    assert transport.events == []


_GAUGE_PROBE = """
import json
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http import trace_exporter
from opentelemetry.sdk.metrics import export as metrics_export
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

reader = InMemoryMetricReader()
metrics_export.PeriodicExportingMetricReader = lambda exporter: reader
trace_exporter.OTLPSpanExporter = lambda **kw: InMemorySpanExporter()

from app import worker
from app.core import observability

worker.configure_observability()
observability.record_outbox_lag_seconds(7)
observability.record_dead_letter_count(0)
observability.record_consumer_lag_seconds("inventory.sales_contract_confirmed", 3)
observability.record_reconciliation_age_seconds(60)
observability.record_label_age_seconds("vehicle_party.vehicle", 120)
observability.record_due_work_lag_seconds(30)
observability.record_due_work_dead_count(0)
data = reader.get_metrics_data()
print(json.dumps({
    "metrics": sorted({m.name for rm in data.resource_metrics for sm in rm.scope_metrics for m in sm.metrics}),
    "tracerProvider": type(trace.get_tracer_provider()).__name__,
    "metricServiceNames": sorted({rm.resource.attributes["service.name"] for rm in data.resource_metrics}),
    "traceServiceName": trace.get_tracer_provider().resource.attributes["service.name"],
}))
"""


def test_with_an_otlp_endpoint_the_heartbeat_alarm_gauges_are_exported_from_the_worker():
    """The heartbeat's gauges (README's alarm table) are created at import
    against OTel's API meter and become real only once the process registers
    a MeterProvider. Before KAN-248 the worker registered none, so this list
    was empty. A fresh process, so the global providers stay out of every
    other test."""

    env = {**os.environ, "DMS_OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.example.invalid:4318"}
    env.pop("DMS_SENTRY_DSN", None)
    result = subprocess.run(
        [sys.executable, "-c", _GAUGE_PROBE],
        cwd=Path(worker.__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    probe = json.loads(result.stdout.strip().splitlines()[-1])

    assert probe["metrics"] == [
        "dms.consumer.lag_seconds",
        "dms.due_work.dead_count",  # KAN-1592
        "dms.due_work.lag_seconds",  # KAN-1592
        "dms.label.age_seconds",
        "dms.outbox.dead_letter_count",
        "dms.outbox.lag_seconds",
        "dms.reconciliation.age_seconds",
    ]
    assert probe["tracerProvider"] == "TracerProvider"
    # KAN-304: the worker reports as its own service, never as the web's.
    assert probe["metricServiceNames"] == ["dms-platform-worker"]
    assert probe["traceServiceName"] == "dms-platform-worker"


def test_the_worker_entrypoint_configures_observability_before_it_runs():
    """`python -m app.worker` is the only caller; pinned so the call cannot be
    dropped from the `__main__` block without failing the build."""

    tree = ast.parse(Path(worker.__file__).read_text())
    [main_block] = [
        node
        for node in tree.body
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and ast.unparse(node.test) == "__name__ == '__main__'"
    ]
    calls = [ast.unparse(stmt.value.func) for stmt in main_block.body if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)]

    assert calls[0] == "configure_observability"
    assert "run" in calls


def test_the_web_process_and_the_worker_report_as_two_services(monkeypatch):
    """KAN-304 — before, both reported as `dms-platform` with nothing to tell
    them apart. One setting names both (`DMS_OTEL_SERVICE_NAME`)."""

    web = observability.otel_resource_attributes("web")
    worker_attributes = observability.otel_resource_attributes("worker")

    assert web["service.name"] == "dms-platform"
    assert worker_attributes["service.name"] == "dms-platform-worker"
    assert web["deployment.environment"] == worker_attributes["deployment.environment"]
    renamed = get_settings().model_copy(update={"otel_service_name": "dms-staging"})
    monkeypatch.setattr(observability, "get_settings", lambda: renamed)
    assert observability.otel_resource_attributes("worker")["service.name"] == "dms-staging-worker"
