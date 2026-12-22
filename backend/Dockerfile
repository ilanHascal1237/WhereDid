# WhereDid API: one uvicorn worker, deployed on Render's free tier via
# render.yaml (see docs/deploy.md). Works on any Docker host.
# Pinned by digest so a re-pushed tag can't change what gets built.
# Dependabot (docker ecosystem, .github/dependabot.yml) proposes updates.
FROM python:3.15-slim@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Deployed defaults; override with real env vars as needed.
    APP_ENV=production \
    # A platform proxy sits in front of the container, so the client IP for
    # rate limiting comes from X-Forwarded-For (rightmost entry by default).
    # On Render, render.yaml also sets CLIENT_IP_HEADER=CF-Connecting-IP.
    TRUST_PROXY_HEADERS=true \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
# Wheels only: no compiler is installed, so nothing gets built from source
# and no build tools end up in the image. requirements.txt is a full lock
# (generated from requirements.in by pip-compile): every package, including
# transitive ones, is pinned with its sha256, and --require-hashes refuses
# anything unpinned or whose download doesn't match.
RUN pip install --require-hashes --only-binary=:all: -r requirements.txt

COPY . .

# Precompile once at build time (PYTHONDONTWRITEBYTECODE stops it at runtime),
# so the container runs fine with a read-only filesystem. The code stays
# owned by root and is read-only to the app user.
RUN python -m compileall -q /app \
    && useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000

# Shell form so $PORT (if the platform sets one) is expanded; exec so uvicorn is PID 1
# and gets SIGTERM directly for a graceful shutdown. Exactly one worker: the
# ESPN sync loop and the rate-limit table live in-process.
# --no-server-header: don't advertise uvicorn. --no-proxy-headers: the app
# picks the client IP itself (CLIENT_IP_HEADER / TRUST_PROXY_HEADERS).
# --limit-concurrency: past 100 in-flight requests, answer 503 at once
# instead of queueing until the 512 MB instance runs out of memory.
CMD exec uvicorn main:app --host 0.0.0.0 --port "${PORT}" --workers 1 --no-access-log \
    --no-server-header --no-proxy-headers --limit-concurrency 100 --timeout-graceful-shutdown 10
