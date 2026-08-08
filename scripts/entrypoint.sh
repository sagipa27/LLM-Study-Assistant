#!/bin/sh
set -e

if [ "$RUN_MIGRATIONS_ON_STARTUP" = "true" ]; then
    echo "Running database migrations..."
    alembic upgrade head
fi

echo "Seeding admin user (no-op if one already exists)..."
python -m app.infrastructure.persistence.seed_admin

echo "Starting API..."
# Behind a proxy/tunnel, uvicorn must be told to honour X-Forwarded-* or every
# request looks like it came from the proxy: request.client.host becomes the
# proxy's address, which silently turns per-IP login rate limiting into a single
# global limit shared by all users.
#
# Gated on the same flag as the application's own forwarded-header handling —
# these headers are client-spoofable, so trusting them is only safe when
# something in front of the app overwrites them.
if [ "$TRUST_PROXY_HEADERS" = "true" ]; then
    echo "TRUST_PROXY_HEADERS=true — honouring X-Forwarded-* headers"
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-server-header \
        --proxy-headers --forwarded-allow-ips='*'
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-server-header
