#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
if [[ -e .env ]] || compgen -G 'apps/web/.env*' > /dev/null; then
  echo "Run this smoke script from a clean checkout without local environment files." >&2
  exit 1
fi

export APP_ENV=development AI_PROVIDER_MODE=mock PAYMENT_MODE=mock STORAGE_BACKEND=memory
export ENABLE_LIVE_PAYMENTS=false ENABLE_TAVILY_SEARCH=false ENABLE_TYPESAFE_CHAT_ROUTING=false
export LANGSMITH_TRACING=false NEXT_PUBLIC_TRUSTPAY_PROFILE=demo
export A2A_SHARED_SECRET=ci-synthetic-a2a-secret
export A2A_SALES_URL=http://127.0.0.1:8002 A2A_TRUSTED_PEERS=http://127.0.0.1:8002
export AI_SERVICE_URL=http://127.0.0.1:8001

logs="$PWD/.cache/ci-stack"
mkdir -p "$logs"
pids=()
cleanup() {
  if (( ${#pids[@]} )); then
    kill "${pids[@]}" 2>/dev/null || true
    wait "${pids[@]}" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start() {
  local log="$1" dir="$2"
  shift 2
  (cd "$dir" && exec "$@") > "$logs/$log.log" 2>&1 &
  pids+=("$!")
}

wait_for_http() {
  local url="$1" pid="$2"
  for ((attempt = 0; attempt < 60; attempt++)); do
    if curl --fail --silent --max-time 2 "$url" >/dev/null; then
      printf 'Ready %s\n' "$url"
      return 0
    fi
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  printf 'Service did not become ready at %s. See %s.\n' "$url" "$logs" >&2
  return 1
}

start sales services/ai .venv/bin/python -m app.sales_a2a_server
wait_for_http "$A2A_SALES_URL/healthz" "${pids[0]}"
start ai services/ai .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
wait_for_http "$AI_SERVICE_URL/api/v1/healthz" "${pids[1]}"
start web apps/web node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000
wait_for_http "http://127.0.0.1:3000/login" "${pids[2]}"

pnpm test:e2e
