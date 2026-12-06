# GPU-Aware LLM Inference Orchestrator

A CPU-only platform engineering lab for scheduling inference under constrained GPU capacity. It demonstrates the control-plane decisions around placement, queue admission, tenant isolation, and operational recovery using simulated GPU inventory and deterministic synthetic inference.

## Architecture

```mermaid
flowchart LR
    Client[Inference client] --> API[FastAPI job API]
    API --> Admission[Capacity validation and bounded admission]
    Admission --> Queue[In-memory queue]
    Queue --> Dispatcher[Dispatcher and deadline handling]
    Dispatcher <--> Scheduler[Best-fit scheduler and simulated GPU leases]
    Dispatcher --> Backend[Deterministic mock backend]
    Backend --> Dispatcher
    Dispatcher --> State[Job outcome and reservation release]
    State --> API
    API --> Metrics[Prometheus metrics endpoint]
    Prometheus -->|scrape every 2 seconds| Metrics
    Prometheus --> Alerts[Four alert rules]
    Grafana -->|query| Prometheus
    API -->|separate planning endpoint| Plans[Namespace, quota, RBAC and CPU Pod manifests]
    Verifier[Stage 2 lab verifier] -->|applies rendered manifests| Kind[Dedicated local Kind cluster]
    Plans -.-> Verifier
```

A job declares its memory requirement. The service checks feasibility against simulated inventory and admits it into a bounded queue. The dispatcher reserves the smallest eligible free device when a worker can run the job. A single deadline covers queueing and execution. Terminal completion releases the reservation and records the outcome. Prometheus scrapes FastAPI metrics, and Grafana visualizes queue pressure, latency, outcomes, and simulated capacity. The separate Kubernetes planner renders CPU demo manifests, and the Stage 2 verifier applies them in Kind.

## Verification

| Stage | Implemented and verified | Evidence |
| --- | --- | --- |
| 1 · Placement | 10 Python tests. Eight competing threads produced one reservation on the only eligible simulated GPU. Local HTTP returned health and inventory. | [Guide](docs/STAGE1.md) · [Concurrency](docs/evidence/stage1/concurrency.txt) · [HTTP](docs/evidence/stage1/host-http-smoke.txt) |
| 2 · Kubernetes isolation | 19 cumulative tests. Two CPU Pods ran in separate Kind namespaces at 250m CPU and 32 MiB memory. Own-namespace reads succeeded. Cross-team reads, Secret reads, Role creation, and Pod Security, LimitRange, and quota violations were denied. | [Guide](docs/STAGE2.md) · [Live Kind results](docs/evidence/stage2/live.txt) |
| 3 · Inference reliability | 30 cumulative tests. Verified concurrent idempotency, exclusive leases, bounded admission, simultaneous jobs on distinct simulated devices, cancellation, retry, deadlines, shutdown, and capacity recovery. | [Guide](docs/STAGE3.md) · [Concurrency](docs/evidence/stage3/concurrency.txt) · [Failure and recovery](docs/evidence/stage3/failure.txt) |
| 4 · Observability | 35 cumulative tests. Four live alert drills and six rendered Grafana panels. The burst admitted nine jobs and rejected five, four short-deadline jobs timed out, and the recovery job succeeded. | [Guide](docs/STAGE4.md) · [Traffic drill](docs/evidence/stage4/drill.txt) · [Scrape outage](docs/evidence/stage4/availability.txt) · [Six panel results](docs/evidence/stage4/grafana.txt) |
| 5 · DevSecOps | Seven GitHub Actions jobs defined. Local test, policy, Prometheus, container and security evidence is recorded. **CI NOT YET VERIFIED** on GitHub. | [Guide](docs/STAGE5.md) · [Security inventory](docs/STAGE5-SECURITY.md) · [Final local audit](docs/FINAL_AUDIT.md) |

![Original Grafana capture with six panels showing throughput, P95 orchestration latency, queued and running jobs, outcomes and rejections, simulated GPU capacity, and worker recommendations](docs/images/stage4-grafana.png)

## Run locally

Use Python 3.14 for the API and tests.

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m uvicorn orchestrator.api:app --host 127.0.0.1 --port 8000
```

The standalone API exposes Swagger UI at `http://127.0.0.1:8000/docs`. With Docker Compose, start the separate observability stack and run the bounded traffic drill.

```bash
deploy/stage4/demo.sh start
deploy/stage4/demo.sh traffic
deploy/stage4/demo.sh stop
```

While the stack runs, Grafana listens on `127.0.0.1:13184`, Prometheus on `127.0.0.1:19194`, and the demo API on `127.0.0.1:18184`. The demo generates a private Grafana login. [Demo setup and alert runbooks](docs/STAGE4.md)

## Scope and security

The FastAPI process holds job and reservation state in memory. GPU memory and device reservations are simulated, and the backend emits synthetic output. Grafana latency measures local orchestration, and the worker recommendation is advisory. The dedicated Kind lab is optional for reproducing Stage 2, and hardware validation would require real GPU infrastructure outside this project’s verification scope.

`X-Team` is caller-supplied scoping and does not authenticate callers. Prometheus has no login. Keep all three services on loopback and retain the private Grafana login. The observability images carry documented residual findings under the local-demo boundary. [Stage 5 security review](docs/STAGE5-SECURITY.md)
