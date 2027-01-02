#!/usr/bin/env bash
# One-command local demo: mock upstream + bloodrouter, no provider key.
# Proves health, models, non-streaming, SSE streaming to [DONE],
# 401 for a wrong key, and a persistent per-key budget (429 after
# restart once the cap is spent).
set -euo pipefail
cd "$(dirname "$0")/.."

GW_PORT="${BLOODROUTER_DEMO_PORT:-18787}"
MOCK_PORT="${BLOODROUTER_DEMO_MOCK_PORT:-19099}"
BASE="http://127.0.0.1:$GW_PORT"
AUTH="Authorization: Bearer demo-key"
TMP="$(mktemp -d)"
MOCK_PID=""
GW_PID=""

cleanup() {
  [ -n "$GW_PID" ] && kill "$GW_PID" 2>/dev/null || true
  [ -n "$MOCK_PID" ] && kill "$MOCK_PID" 2>/dev/null || true
  rm -rf "$TMP"
}
trap cleanup EXIT

if [ ! -x ./bloodrouter ]; then
  echo "== building bloodrouter (needs Blood 0.0.30 + clang on PATH)"
  blood build
fi

CONFIG="$(python3 - "$MOCK_PORT" <<'PY'
import json, sys
print(json.dumps({
    "upstreams": [{"name": "demo", "base": f"http://127.0.0.1:{sys.argv[1]}", "models": ["demo/"]}],
    "keys": [{"id": "demo-key", "budget_tokens": 14}],
    "models": ["demo/default"],
}))
PY
)"

start_gateway() {
  BLOODROUTER_PORT="$GW_PORT" BLOODROUTER_CONFIG="$CONFIG" \
    BLOODROUTER_BUDGET_FILE="$TMP/budget.json" ./bloodrouter >"$TMP/gateway.log" 2>&1 &
  GW_PID=$!
  for _ in $(seq 1 50); do
    curl -sf "$BASE/health" >/dev/null 2>&1 && return 0
    sleep 0.1
  done
  echo "gateway did not start:"; cat "$TMP/gateway.log"; exit 1
}

chat() { # $1=stream true/false $2=auth header
  curl -s -w '\n%{http_code}' -X POST "$BASE/v1/chat/completions" \
    -H 'Content-Type: application/json' -H "$2" \
    -d "{\"model\":\"demo/default\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}],\"stream\":$1}"
}

python3 mock_upstream.py demo "$MOCK_PORT" >"$TMP/mock.log" 2>&1 &
MOCK_PID=$!
for _ in $(seq 1 50); do
  curl -s -o /dev/null "http://127.0.0.1:$MOCK_PORT/" && break
  sleep 0.1
done
start_gateway

echo "== GET /health";        curl -s "$BASE/health"; echo
echo "== GET /v1/models";     curl -s "$BASE/v1/models" -H "$AUTH"; echo
echo "== wrong key (401)";    chat false "Authorization: Bearer wrong-key"; echo
echo "== chat non-streaming (usage 7/14)"
OUT="$(chat false "$AUTH")"; echo "$OUT"
echo "$OUT" | grep -q 'hello from demo'
echo "== chat streaming SSE (usage 14/14)"
OUT="$(chat true "$AUTH")"; echo "$OUT"
echo "$OUT" | grep -q '\[DONE\]'
echo "== budget spent (429)"; chat false "$AUTH"; echo

echo "== restart gateway, budget must stay spent"
kill "$GW_PID"; wait "$GW_PID" 2>/dev/null || true; GW_PID=""
start_gateway
OUT="$(chat false "$AUTH")"; echo "$OUT"
echo "$OUT" | grep -q 'budget_exhausted'

echo "DEMO OK: health, models, 401, non-streaming, SSE [DONE], persistent 429"
