#!/usr/bin/env bash
# Full flow test: browser widget -> mock app -> GovBot gateway -> LLM service (CoreGovBotLlm_Service) -> real model.
#
#   bash scripts/full_flow.sh [path-to-CoreGovBotLlm_Service]
#
# It starts the LLM service if it is not already running on :8010 (that service reads its OWN .env), creates a scratch tenant
# and API key, starts the gateway (:8100) and the mock app (:8011), runs tests/e2e_full.py in a real browser, then stops what it
# started. The LLM service key is read from the LLM repo's .env at run time and handed to the gateway through its environment;
# it is never printed or written to another file. Needs: both repos' virtualenvs, Playwright with Edge (the mock app's venv).
set -euo pipefail

GB="$(cd "$(dirname "$0")/.." && pwd)"
CORE="$(cd "${1:-$GB/../CoreGovBotLlm_Service}" && pwd)"
APP="$(cd "${GOVBOT_APP_DIR:-$GB/../app}" && pwd)"
if [ -x "$GB/.venv/Scripts/python" ]; then SUB=Scripts; else SUB=bin; fi
PY_GB="$GB/.venv/$SUB/python"; PY_CORE="$CORE/.venv/$SUB/python"; PY_APP="$APP/.venv/$SUB/python"
RUN="$GB/data/full"; rm -rf "$RUN"; mkdir -p "$RUN"
STARTED=()

stop_port() {                                       # best effort, works from Git Bash on Windows and on Linux/macOS
  if command -v powershell.exe >/dev/null 2>&1; then
    powershell.exe -NoProfile -Command "Get-NetTCPConnection -LocalPort $1 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id \$_.OwningProcess -Force }" >/dev/null 2>&1 || true
  else
    fuser -k "$1/tcp" >/dev/null 2>&1 || true
  fi
}
cleanup() { for p in "${STARTED[@]:-}"; do [ -n "$p" ] && stop_port "$p"; done; }
trap cleanup EXIT

wait_for() {                                        # url, name
  for _ in $(seq 1 40); do curl -fs -m 3 "$1" >/dev/null 2>&1 && return 0; sleep 0.5; done
  echo "!! $2 did not come up (see $RUN/*.log)"; exit 1
}

[ -f "$CORE/.env" ] || { echo "!! $CORE/.env not found (copy .env.example and fill GOVBOT_SERVICE_KEY and GOVBOT_LLM_API_KEY)"; exit 1; }
SVC="$(grep '^GOVBOT_SERVICE_KEY=' "$CORE/.env" | head -1 | cut -d= -f2- | tr -d '\r')"
[ -n "$SVC" ] || { echo "!! GOVBOT_SERVICE_KEY is empty in $CORE/.env"; exit 1; }
grep -q '^GOVBOT_LLM_API_KEY=.\+' "$CORE/.env" || echo "!! warning: GOVBOT_LLM_API_KEY is empty in $CORE/.env, so the model call will fail"

echo "== 1/5 LLM service (:8010)"
if curl -fs -m 3 http://127.0.0.1:8010/health >/dev/null 2>&1; then
  echo "   already running, using it"
else
  (cd "$CORE" && GOVBOT_SESSION_DB="$RUN/core.sqlite3" nohup "$PY_CORE" -m uvicorn govbot.app:app --host 127.0.0.1 --port 8010 >"$RUN/core.log" 2>&1 &)
  STARTED+=(8010); wait_for http://127.0.0.1:8010/health "the LLM service"
fi

echo "== 2/5 scratch tenant and host API key (the form is only needed while the LLM app still requires one in init)"
export GOVBOT_DB="$RUN/gateway.db"
"$PY_GB" -m govbot.gateway tenant add "Full flow test" --origin http://127.0.0.1:8011 --form "$GB/examples/mockapp-form.json" >"$RUN/tenant.txt"
TID="$(awk '{print $3}' "$RUN/tenant.txt")"
HOSTKEY="$("$PY_GB" -m govbot.gateway key new "$TID" | tail -1 | tr -d '\r')"

echo "== 3/5 gateway (:8100) -> LLM service"
(cd "$GB" && GOVBOT_SIGNING_KEY="full-flow-signing-key-$(date +%s)-0123456789" GOVBOT_LLM_URL=http://127.0.0.1:8010 GOVBOT_LLM_SERVICE_KEY="$SVC" \
  nohup "$PY_GB" -m govbot.gateway serve --port 8100 >"$RUN/gateway.log" 2>&1 &)
STARTED+=(8100); wait_for http://127.0.0.1:8100/healthz "the gateway"

echo "== 4/5 mock app (:8011) -> gateway"
(cd "$APP" && APP_DB_URL="sqlite:///$RUN/app.db" GOVBOT_GATEWAY_URL=http://127.0.0.1:8100 GOVBOT_SECRET_KEY="$HOSTKEY" \
  nohup "$PY_APP" -m uvicorn backend.main:app --host 127.0.0.1 --port 8011 >"$RUN/app.log" 2>&1 &)
STARTED+=(8011); wait_for http://127.0.0.1:8011/api/govbot/status "the mock app"
echo "   status: $(curl -s http://127.0.0.1:8011/api/govbot/status)"

echo "== 5/5 browser test (real model, can take up to a minute per turn)"
set +e
E2E_SECRETS="$HOSTKEY,$SVC" PYTHONIOENCODING=utf-8 "$PY_APP" "$GB/tests/e2e_full.py" "$RUN/shots"
RC=$?
set -e
echo "== audit (no message text is stored)"
"$PY_GB" -m govbot.gateway audit --limit 12 || true
echo "logs and screenshots: $RUN"
exit $RC
