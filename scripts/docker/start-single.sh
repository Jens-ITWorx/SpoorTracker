#!/usr/bin/env bash
set -euo pipefail

BACKEND_PORT="${BACKEND_PORT:-8501}"

# --proxy-headers laat uvicorn het echte client-IP uit X-Forwarded-For van de
# lokale nginx overnemen; anders deelt elke gebruiker dezelfde rate-limit-bucket.
# --no-access-log: nginx logt elk request al naar stdout; dubbel loggen
# verdubbelt alleen het logvolume.
uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT" --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log &
backend_pid="$!"

cleanup() {
  if kill -0 "$backend_pid" >/dev/null 2>&1; then
    kill "$backend_pid" >/dev/null 2>&1 || true
  fi
}
trap cleanup TERM INT EXIT

backend_ready=false
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:${BACKEND_PORT}/health/ready" >/dev/null 2>&1; then
    backend_ready=true
    break
  fi
  if ! kill -0 "$backend_pid" >/dev/null 2>&1; then
    wait "$backend_pid"
  fi
  sleep 1
done

if [[ "$backend_ready" != "true" ]]; then
  echo "SpoorTracker backend werd niet ready binnen de startup window" >&2
  exit 1
fi

nginx -e stderr -g 'daemon off;' &
nginx_pid="$!"

wait -n "$backend_pid" "$nginx_pid"
exit_code="$?"
cleanup
exit "$exit_code"
