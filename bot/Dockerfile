# syntax=docker/dockerfile:1.7
# Multi-stage build with uv as the package manager.
# Stage 1 — install deps + project into /opt/venv.
# Stage 2 — minimal runtime with ffmpeg (for Whisper voice conversion later).

FROM python:3.12-slim AS builder

# Install uv (pinned)
COPY --from=ghcr.io/astral-sh/uv:0.4.18 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src

RUN uv venv /opt/venv \
    && . /opt/venv/bin/activate \
    && uv pip install -e .

# ─── runtime ───
FROM python:3.12-slim AS runtime

# ffmpeg — used in P2.5 to normalize voice messages before sending to Whisper API.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /app /app

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# /healthz lives on this port (internal docker network only — никаких ports: bind'ов в compose)
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://127.0.0.1:8080/healthz', timeout=3).raise_for_status()" || exit 1

CMD ["python", "-m", "cos_bot"]
