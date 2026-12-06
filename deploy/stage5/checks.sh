#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

compose=(docker compose --file deploy/stage4/compose.yaml)
case "${1:-}" in
  observability)
    docker compose version
    "${compose[@]}" config --no-env-resolution --quiet
    "${STAGE5_PYTHON:-python3}" deploy/stage5/validate.py compose
    echo "Compose configuration valid"
    image=$("${compose[@]}" config --no-env-resolution --images prometheus)
    promtool=(docker run --rm --network none --entrypoint /bin/promtool
      --mount "type=bind,src=$PWD/deploy/stage4,dst=/etc/prometheus,readonly"
      --workdir /etc/prometheus "$image")
    "${promtool[@]}" check config prometheus.yml
    "${promtool[@]}" check rules alerts.yml
    "${promtool[@]}" test rules alerts.test.yml
    ;;
  build-api)
    docker build --pull --no-cache --file deploy/stage4/Dockerfile --tag gpu-llm-orchestrator:stage5-audit .
    ;;
  build-grafana)
    docker build --pull --no-cache --file deploy/stage4/Dockerfile.grafana \
      --tag gpu-llm-orchestrator-grafana:stage5-audit deploy/stage4/grafana
    ;;
  smoke)
    image=${2:-gpu-llm-orchestrator:stage5-audit}
    container=$(docker run --detach --network none --read-only --cap-drop ALL \
      --security-opt no-new-privileges --memory 192m --cpus 0.5 --pids-limit 64 "$image")
    trap 'docker rm -f "$container" >/dev/null' EXIT
    docker exec -i "$container" python - < deploy/stage5/smoke.py
    ;;
  smoke-grafana)
    container=$(docker run --detach --network none \
      --env GF_ANALYTICS_REPORTING_ENABLED=false \
      --env GF_ANALYTICS_CHECK_FOR_UPDATES=false \
      --env GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false \
      --env GF_PLUGINS_PREINSTALL_DISABLED=true \
      --env GF_AUTH_ANONYMOUS_ENABLED=false \
      --env GF_USERS_ALLOW_SIGN_UP=false \
      gpu-llm-orchestrator-grafana:stage5-audit)
    trap 'docker rm -fv "$container" >/dev/null' EXIT
    for attempt in {1..30}; do
      if health=$(docker exec "$container" wget -qO- http://127.0.0.1:3000/api/health 2>/dev/null); then
        printf '%s\n' "$health" | python3 -c 'import json,sys; assert json.load(sys.stdin)["database"] == "ok"'
        echo "PASS: rebuilt Grafana responds over private container loopback with database status ok"
        exit 0
      fi
      sleep 1
    done
    echo "Grafana failed to become healthy" >&2
    exit 1
    ;;
  history)
    docker run --rm --network none --read-only \
      --mount "type=bind,src=$PWD,dst=/repo,readonly" \
      --env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=safe.directory --env GIT_CONFIG_VALUE_0=/repo \
      ghcr.io/gitleaks/gitleaks:v8.30.0@sha256:691af3c7c5a48b16f187ce3446d5f194838f91238f27270ed36eef6359a574d9 \
      git --redact=100 --no-banner --no-color --log-opts=--all /repo
    ;;
  *) echo "Usage: $0 {observability|build-api|build-grafana|smoke|smoke-grafana|history}" >&2; exit 2 ;;
esac
