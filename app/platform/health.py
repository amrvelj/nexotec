import logging
import os
import re

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.deployment_environment import DeploymentEnvironment, current_deployment_environment
from app.db import get_db

router = APIRouter(tags=["health"])

logger = logging.getLogger(__name__)

# KAN-1171: the commit a deploy from git runs, as Render names it to the process (RENDER_GIT_COMMIT).
# Only a full SHA is shown: any other value in the variable is left out, never echoed.
_RENDER_COMMIT_VARIABLE = "RENDER_GIT_COMMIT"
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness only — must stay a static reply. A liveness probe that
    touches the database conflates "is this process alive" with "can it
    reach its dependencies" (that's /readyz below), and Kubernetes/Render
    both restart the process on a failing liveness check — restarting a
    healthy process because the database had a blip is the outage this
    endpoint must never cause.
    """

    # KAN-1171: it also names the commit this process runs, where the host says which (Render, for a
    # deploy from git), so the robot that runs the recorded test drives after a deploy of main
    # (.github/workflows/drives.yml) knows when staging serves the merge. Still a static reply: a
    # value of the process's environment, nothing reached. (A comment, not the docstring: the
    # docstring is the OpenAPI description, and schema.d.ts is generated from it.) Never in
    # production: an unauthenticated reply there names no exact version (the review of KAN-1171).
    reply = {"status": "ok"}
    commit = os.environ.get(_RENDER_COMMIT_VARIABLE, "")
    if _FULL_SHA.fullmatch(commit) and current_deployment_environment() is not DeploymentEnvironment.PRODUCTION:
        reply["commit"] = commit
    return reply


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> JSONResponse:
    """Real dependency check (WP-2 PR-3, closes half of G-16) — the gap
    /healthz's static dict left: it returned "ok" while the database was
    unreachable, since it never checked anything. Deliberately outside the
    AppError taxonomy (preserve-verbatim, 400-422 only, no 5xx member) —
    same posture as /healthz already had: an infra probe, not a business
    endpoint, so a plain JSONResponse here rather than adding a status
    code the taxonomy was never meant to carry.
    """

    # KAN-1837: the route needs no login, so a failure answers one fixed body. The driver's own text
    # can name the host, port, database and user; it goes to the log only, never into the answer.
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 — any DB failure means not ready, whatever the driver raises
        logger.exception("readiness check failed: the database did not answer")
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    return JSONResponse(status_code=200, content={"status": "ready"})
