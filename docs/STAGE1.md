# Stage 1 scheduler

The inventory is example simulation data. The scheduler uses the simulated capacity to check whether a workload fits. Each reservation consumes the whole device, including any unused capacity.

| Simulated node | Simulated GPU | Simulated capacity | Initial state |
| --- | --- | ---: | --- |
| `gpu-sim-01` | `gpu-0` | 16 GB | Available |
| `gpu-sim-02` | `gpu-0` | 24 GB | Available |
| `gpu-sim-03` | `gpu-0` | 48 GB | Occupied |

Whole-device allocation follows the ordinary Kubernetes device-plugin model of integer, exclusive devices. The memory threshold is a scheduler-side filter. Arbitrary fractional GPU memory scheduling, VRAM isolation, GPU sharing, and MIG are outside Stage 1. [Kubernetes device-plugin documentation](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/)

## Placement and reservations

With a fresh inventory, a 12 GB simulated workload fits both available devices and selects the 16 GB simulated device on `gpu-sim-01`. A 24 GB simulated workload selects `gpu-sim-02` because the 16 GB simulated device is too small. The simulated 48 GB device on `gpu-sim-03` is occupied, so it is excluded even when its capacity would suffice. A 32 GB simulated workload therefore has no placement in the sample inventory.

Devices are ordered by ascending memory capacity, then by node name and GPU ID in lexicographic order. The first available device with sufficient capacity wins. Each ineligible device reports one reason. Availability takes precedence, yielding `occupied` or `reserved`, and a free device below the memory threshold yields `insufficient_memory`. Other eligible devices remain candidates for future workloads.

Planning reads a snapshot and holds no simulated device after it returns. Reservation rechecks the current inventory and allocates under a process-local lock, so a concurrent request can change which simulated GPU a later reservation gets. Releasing a reservation restores that simulated GPU's availability. The initially occupied simulated GPU stays occupied throughout.

Requests require a nonblank `model_name` and `team`, a positive integer `required_gpu_memory_gb`, `gpu_count` equal to 1, and a nonnegative integer `priority`. Priority is stored as metadata. Stage 1 processes requests as they arrive without queuing or preemption. An optional nonblank `workload_id` makes reservation retries idempotent while the reservation is active. An identical normalized request with the same team and workload ID returns the existing reservation. A changed request using that key returns a conflict. Release frees the key for reuse. Requests without an ID are independent.

## HTTP API

| Method and path | Result |
| --- | --- |
| `GET /healthz` | `200` with service status |
| `GET /api/v1/inventory` | `200` with simulated GPU states and active reservation IDs |
| `POST /api/v1/placements/plan` | `200` with the selected simulated GPU or `null`, plus rejected devices and reasons |
| `POST /api/v1/reservations` | `201` for a new reservation, `200` for a replay, or `409` for insufficient capacity or an identifier conflict |
| `GET /api/v1/reservations` | `200` with active reservations |
| `DELETE /api/v1/reservations/{reservation_id}` | `204` on release or `404` for an unknown or already-released UUID |

Invalid requests return `422` with field-level details. A capacity conflict includes the same placement details as the plan endpoint.

## Reproduce the evidence

From the project root, use the Python 3.14.4 virtual environment with the pinned dependencies installed.

```bash
.venv/bin/python --version
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip --no-cache-dir check
.venv/bin/python -m unittest discover -s tests -v -k test_concurrent_requests_cannot_double_book
.venv/bin/python -m docs.evidence.stage1.capture_api
```

The [capture script](evidence/stage1/capture_api.py) drives a fresh app through FastAPI TestClient with payloads validated by the application's `Workload` model and based on the existing test fixture. It checks HTTP statuses, replay identity, release, and capacity rejections before emitting JSON. Reservation UUIDs and test durations vary between runs. The subprocess logs and TestClient transcript are linked in the [README evidence section](../README.md#stage-1-evidence-and-verification).

## Local smoke test

The WSL Ubuntu host HTTP smoke test **passed** over localhost. `GET /healthz` returned `{"status":"ok"}` and `GET /api/v1/inventory` returned the three simulated devices and their capacities and states shown above. [Host HTTP smoke evidence](evidence/stage1/host-http-smoke.txt)

The earlier sandbox attempt ended when the loopback bind was denied. [Sandbox smoke transcript](evidence/stage1/live-smoke.txt)

To reproduce the host smoke test, start Uvicorn from the project root.

```bash
.venv/bin/python -m uvicorn orchestrator.api:app --host 127.0.0.1 --port 8000
```

Check health from a second host terminal with `curl --noproxy "*" -fsS http://127.0.0.1:8000/healthz`. A successful check returns `{"status":"ok"}`.

To exercise placement and reservations as well, run the following in a second terminal against a fresh server. The plan and reservation should select the simulated device on `gpu-sim-01`. The first reservation reply contains the UUID used by the release call.

```bash
base=http://127.0.0.1:8000
workload='{"model_name":"example-model","required_gpu_memory_gb":12,"gpu_count":1,"team":"inference","priority":10,"workload_id":"smoke-01"}'

curl -fsS "$base/healthz"
curl -fsS "$base/api/v1/inventory"
curl -fsS -H 'Content-Type: application/json' -d "$workload" "$base/api/v1/placements/plan"

reservation=$(curl -fsS -H 'Content-Type: application/json' -d "$workload" "$base/api/v1/reservations")
reservation_id=$(printf '%s' "$reservation" | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["reservation_id"])')
curl -fsS "$base/api/v1/reservations"
curl -fsS -X DELETE "$base/api/v1/reservations/$reservation_id"
curl -fsS "$base/api/v1/inventory"
```

The test suite exercises HTTP routes in process through ASGI and checks contention with eight threads competing for a single eligible simulated GPU.
