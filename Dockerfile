# One deployable (ADR-001/ADR-015) — this image is used for BOTH the web
# service and the outbox worker (docker-compose.yml's `app` and `worker`
# services): the same web/worker split render.yaml documents (where the
# worker is not provisioned on staging — KAN-234). Different process, not
# a second deployable.
#
# What this file is for (KAN-1120): staging does NOT run it — render.yaml
# builds natively (`runtime: python`, its own buildCommand). It has two
# users: `make up` (docker-compose.yml's `app` and `worker`) and the
# `docker build` step of pr-light and of the nightly static job, which
# proves the image still builds. It follows what staging runs: Python 3.13,
# the Node major in .node-version (meant for Render too; KAN-1134 — the test
# tests/test_kan1134_one_node_major.py holds this FROM line to it), the same
# build env apart from VITE_OUTBOX_WORKER_ABSENT (compose provisions the worker).

# --- frontend build stage ------------------------------------------------
FROM node:24-slim AS frontend-build
WORKDIR /build/frontend

# Manifests first, for Docker layer caching — `npm ci` at the workspace
# root needs every member's package.json to resolve against the lockfile,
# so all three have to be in place before it runs, not just the root one.
COPY frontend/package.json frontend/package-lock.json ./
COPY frontend/apps/dms/package.json apps/dms/package.json
COPY frontend/packages/ui-kit/package.json packages/ui-kit/package.json
RUN npm ci

COPY frontend/ .
RUN VITE_API_BASE_URL=/v1 npm run build

# --- python runtime stage -------------------------------------------------
FROM python:3.13-slim AS runtime
WORKDIR /app

# System deps for psycopg[binary]/cryptography wheels, plus WeasyPrint
# (WP-6b's PDF backend): its own pip wheel is pure Python, but at IMPORT
# time it dlopen()s these exact shared libraries (app/platform/services/
# document_render.py is the only file that imports it — verified against
# .venv/lib/*/site-packages/weasyprint/text/ffi.py's own _dlopen() calls,
# not assumed from general WeasyPrint docs). libharfbuzz0b is the Debian
# bookworm package name (this base image); a future bump to a Debian
# release that renames it to libharfbuzz0 needs this line updated too.
# fonts-dejavu-core supplies the actual glyphs — DE/FR/IT/EN are all
# Latin-script-with-diacritics, which that one family covers completely.
# --no-install-recommends keeps the image from also pulling in everything
# Debian marks as merely "suggested".
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libglib2.0-0 \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz0b \
    libfontconfig1 \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Dependencies before the code (KAN-1120): the install layer depends on
# pyproject.toml alone, so a change under app/ no longer re-installs every
# dependency. The editable install needs a package to find (`app*`), so an
# empty `app/__init__.py` stands in for it; the editable finder maps `app` to
# /app/app, where the real package is copied next.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py && pip install --no-cache-dir -e .
COPY app/ app/

COPY alembic.ini ./
COPY alembic/ alembic/
COPY scripts/ scripts/

# Built SPA, same path app/main.py already looks for — see its own comment
# on why this has to be frontend/apps/dms/dist specifically.
COPY --from=frontend-build /build/frontend/apps/dms/dist frontend/apps/dms/dist

EXPOSE 8000

# The migrate-then-serve part of render.yaml's web startCommand, without
# its demo seed: the default for a bare `docker run`, so the image and the
# real deploy target behave alike rather than diverging into two things that
# happen to both be called "the app". docker-compose.yml overrides it in
# both services built from this image: `app` with render.yaml's three
# steps (migrate, seed, serve), `worker` with migrate + `python -m app.worker`.
CMD ["sh", "-c", "alembic upgrade heads && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
