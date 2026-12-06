"""Capture checked, in-process FastAPI TestClient exchanges for Stage 3."""

import json
import time

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.inference.backend import MockBackend


JOBS = "/api/v1/inference/jobs"
INVENTORY = "/api/v1/inventory"
RESERVATIONS = "/api/v1/reservations"
PAYLOAD = {
    "model_name": "demo-model",
    "prompt": "Synthetic evidence prompt",
    "team": "team-a",
    "required_gpu_memory_gb": 24,
    "idempotency_key": "stage3-demo",
}


def capture():
    exchanges = []

    def exchange(client, method, path, expected, *, team="team-a", payload=None):
        response = client.request(method, path, headers={"X-Team": team}, json=payload)
        assert response.status_code == expected, (method, path, response.text)
        body = response.json() if response.content else None
        exchanges.append({
            "request": {"method": method, "path": path, "team": team, "json": payload},
            "response": {
                "status": response.status_code,
                "headers": {
                    name: response.headers[name]
                    for name in ("location", "x-correlation-id")
                    if name in response.headers
                },
                "json": body,
            },
        })
        return response

    with TestClient(create_app(inference_backend=MockBackend(delay_seconds=0.02))) as client:
        initial = exchange(client, "GET", INVENTORY, 200).json()
        accepted = exchange(client, "POST", JOBS, 202, payload=PAYLOAD)
        job = accepted.json()
        path = accepted.headers["Location"]
        assert path == f"{JOBS}/{job['job_id']}"
        assert accepted.headers["X-Correlation-ID"] == job["job_id"]
        assert job["state"] == "queued"
        replay = exchange(client, "POST", JOBS, 200, payload=PAYLOAD).json()
        assert replay["job_id"] == job["job_id"]
        exchange(client, "POST", JOBS, 409, payload=PAYLOAD | {"prompt": "Changed prompt"})
        exchange(client, "GET", path, 404, team="team-b")
        assert exchange(client, "GET", JOBS, 200, team="team-b").json() == []
        exchange(client, "POST", JOBS, 422, payload=PAYLOAD | {"prompt": ""})

        deadline = time.monotonic() + 4
        while True:
            completed = exchange(client, "GET", path, 200).json()
            if completed["state"] == "succeeded":
                break
            assert completed["state"] in {"queued", "running"} and time.monotonic() < deadline
            time.sleep(0.02)
        assert completed["attempts"] == 1
        assert completed["result"]["source"] == "synthetic_mock"
        assert completed["simulated_gpu"]["node"] == "gpu-sim-02"
        assert exchange(client, "GET", JOBS, 200).json() == [completed]

        reservation = exchange(client, "POST", RESERVATIONS, 201, payload={
            "model_name": "manual", "team": "team-a", "required_gpu_memory_gb": 24,
            "priority": 0, "gpu_count": 1,
        }).json()
        queued = exchange(client, "POST", JOBS, 202, payload=PAYLOAD | {
            "idempotency_key": "cancel-demo",
        })
        cancelled = exchange(client, "DELETE", queued.headers["Location"], 200).json()
        assert (cancelled["state"], cancelled["attempts"]) == ("cancelled", 0)
        exchange(client, "DELETE", f"{RESERVATIONS}/{reservation['reservation_id']}", 204)
        assert exchange(client, "GET", INVENTORY, 200).json() == initial
    return exchanges


if __name__ == "__main__":
    print(json.dumps(capture(), indent=2))
