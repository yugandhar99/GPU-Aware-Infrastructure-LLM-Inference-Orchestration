#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
work=${STAGE5_SCAN_DIR:-.local/stage5}
mkdir -p "$work/cache"
scan=(trivy --cache-dir "$work/cache")
flags=(--scanners vuln --ignorefile /dev/null --skip-db-update --skip-java-db-update --format json)

case "${1:-}" in
  refresh)
    "${scan[@]}" image --download-db-only --no-progress
    "${scan[@]}" --version
    ;;
  gate)
    snapshot=$(mktemp -d "$work/source.XXXXXXXX")
    trap 'rm -rf -- "$snapshot"' EXIT
    # Mirror only versioned or nonignored worktree files. Never scan private lab state.
    while IFS= read -r -d '' path; do
      if [[ -f "$path" && ! -L "$path" ]]; then
        install -D -m 600 -- "$path" "$snapshot/$path"
      fi
    done < <(git ls-files -z --cached --others --exclude-standard)
    "${scan[@]}" fs "${flags[@]}" --output "$work/dependencies.json" "$snapshot"
    "${scan[@]}" fs --scanners secret --ignorefile /dev/null --format json \
      --output "$work/secrets.json" "$snapshot"
    "${scan[@]}" image "${flags[@]}" --image-src docker \
      --output "$work/api.json" gpu-llm-orchestrator:stage5-audit
    python3 deploy/stage5/scan_report.py "$work" gate
    ;;
  inventory)
    image=$(docker compose --file deploy/stage4/compose.yaml config --no-env-resolution --images prometheus)
    docker pull "$image"
    "${scan[@]}" image "${flags[@]}" --image-src docker --output "$work/prometheus.json" "$image"
    "${scan[@]}" image "${flags[@]}" --image-src docker \
      --output "$work/grafana.json" gpu-llm-orchestrator-grafana:stage5-audit
    python3 deploy/stage5/scan_report.py "$work" inventory
    ;;
  *) echo "Usage: $0 {refresh|gate|inventory}" >&2; exit 2 ;;
esac
