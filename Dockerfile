# The hosted API (task 022): Render builds this image; Neon holds the database.
FROM python:3.12-slim

# tzdata: the app's "today" and Naukri's one-update-per-local-day use the machine's zone,
# which is the user's (TZ below), not the container's UTC default.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9.7 /uv /bin/uv

ENV TZ=Asia/Kolkata \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app
# Dependencies first, so a code-only change reuses this layer.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY migrations ./migrations
COPY prompts ./prompts
COPY app ./app

RUN useradd --system --no-create-home career
USER career

# Render sets PORT. Migrations run on every start: free instances have no pre-deploy step,
# and an up-to-date database makes this a no-op. One worker: the login limiter and the
# job-collection lock live in process memory. Render's proxy sets the forwarded headers.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips '*'"]
