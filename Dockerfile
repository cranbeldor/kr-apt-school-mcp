# kr-apt-school-mcp — Apify Actor / standalone server image
# Zero third-party dependencies: Python 3.12 standard library only.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    KR_APT_MCP_DATA_DIR=/app/data

# Run as an unprivileged user.
RUN groupadd --system app && useradd --system --gid app --create-home app

WORKDIR /app

# Copy the package, Actor entrypoint, and the normalized data snapshot (data/*.json.gz ~7.4 MB)
COPY --chown=app:app . /app
USER app

# Apify injects ACTOR_WEB_SERVER_PORT for Server Actors (usesStandbyMode=true); the platform
# readiness probe hits GET / (200 OK). For a normal run, Apify invokes `python main.py` and
# passes input via the key-value store; a zero-dependency REST fallback is built in.
CMD ["python", "main.py"]
