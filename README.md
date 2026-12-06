# GPU-Aware Infra structure & LLM Inference Orchestration

A CPU-only engineering lab that makes GPU placement, inference backpressure, workload isolation, and failure recovery observable on a single machine.

![Python 3.14](https://img.shields.io/badge/Python-3.14-306998?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-007F73?style=flat-square)
![Kubernetes](https://img.shields.io/badge/Kubernetes-Kind-326CE5?style=flat-square)
![Prometheus and Grafana](https://img.shields.io/badge/Prometheus%20%2B%20Grafana-Observability-A64219?style=flat-square)
[![PR 4: 7 checks passed](https://img.shields.io/badge/PR%20%234-7%20checks%20passed-237A40?style=flat-square)](https://github.com/yugandhar99/gpu-llm-orchestrator/pull/4/checks)

[Workflow](#inference-workflow) · [Architecture](#architecture) · [Dashboard](#grafana-dashboard) · [Verification](#verification) · [Quick start](#run-locally) · [Scope and security](#scope-and-security)

## The engineering problem

A scheduler needs to know whether a job can fit, whether a device is currently available, and how long the request can wait. Accepting work without those constraints makes overload harder to diagnose. Leaking a reservation after a timeout can strand capacity even after traffic subsides.

FastAPI validates requests against simulated GPU inventory. A bounded queue absorbs short bursts, and a dispatcher acquires exclusive leases before invoking deterministic mock inference. Prometheus and Grafana show whether work is queueing, failing, or recovering. A separate Kubernetes planning endpoint produces tenant-scoped manifests, and a local Kind verifier exercises the isolation controls with real CPU Pods.

## Inference workflow

![Conceptual workflow animation highlighting an inference request, simulated GPU capacity check, bounded job queue, mock inference, and Prometheus and Grafana monitoring](docs/images/inference-workflow.gif)

*Conceptual animation illustrating the request path and its monitoring signals.*

**Inference request → Simulated GPU capacity check → Bounded queue → Mock inference → Prometheus and Grafana**

A request that can fit enters the queue if there is room. When a worker and an eligible simulated device are available, the dispatcher claims the device, runs inference, and records the outcome. Prometheus scrapes the API throughout the job lifecycle, and Grafana queries those metrics.

## Architecture

```mermaid
flowchart TB
    Client["Inference client"] --> API

    subgraph Runtime["Local FastAPI process"]
        API["FastAPI"]
        API --> Admission["Capacity validation and admission"]
        Admission --> Queue["Bounded in-memory queue"]
        Queue --> Dispatcher["Dispatcher and deadline handling"]
        Dispatcher <-->|"Claim and release"| Scheduler["Best-fit scheduler and simulated GPU leases"]
        Dispatcher <-->|"Execute and return outcome"| Backend["Deterministic mock inference"]
        Dispatcher --> State["In-memory job state"]
        API -->|"Read status"| State
        API --> Metrics["Metrics endpoint"]
        API -->|"Separate planning endpoint"| Plans["Namespace, quota, RBAC and CPU Pod manifests"]
    end

    Prometheus["Prometheus"] -->|"Scrape every 2 s"| Metrics
    Prometheus --> Alerts["Four local alert rules"]
    Grafana["Grafana"] -->|"Query"| Prometheus
    Plans -.->|"Rendered manifests"| Verifier["Stage 2 lab verifier"]
    Verifier -->|"Apply and verify isolation"| Kind["Local Kind cluster with CPU Pods"]
```

### Engineering decisions

- **Best-fit placement and exclusive reservations.** The scheduler chooses the smallest eligible free simulated device. Atomic reservation prevents double booking under contention, and terminal cleanup returns capacity to the pool.
- **Bounded admission and recovery.** A full queue returns `503 queue_full`. One deadline covers queueing and execution. By default, a transient backend error can retry once on the same reservation. Team-scoped idempotency lets clients replay submissions without duplicating jobs.
- **Workload isolation.** The separate planner renders namespaces, quotas, limits, and least-privilege RBAC. The Kind lab checks allowed same-namespace reads and denied cross-team reads, privilege changes, and admission violations.
- **Operational signals and scoped CI.** Queue depth, rejections, latency, outcomes, and lease metrics expose contention and recovery. Read-only GitHub workflows exercise policy checks, smoke-test the hardened API container, and gate the application on dependency, image, and secret scans. A separate inventory reports findings in monitoring images.

## Grafana dashboard

![Original local Grafana dashboard showing throughput, p95 orchestration latency, queued and running jobs, outcomes and rejections, simulated GPU capacity, and worker recommendations](docs/images/stage4-grafana.png)

*Original capture from the Stage 4 local traffic drill. The six panels show measured orchestration behavior against a mock backend and simulated GPU inventory. The worker recommendation is advisory.* [Recorded panel results](docs/evidence/stage4/grafana.txt)

## Verification

| Stage | Recorded result |
| --- | --- |
| [1 · Placement](docs/STAGE1.md) | Eight competing threads produced one reservation on the only eligible simulated GPU. [Concurrency log](docs/evidence/stage1/concurrency.txt) · [HTTP smoke](docs/evidence/stage1/host-http-smoke.txt) |
| [2 · Kubernetes isolation](docs/STAGE2.md) | Two CPU Pods ran in separate Kind namespaces with limits of 250m CPU and 32 MiB memory each. The verifier confirmed scoped reads and denied cross-team access, Secret reads, Role creation, and policy violations. [Live Kind log](docs/evidence/stage2/live.txt) |
| [3 · Inference reliability](docs/STAGE3.md) | Concurrent idempotency, exclusive leases, cancellation, retry, deadline enforcement, and capacity recovery were exercised. [Concurrency log](docs/evidence/stage3/concurrency.txt) · [Failure and recovery](docs/evidence/stage3/failure.txt) |
| [4 · Observability](docs/STAGE4.md) | **Four live alert scenarios** covered scrape outage, backlog pressure, elevated failures, and simulated capacity saturation. **Six Grafana panels** rendered. [Traffic drill](docs/evidence/stage4/drill.txt) · [Scrape outage](docs/evidence/stage4/availability.txt) · [Panel results](docs/evidence/stage4/grafana.txt) |
| [5 · DevSecOps](docs/STAGE5.md) | **35 Python tests passed** in the recorded local run. The hardened API passed its container smoke test and the application security gate. [Test log](docs/evidence/stage5/checks.txt) · [API smoke](docs/evidence/stage5/api-smoke.txt) · [Application scan](docs/evidence/stage5/application-scan.tsv) |

**GitHub Actions.** All seven hosted checks passed on the final revision of PR #4. Six ran in Stage 5 CI and one ran in the observability inventory. All five stages merged into `main` at `07bcccc9928d824b08db92eb48aad0d18fc85a74`. Post-merge checks on `main` were outside this verification. [PR #4](https://github.com/yugandhar99/gpu-llm-orchestrator/pull/4) · [All seven checks](https://github.com/yugandhar99/gpu-llm-orchestrator/pull/4/checks) · [Stage 5 CI run](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222361) · [Observability inventory run](https://github.com/yugandhar99/gpu-llm-orchestrator/actions/runs/47612222327)

## Run locally

From the repository root, use Python 3.14 to run the tests and start the standalone API on loopback.

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m uvicorn orchestrator.api:app --host 127.0.0.1 --port 8000
```

In another terminal, check health and submit a sample job.

```bash
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS -i http://127.0.0.1:8000/api/v1/inference/jobs \
  -H 'X-Team: team-a' -H 'Content-Type: application/json' \
  -d '{"model_name":"demo-model","prompt":"Synthetic example","team":"team-a","required_gpu_memory_gb":12,"idempotency_key":"demo-01"}'
```

Poll the returned `Location` with the same `X-Team` header. Swagger UI is available at `http://127.0.0.1:8000/docs`. [Job API and recovery guide](docs/STAGE3.md)

### Run the monitoring demo

With Docker Compose, start the separate loopback stack and generate bounded traffic.

```bash
deploy/stage4/demo.sh start
deploy/stage4/demo.sh traffic
```

Open Grafana at `http://127.0.0.1:13184` using the generated private login. Prometheus is at `http://127.0.0.1:19194` and the demo API is at `http://127.0.0.1:18184`. Run `deploy/stage4/demo.sh stop` when finished. [Setup and alert runbooks](docs/STAGE4.md)

## Scope and security

- **Localhost-only portfolio prototype.** GPU capacity, device reservations, and inference output are simulated. The live Kubernetes isolation checks used real CPU Pods in Kind. The dashboard measures local orchestration latency.
- **Process-local state and demo identity.** Jobs and reservations reset on restart. The caller supplies `X-Team`, which scopes the demo API and does not authenticate callers. Prometheus has no login. Keep all endpoints on loopback and retain Grafana’s private login.
- **PASS WITH LIMITATIONS.** The recorded inventory has **16 Grafana and 2 Prometheus HIGH findings**. The hosted inventory check verifies scan completion and reports findings. The audit applies to the local demo. [Security review](docs/STAGE5-SECURITY.md) · [Final audit](docs/FINAL_AUDIT.md)
