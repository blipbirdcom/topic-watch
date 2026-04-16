FROM python:3.11-slim

# Install CA certs (required for HTTPS to Telegram, RSS feeds, etc.)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first (layer cache)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source
COPY engine/   engine/
COPY watch.py  .
COPY entrypoint.py .

# Persistent data (SQLite DB + digest output) must be mounted from the host
VOLUME ["/app/data", "/app/output"]

# Config and .env are injected at runtime (see docker-compose.yml)
# Override these via environment variables if needed:
ENV CONFIG=config.yaml
ENV RUN_INTERVAL_SECONDS=1800

CMD ["python", "entrypoint.py"]
