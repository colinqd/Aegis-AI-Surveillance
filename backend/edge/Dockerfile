FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml alembic.ini ./
COPY aegis_edge ./aegis_edge
COPY migrations ./migrations
COPY scripts ./scripts

RUN python -m pip install --no-cache-dir . \
    && groupadd --system --gid 10001 aegis \
    && useradd --system --uid 10001 --gid aegis --home-dir /nonexistent --shell /usr/sbin/nologin aegis \
    && mkdir -p /var/lib/aegis/recordings \
    && chown -R aegis:aegis /var/lib/aegis

USER 10001:10001

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"

CMD ["uvicorn", "aegis_edge.main:app", "--host", "0.0.0.0", "--port", "8080"]
