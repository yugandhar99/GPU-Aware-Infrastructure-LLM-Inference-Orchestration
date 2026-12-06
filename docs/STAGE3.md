# Stage 3 inference orchestration

Stage 3 adds a local FastAPI job API backed by a deterministic synthetic backend and the Stage 1 simulated scheduler. Start the app using the [local setup commands](../README.md#run-locally). The dispatcher runs through the ASGI lifespan.

## HTTP API

All inference routes require `X-Team`. Team IDs contain 1–63 lowercase ASCII letters, digits, underscores or hyphens and begin with a letter or digit.

| Method and path | Behavior |
| --- | --- |
| `POST /api/v1/inference/jobs` | Accepts a job with `202` or returns its current status on an identical idempotent replay with `200`. Both return `Location` and `X-Correlation-ID`. |
| `GET /api/v1/inference/jobs` | Lists the caller team's jobs in submission order. `limit` defaults to 20 and accepts 1–100. `offset` defaults to 0 and accepts 0–10,000. |
| `GET /api/v1/inference/jobs/{job_id}` | Returns a job's state, attempt count, simulated placement when assigned, and result or error when available. Unknown and other-team jobs return `404`. |
| `DELETE /api/v1/inference/jobs/{job_id}` | Cancels a queued job and returns `200`. Repeating an already cancelled job's deletion returns the same status. Running and other terminal states return `409`. Unknown and other-team jobs return `404`. |

```bash
curl -fsS -i http://127.0.0.1:8000/api/v1/inference/jobs \
  -H 'X-Team: team-a' -H 'Content-Type: application/json' \
  -d '{"model_name":"demo-model","prompt":"Synthetic example","team":"team-a","required_gpu_memory_gb":12,"idempotency_key":"demo-01"}'
```

Poll the returned `Location` with the same `X-Team`. Model and optional idempotency key are trimmed strings of 1–128 characters. A prompt must contain a non-whitespace character and can contain up to 4,096 characters. Required memory is a positive integer in GB. `timeout_ms` is an integer from 1 to 30,000 with a 5,000 ms default. Unknown fields return `422`, as do invalid inputs. Validation responses omit submitted values. A body team that differs from the header returns `403`.

The optional idempotency key is scoped to the team. Reusing it with the same validated request returns the same job even after terminal completion or when admission is full. Changing the request with the same key returns `409 idempotency_conflict`. The service keeps a request digest for replay comparisons and drops the prompt from its job record at completion. Job responses omit prompts and idempotency keys.

## Scheduling and recovery

- The default backlog holds 32 pending jobs, and at most two backend jobs run concurrently. Jobs share the queue across teams. Admission returns `503 queue_full` when the backlog is full.
- The dispatcher takes jobs in FIFO order. A head job that is waiting for a suitable device can delay jobs behind it. Queued jobs retain their deadlines even when blocked.
- Each running job reserves one whole simulated GPU through the shared Stage 1 scheduler. Requests that could never fit on a usable simulated device return `409 no_eligible_gpu`. Existing manual reservations affect inference placement, and releasing one wakes the dispatcher. Stage 1 inventory shows device occupancy and reservation IDs. Inference-owned reservations are omitted from the manual reservation list and protected from deletion through the manual API.
- A job starts `queued`, becomes `running` upon reservation, and becomes `succeeded`, `failed`, `timed_out`, or `cancelled`. Queue wait, execution, and retries share one deadline from admission. If it expires before dispatch, the job times out with zero attempts.
- By default, only a transient backend error is eligible for one immediate retry on the existing reservation. Exhaustion yields `retries_exhausted`. A permanent error yields `backend_failure`, and a deadline yields `deadline_exceeded`.
- Terminal execution releases the reservation before publishing the terminal status. Graceful shutdown cancels queued and running jobs and releases their inference reservations. The backend is expected to cooperate with asyncio cancellation.

The default mock returns a short SHA-256-derived synthetic result from the model name and prompt. Identical inputs produce identical results. Fault injection and custom limits are configured when constructing the app in Python. The default job store retains up to 1,024 jobs, including terminal statuses and keys. Once full, it returns `503 job_store_full` for new admissions until process restart.

## Verification and limits

Stage 3 was verified in process with FastAPI TestClient. All state lives in one process and resets on restart. `X-Team` provides demo scoping through a caller-supplied header. Deployment with identity enforcement, streaming, durable jobs, physical GPU execution and live Kubernetes integration are outside Stage 3. HTTP cancellation applies to queued jobs.

From the repository root with the pinned dependencies installed:

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip --no-cache-dir check
.venv/bin/python -m docs.evidence.stage3.capture_api
git diff --check
```

The [TestClient transcript](evidence/stage3/testclient.json) records checked HTTP exchanges. Poll counts and UUIDs can vary between runs. The [concurrency transcript](evidence/stage3/concurrency.txt) covers concurrent replay, simulated GPU contention, simultaneous execution and admission limits. The [failure transcript](evidence/stage3/failure.txt) covers backend faults, retries, deadline expiry, shutdown cleanup and recovery. The [checks transcript](evidence/stage3/checks.txt) records the full suite and dependency check.
