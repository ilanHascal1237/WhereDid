# WhereDid API: one uvicorn worker, built for Railway (see docs/hosting.md).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Deployed defaults; override with real env vars as needed.
    APP_ENV=production \
    # Railway's proxy sits in front of the container, so the client IP for
    # rate limiting comes from X-Forwarded-For.
    TRUST_PROXY_HEADERS=true \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000

# Shell form so $PORT (set by Railway) is expanded; exec so uvicorn is PID 1
# and gets SIGTERM directly for a graceful shutdown. Exactly one worker: the
# ESPN sync loop and the rate-limit table live in-process.
CMD exec uvicorn main:app --host 0.0.0.0 --port "${PORT}" --workers 1 --no-access-log --timeout-graceful-shutdown 10
