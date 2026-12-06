#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
compose=(docker compose --project-name gpu-llm-orchestrator-stage4 --file compose.yaml)
case "${1:-}" in
  start)
    if [[ ! -e secrets/grafana.env ]]; then
      umask 077
      mkdir -p secrets
      python3 - <<'PY'
from pathlib import Path
from secrets import token_urlsafe

with Path("secrets/grafana.env").open("x") as env:
    env.write("GF_SECURITY_ADMIN_USER=stage4-admin\n")
    env.write(f"GF_SECURITY_ADMIN_PASSWORD={token_urlsafe(32)}\n")
PY
    fi
    "${compose[@]}" up -d --build
    ;;
  traffic) python3 drill.py ;;
  status) "${compose[@]}" ps ;;
  stop) "${compose[@]}" down ;;
  *) echo "Usage: $0 {start|traffic|status|stop}" >&2; exit 2 ;;
esac
