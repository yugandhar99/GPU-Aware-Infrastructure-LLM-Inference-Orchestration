# Stage 4 · Inference observability and capacity planning

```text
Bounded traffic → FastAPI → pending queue → mock worker → terminal outcome
                      │                         │
                      │                 simulated scheduler
                      │                         │
                      └────── /metrics ──────────┘
                                   ↑ scrape every 2 s
                              Prometheus → alert rules
                                   ↑ query
                          Grafana provisioned dashboard
```

## Run the local demonstration

From the repository root, run these commands with Docker Compose v2 and Python 3. The stack uses project name `gpu-llm-orchestrator-stage4` and two project-specific volumes.

```bash
deploy/stage4/demo.sh start
deploy/stage4/demo.sh status
deploy/stage4/demo.sh traffic
deploy/stage4/demo.sh stop
```

Open Grafana at http://127.0.0.1:13184/d/gpu-llm-stage4/gpu-llm-inference-observability and read the login locally from `deploy/stage4/secrets/grafana.env`. The script generates a random password on first start and creates the ignored file with owner-only permissions. The file initializes Grafana credentials on first use of its database volume. The Docker daemon and users with Docker access can read container configuration. Grafana disables anonymous access and self-signup. Prometheus is at http://127.0.0.1:19194 and API metrics are at http://127.0.0.1:18184/metrics. The API's `X-Team` header is a demo identifier. Keep all three endpoints on loopback.

The traffic drill sends a 14-request burst with at most four concurrent submissions, two temporary manual reservations, four short-deadline jobs and a recovery request. It waits for expected alerts with time limits and releases its temporary reservations. The demo has one worker, eight pending slots, a bounded in-memory job store and a synthetic backend delay of 1.5 seconds. Compose caps CPU, memory and process counts per service. Prometheus retains up to one day or 128 MB of TSDB blocks, with additional storage for its write-ahead log and active data. The stop command removes only this project's containers and network while preserving its data volumes and credentials.

## Metric semantics

| Metric | Interpretation |
| --- | --- |
| `orchestrator_http_requests_total` | Local HTTP requests by registered route template and status class. Unmatched routes share a label and scrapes are excluded. |
| `orchestrator_inference_submitted_total` | Newly admitted jobs. Idempotent replays count as HTTP requests only. |
| `orchestrator_inference_completed_total` | One terminal outcome per admitted job, including deadlines, backend failures and cancellations. |
| `orchestrator_inference_pending`, `orchestrator_inference_running` | Queue and active job sizes at scrape time. |
| `orchestrator_inference_rejected_total` | Admission rejections for an impossible simulated device requirement, a full queue, a full job store or an unavailable dispatcher. Temporary contention for eligible slots waits in the queue. |
| `orchestrator_inference_processing_seconds` | Local monotonic wall time from dispatch through terminal cleanup, including retry attempts. Jobs terminal while queued have no processing observation. |
| `orchestrator_inference_end_to_end_seconds` | Local monotonic wall time from admission through terminal cleanup, including queue wait. |
| `orchestrator_inference_retries_total` | Additional backend attempts actually started. |
| `orchestrator_gpu_simulation_*` | Fixture slot inventory, availability, reservations, configured fixture memory totals and hypothetical worker count. Slots marked occupied are excluded from schedulable capacity. |

The job's result and backend delay are synthetic. Latencies measure the local orchestration path and include that delay. P95 is a histogram estimate over a short traffic window. Stage 4 collects no physical VRAM, NVIDIA telemetry, real GPU utilization or model generation performance. Job IDs, request headers, prompts, tokens, caller identities and raw URL paths are excluded from labels.

The recommendation starts at one worker and is bounded by a configured maximum of eight and the configured schedulable slot count, which is two in this fixture. An empty fixture yields zero. Pending demand above the current recommendation raises it by one. With an empty queue and fewer running jobs than the recommendation, it falls by one. Changes are at least five seconds apart. The controller considers aggregate fixture slots. Per-job memory fit and manual reservations can still prevent dispatch. It publishes recommendations only. Worker count, Kubernetes resources and GPU inventory remain fixed during a run. Single-process API counters, jobs and recommendations reset with the API process.

## Alert runbooks

Look at the Prometheus **Alerts** page while running the drill. These rules evaluate locally and have no notification receiver.

### Service unavailable

Stop the API with `docker compose -f deploy/stage4/compose.yaml stop api`. A failed or missing scrape for six seconds fires `Stage4ServiceUnavailable`. Inspect the API container status and startup logs, then run `docker compose -f deploy/stage4/compose.yaml start api` and confirm the target returns to `up=1` and the alert clears.

### Backlog pressure

Run `deploy/stage4/demo.sh traffic`. A queue at least half full for four seconds fires `Stage4BacklogPressure`. Compare pending, running, rejection and end-to-end latency metrics. Wait for accepted jobs to drain and verify pending falls below four and rejections stop increasing.

### Elevated failures

The short-deadline phase of the traffic drill submits four 300 ms jobs to the 1.5 s mock backend. `Stage4ElevatedFailures` fires after four seconds with at least 25% failed or timed-out completions and an estimated two or more errors over one minute. Inspect the terminal outcome breakdown and processing histogram to distinguish queue deadlines from dispatched deadlines. Confirm the normal-deadline follow-up succeeds and let the error window expire.

### Simulated capacity saturation

The manual reservation phase holds both schedulable simulated slots until the alert fires. Inspect `orchestrator_gpu_simulation_slots` by state and compare inference reservations to all reservations. Release any manual reservations created by the drill and confirm the free-slot count recovers and the alert clears.

## Verification and image risk

Offline rules exercise firing and non-firing conditions. The browser evidence uses the live dashboard and a fixed time range over the bounded drill. Query snapshots are scraped observations and can lag behind direct API observations by the scrape interval.

The security pass compared the exact original and final image IDs with Trivy database 2, updated 2026-12-06 01:12:45 UTC. High findings fell from 12 to 0 for the API and from 28 to 16 for Grafana. Prometheus remained at 2. Critical findings were zero in every scan.

Prometheus retains CVE-2026-78661 in its embedded Go HTML parser dependency. Grafana retains CVE-2026-137181 in server authorization code and CVE-2026-78661, CVE-2026-78669, CVE-2026-111943, CVE-2026-78667, CVE-2026-97031, CVE-2026-21728, and CVE-2026-28377 in bundled plugins. Fixed library or toolchain versions are available per Trivy, and the selected vendor builds still embed the affected versions. This demo uses the loopback API and Prometheus, authenticated Grafana and the provisioned Prometheus datasource exclusively. The security record lists installed and fixed versions, exposure by component and the exact scan IDs. [Stage 4 security review](STAGE4-SECURITY.md)

- [Python suite](evidence/stage4/python-tests.txt)
- [Dependency integrity check](evidence/stage4/pip-check.txt)
- [Compose validation and promtool results](evidence/stage4/promtool.txt)
- [Bounded traffic and Prometheus queries](evidence/stage4/drill.txt)
- [Live API outage and recovery](evidence/stage4/availability.txt)
- [Image scan](evidence/stage4/image-scan.txt)
- [Grafana panel verification](evidence/stage4/grafana.txt) and [browser capture](images/stage4-grafana.png)
- [Compose service status and published ports](evidence/stage4/compose-status.txt)
