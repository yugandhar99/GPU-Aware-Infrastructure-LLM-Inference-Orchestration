# Stage 5 · Security review

The recorded local scans used Trivy 0.77.0 with advisory database schema 2, updated `2026-12-06T01:12:45.359165251Z` and downloaded `2026-12-06T04:54:36.009845968Z`. The update timestamp matches the Stage 4 database snapshot. Findings are counted per scanned component and package, so one CVE can appear in multiple rows. All severities are retained and no CVE suppressions are applied. [Stage 4 review](STAGE4-SECURITY.md) · [Stage 5 tool evidence](evidence/stage5/tooling.txt)

| Scan target | Critical | High | Medium | Low | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python requirement files (18 application and 2 CI tool pins) | 0 | 0 | 0 | 0 | 0 |
| API container | 0 | 0 | 0 | 0 | 0 |
| Prometheus distroless 3.16.0 | 0 | 2 | 4 | 0 | 2 |
| Grafana 13.3.2 with Alpine updates | 0 | 16 | 42 | 1 | 4 |

Trivy found zero source secret matches in the tracked and nonignored snapshot. Gitleaks 8.30.0 reported zero leaks over seven commits reachable from local refs. These results cover recognized patterns and packages in the scanner data. [Application scan](evidence/stage5/application-scan.tsv) · [Observability inventory](evidence/stage5/observability-scan.tsv) · [Git history scan](evidence/stage5/history.txt)

## Exact residual High findings

Fixed versions are upstream package or toolchain fixes. The inspected images still carry the affected versions. Updating an Alpine package cannot upgrade a dependency compiled into a Go binary. At audit time the upstream stable releases were Prometheus 3.16.0 and Grafana 13.3.2. Fresh uncached builds used the existing digest pins and Alpine upgrades. [Prometheus release](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) · [Grafana release](https://github.com/grafana/grafana/releases/tag/v13.3.2)

The inventory records every affected component path and all lower-severity advisory rows.

| Service/component | Advisory | Package and installed version | Listed fixed version |
| --- | --- | --- | --- |
| Prometheus and promtool | CVE-2026-78661 | golang.org/x/net v0.61.0 | 0.62.0 |
| Grafana PostgreSQL, Pyroscope, Jaeger, MSSQL, OpenTSDB, and Tempo plugins | CVE-2026-78661 | golang.org/x/net v0.61.0 | 0.62.0 |
| Grafana Loki plugin | CVE-2026-78661 | golang.org/x/net v0.60.0 | 0.62.0 |
| Grafana MySQL plugin | CVE-2026-78661 | golang.org/x/net v0.58.0 | 0.62.0 |
| Grafana server | CVE-2026-137181 | github.com/openfga/openfga v1.18.3 | 1.23.0 |
| Grafana MySQL plugin | CVE-2026-78669 | golang.org/x/net v0.58.0 | 0.60.0 |
| Grafana MySQL plugin | CVE-2026-111943 | Go stdlib v1.26.7 | 1.26.10 or 1.27.3 |
| Grafana MySQL plugin | CVE-2026-78667, CVE-2026-78669, CVE-2026-97031 | Go stdlib v1.26.7 | 1.26.9 or 1.27.2 |
| Grafana Tempo plugin | CVE-2026-21728 | github.com/grafana/tempo v1.5.1-0.20260910130453-bcfe9f230c1d | 2.8.4, 2.9.2, or 2.10.2 |
| Grafana Tempo plugin | CVE-2026-28377 | github.com/grafana/tempo v1.5.1-0.20260910130453-bcfe9f230c1d | 2.10.3 |

Prometheus scrapes the fixed local API, and promtool reads repository configuration. The eight flagged Grafana datasource plugins are unconfigured. Grafana server itself runs and carries the OpenFGA advisory, so its access-control exposure remains relevant. Package presence does not establish reachability. See the Stage 4 advisory review for exposure details. [Stage 4 advisory review](STAGE4-SECURITY.md#remaining-high-findings)

## Acceptance boundary

The application gate fails on High or Critical vulnerabilities in dependencies or the API image, any source secret match, missing dependency coverage, or scanner error. The dedicated observability inventory records all severities and exits successfully when scanning completes, regardless of findings. A new Critical or High observability finding requires review before accepting that image for the demo. The workflow does not grant deployment approval.

The inventory check passed on the final revision of [PR #4](https://github.com/yugandhar99/gpu-llm-orchestrator/pull/4), which merged at `07bcccc9928d824b08db92eb48aad0d18fc85a74`. A successful inventory check confirms scan completion. The table above records the local scan counts. Post-merge checks on `main` were outside this verification. [Stage 5 CI run 47612222361](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222361) · [Observability vulnerability inventory run 47612222327](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222327)

This localhost-only portfolio prototype simulates GPU capacity and inference output. Keep Grafana, Prometheus, and the API published on `127.0.0.1`. Grafana requires a private generated login and provisions only the local Prometheus datasource. Prometheus has no login. The API's caller-supplied `X-Team` header **is not authentication**. Do not expose these services publicly or use the inventory as a production acceptance decision.
