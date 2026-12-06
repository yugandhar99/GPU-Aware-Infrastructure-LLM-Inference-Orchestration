# Stage 4 image security review

Trivy 0.77.0 used database schema 2, updated **2026-12-06 01:12:45 UTC** and downloaded **2026-12-06 04:28:13 UTC**. The original and final images were rescanned with that same database across all severities. Final Trivy image IDs matched both the Docker image references and the running Stage 4 containers. Findings count affected packages per scanned component, so an advisory can appear in several binaries. [Scan summary and image IDs](evidence/stage4/security-scan-summary.txt)

| Service | High before → after | Critical before → after |
| --- | ---: | ---: |
| API | 12 → 0 | 0 → 0 |
| Grafana | 28 → 16 | 0 → 0 |
| Prometheus | 2 → 2 | 0 → 0 |

The inventories include advisory, installed and fixed versions where reported, severity, and package class. In Trivy output, `os-pkgs` means a distribution package and `lang-pkgs` means a language dependency, including dependencies embedded in Go binaries. The original Stage 4 scan evidence is retained separately. [Before inventory](evidence/stage4/security-before.tsv) · [After inventory](evidence/stage4/security-after.tsv) · [Original scan](evidence/stage4/image-scan.txt)

## Changes and selection

- **API.** Kept Python 3.14.10 and Alpine 3.24, pinned the base digest, and applied distribution updates during the build. BusyBox and related packages moved to `1.37.0-r32` and OpenSSL libraries to `3.5.10-r0`. The five Python High findings came from build tooling. The image installs and checks the existing dependency pins before removing pip and its `ensurepip` bootstrap from the runtime filesystem. Uvicorn still runs as UID/GID 65534.
- **Grafana.** Moved within the same patch line to 13.3.2 and pinned the upstream Alpine base digest. The stock Alpine candidate scanned at 23 High and the Ubuntu variant at 16 High, both with zero Critical. Applying the Alpine package updates to the stock Alpine candidate cleared its seven High OS findings. The local image keeps upstream Grafana binaries, the existing Grafana data volume, runtime UID 472 and the private login. [Grafana 13.3.2 release](https://github.com/grafana/grafana/releases/tag/v13.3.2)
- **Prometheus.** Kept and digest-pinned the stable 3.16.0 distroless release. The current registry tag resolved to the same digest and the 3.16.1 distroless tag was unavailable. The newer published 3.17.0 candidate was a prerelease. The library fix exists upstream and still requires a verified stable Prometheus build carrying it. [Prometheus releases](https://github.com/prometheus/prometheus/releases) · [Go advisory](https://pkg.go.dev/vuln/GO-2026-6860)

## Remaining High findings

All remaining High findings are embedded dependencies. Trivy lists fixed package or toolchain versions below. The inspected stable images still contain the versions in the after inventory. Resolution requires upstream service or plugin builds that include the fixes. Package presence alone does not establish reachability in this deployment, and no finding was excluded on that basis.

| Advisory | Affected component and installed version | Upstream fixed version | Possible exposure in this stack |
| --- | --- | --- | --- |
| CVE-2026-78661 | `golang.org/x/net` v0.61.0 in Prometheus and promtool, and v0.58.0–v0.61.0 across eight Grafana plugins | 0.62.0 | HTML parser resource exhaustion if an affected parser receives hostile HTML. Prometheus scrapes the fixed local API. promtool runs on local configuration. The eight flagged Grafana plugins have no provisioned datasource. |
| CVE-2026-137181 | OpenFGA v1.18.3 in Grafana server | 1.23.0 | Authorization evaluation and cache behavior can affect access decisions under timeout conditions. The Grafana server is active and its login is limited to the local demo. |
| CVE-2026-78669 | `golang.org/x/net` v0.58.0 and Go stdlib v1.26.7 in the Grafana MySQL plugin | x/net 0.60.0 and Go 1.26.9 or 1.27.2 on the respective release lines | HTTP/2 resource exhaustion in affected code. The MySQL datasource is unconfigured. |
| CVE-2026-111943 | Go stdlib v1.26.7 in the Grafana MySQL plugin | Go 1.26.10 or 1.27.3 | X.509 verification risk if the plugin processes untrusted certificate chains. The MySQL datasource is unconfigured. |
| CVE-2026-78667, CVE-2026-97031 | Go stdlib v1.26.7 in the Grafana MySQL plugin | Go 1.26.9 or 1.27.2 | Resource exhaustion in affected HTTP Range or TLS/ECH processing. The MySQL datasource is unconfigured. |
| CVE-2026-21728 | Tempo dependency v1.5.1-0.20260910130453-bcfe9f230c1d in the bundled Grafana Tempo plugin | 2.8.4, 2.9.2, or 2.10.2 | Large-query resource exhaustion in affected Tempo code. The Tempo datasource is unconfigured and this project runs no Tempo server. |
| CVE-2026-28377 | Same Tempo dependency in the bundled Grafana Tempo plugin | 2.10.3 | S3 encryption-key disclosure through an affected Tempo configuration endpoint. The demo supplies no Tempo service or S3 credentials. |

Keep the stack on `127.0.0.1` with Grafana authentication enabled and only the local Prometheus datasource configured. The API team header is a demo identifier and Prometheus has no login. Loopback bindings, the private Grafana login and resource limits reduce exposure. The local/demo restriction and residual High findings are part of the security review.

## Reproduce the checks

```bash
deploy/stage4/demo.sh start
trivy --cache-dir .local/stage4-security/cache image --download-db-only
trivy --cache-dir .local/stage4-security/cache --version

compose=(docker compose -f deploy/stage4/compose.yaml)
for service in api grafana prometheus; do
  container=$("${compose[@]}" ps -q "$service")
  image_id=$(docker inspect --format '{{.Image}}' "$container")
  trivy --cache-dir .local/stage4-security/cache image --image-src docker \
    --skip-db-update --skip-java-db-update --scanners vuln --format json \
    --output ".local/stage4-security/${service}.json" "$image_id"
done

deploy/stage4/demo.sh traffic
deploy/stage4/demo.sh stop
```

Alpine package availability and vulnerability counts can change on later rebuilds or database updates. Use the recorded image IDs and database timestamp when comparing results. The [post-remediation checks](evidence/stage4/security-verification.txt) cover the test suite, rules and live integration. The [original dashboard capture](images/stage4-grafana.png) is unchanged.
