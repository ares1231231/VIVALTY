#!/bin/sh
# Production container entrypoint for Railway.
# Migrations run once at boot; gunicorn starts immediately after so the
# healthcheck can reach /healthz/ without waiting for seed/collectstatic.
set -e

echo "[start] Running migrations..."
python manage.py migrate --noinput

# Do not automatically publish demo or editorial inventory at boot.
python manage.py import_open_catalog data/gatehouse_algarve_2026-12-30.json --authorized --apply
python manage.py expire_external_listings

# Unfeature listings whose paid boosts lapsed (editorial features untouched).
echo "[start] Expiring lapsed featured boosts..."
python manage.py expire_featured || echo "[start] Boost expiry failed (non-fatal), continuing."

# Renewal reminders for boosts expiring within 2 days (idempotent via DB flag).
echo "[start] Sending boost-expiry reminders..."
python manage.py notify_expiring_boosts || echo "[start] Boost reminders failed (non-fatal), continuing."

echo "[start] Starting gunicorn on 0.0.0.0:${PORT:-8000} ..."
exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${GUNICORN_WORKERS:-2}" \
  --timeout 120 \
  --access-logfile - \
  --error-logfile -
