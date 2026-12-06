# Pinned; Dependabot proposes bumps (.github/dependabot.yml).
FROM python:3.12.16-slim-trixie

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
EXPOSE 8000

# Docker uses this; Podman ignores it in its default OCI image format, so the
# Quadlet unit (deploy/quadlet/dailyquest.container) declares the same check.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"

# --proxy-headers: behind the Cloudflare Tunnel, trust X-Forwarded-Proto/For so
# the app sees https (Secure cookies, HSTS) and the real client IP (rate limits).
# Safe only because in production no port is published: the app is reachable
# solely by cloudflared on the private container network (deploy/quadlet/).
# --no-server-header: don't advertise the server software.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
