# GPU-Aware Infrastructure & LLM Inference Orchestration

Stage 1 is a local FastAPI scheduler for simulated LLM inference workloads. It selects the smallest available simulated GPU that meets the request, reserves the entire simulated device, and returns it to the available inventory on release.

## Run locally

From this directory, using Python 3.14.4:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m uvicorn orchestrator.api:app --host 127.0.0.1 --port 8000
```

Use one Uvicorn worker because state belongs to the running process and resets on restart. API documentation is available at http://127.0.0.1:8000/docs while the server is running.

See [Stage 1](docs/STAGE1.md) for the simulated inventory, API contract, and curl examples.

## Stage 1 Evidence and Verification

On Python 3.14.4, all 10 automated tests passed and the dependency integrity check found no broken requirements. The focused concurrency test passed with one active reservation after eight threads competed for the same eligible simulated GPU.

| Evidence | Result |
| --- | --- |
| [Unit tests and dependency check](docs/evidence/stage1/checks.txt) | 10 tests passed and dependency check exited 0 |
| [FastAPI TestClient exchanges](docs/evidence/stage1/testclient.json) | 12 requests covering inventory, planning, reservation, replay, release, and insufficient capacity |
| [Concurrency test](docs/evidence/stage1/concurrency.txt) | One successful reservation on the only eligible simulated device |
| [WSL Ubuntu host HTTP smoke test](docs/evidence/stage1/host-http-smoke.txt) | **PASS**. `GET /healthz` returned `{"status":"ok"}`. `GET /api/v1/inventory` returned simulated nodes `gpu-sim-01` (16 GB available), `gpu-sim-02` (24 GB available), and `gpu-sim-03` (48 GB occupied). |
| [Earlier sandbox smoke attempt](docs/evidence/stage1/live-smoke.txt) | The sandbox denied the loopback bind before any HTTP request ran. |

This captured request asks for 12 GB of simulated GPU capacity. The response excerpt shows the selected device. The full response also records why the occupied device was excluded.

```http
POST /api/v1/placements/plan
Content-Type: application/json

{"model_name":"example-model","required_gpu_memory_gb":12,"gpu_count":1,"team":"inference","priority":10,"workload_id":null}
```

```json
{"selected":{"node":"gpu-sim-01","gpu_id":"gpu-0","memory_gb":16}}
```

Posting the same workload with a `workload_id` to `/api/v1/reservations` returns `201` on creation and `200` with the same reservation on replay. A request for 32 GB of simulated capacity returns `409` with `detail.code` set to `no_capacity`.

All GPU values are simulation fixtures. Stage 1 supports one whole simulated GPU per request, keeps state in a single process, and loses reservations on restart. The automated HTTP checks ran in process through FastAPI TestClient. The host smoke test exercised health and inventory over localhost HTTP. See the [reproduction commands and localhost smoke steps](docs/STAGE1.md#reproduce-the-evidence).
