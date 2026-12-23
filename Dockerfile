# Fahrplan bot: one small image (Python 3.12, uv). Run with docker compose (compose.yaml).
FROM python:3.12-slim-bookworm

ARG UID=1000
ARG GID=1000

ENV TZ=Europe/Berlin \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd -g "$GID" app && useradd -m -u "$UID" -g "$GID" -s /usr/sbin/nologin app

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

USER app
CMD ["fahrplanbot"]
