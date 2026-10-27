#!/bin/sh
# Container entry point (Hugging Face Space or any Docker host).
# Saved runs and the literature cache go to /data when a persistent volume is mounted there,
# otherwise to ~/data (lost when the container restarts).
set -e
DATA=/data
[ -d "$DATA" ] && [ -w "$DATA" ] || DATA="$HOME/data"
mkdir -p "$DATA"
export CACHE_DB="${CACHE_DB:-$DATA/cache.sqlite}"
export USERS_FILE="${USERS_FILE:-$DATA/users.json}"

# Accounts: the USERS_JSON secret holds the whole users file (bcrypt hashes, made with
# scripts/manage_users.py), so accounts survive restarts without a persistent volume.
if [ -n "$USERS_JSON" ]; then
  printf '%s' "$USERS_JSON" > "$USERS_FILE"
fi

if [ -z "$SECRET_KEY" ] || [ "$SECRET_KEY" = "change-me-in-.env" ]; then
  echo "WARNING: SECRET_KEY is not set; sessions end whenever the app restarts." >&2
  SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
  export SECRET_KEY
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips '*'
