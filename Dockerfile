# One image = the FastAPI backend AND the website it serves.
# Build context is the REPOSITORY ROOT (the old backend-only build never copied the frontend,
# which is why the live site answered {"detail":"Not Found"} at "/").
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# Production dependencies only (no pytest, no scanners).
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

# Application code and the website. .dockerignore whitelists exactly these, so .env, tests,
# docs, credentials and Git history can never enter the image.
COPY backend/app ./app
COPY frontend ./frontend

# Run as an unprivileged user.
RUN useradd --create-home --shell /usr/sbin/nologin appuser
USER appuser

# Render provides $PORT. No --reload, no debug, "Server: uvicorn" banner disabled.
# Do NOT add --proxy-headers/--forwarded-allow-ips: the app derives the client IP itself (app/core/http.py)
# and uvicorn's wildcard trust would accept a forged X-Forwarded-For.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-server-header"]
