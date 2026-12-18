FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY config ./config

RUN uv venv /opt/venv && \
    UV_PYTHON=/opt/venv/bin/python uv pip install --no-cache .

FROM python:3.12-slim AS runtime

RUN useradd --create-home --shell /bin/bash appuser
WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /app/config /app/config

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    IMGW_CONFIG_DIR=/app/config \
    IMGW_HOST=0.0.0.0 \
    IMGW_PORT=8090

RUN mkdir -p /app/logs && chown -R appuser:appuser /app
USER appuser

EXPOSE 8090

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/healthz')"

CMD ["sh", "-c", "imgw serve --config \"$IMGW_CONFIG_DIR\" --host \"$IMGW_HOST\" --port \"$IMGW_PORT\""]
