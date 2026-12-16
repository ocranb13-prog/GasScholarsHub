FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# Production dependencies only (no pytest, no scanners).
COPY requirements.txt .
RUN pip install -r requirements.txt

# Only the application code is copied. .dockerignore keeps .env, tests and credentials out.
COPY app ./app

# Run as an unprivileged user.
RUN useradd --create-home --shell /usr/sbin/nologin appuser
USER appuser

# Cloud Run provides $PORT. No --reload, no debug, and the "Server: uvicorn" banner is disabled.
# Do NOT add --proxy-headers/--forwarded-allow-ips: the app derives the client IP itself (core/http.py)
# and uvicorn's wildcard trust would accept a forged X-Forwarded-For.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-server-header"]
