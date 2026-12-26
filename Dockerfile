# Pinned to an exact version: bump it by hand (README, "Maintenance"). The
# registry is spelled out because Debian's Podman doesn't guess it for short names.
FROM docker.io/library/python:3.12.16-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Unprivileged user; it owns only the data directory (the SQLite volume).
RUN useradd --system --uid 10001 --no-create-home dq \
    && mkdir -p /app/data && chown dq:dq /app/data

COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini ./

USER dq
EXPOSE 10000

# Docker uses this; Podman ignores it in its default OCI image format, so the
# Quadlet unit (deploy/quadlet/dailyquest.container) declares the same check.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:10000/health', timeout=2)"

# Port 10000: the same number inside the container and on the host (the
# server's own services use 10000 and up, each behind Caddy).
# --proxy-headers: behind Caddy, trust X-Forwarded-Proto/For so the app sees
# https (Secure cookies, HSTS) and the real visitor IP (rate limits). Safe only
# because in production the port is published on 127.0.0.1: nothing but Caddy,
# which replaces any X-Forwarded-For the visitor sent, can reach the app.
# --no-server-header: don't advertise the server software.
# The request log is on by default; UVICORN_ACCESS_LOG=false turns it off.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "10000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
