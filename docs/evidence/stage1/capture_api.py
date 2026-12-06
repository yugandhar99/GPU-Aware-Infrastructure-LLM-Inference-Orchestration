"""Capture Stage 1 TestClient responses using the existing test fixture."""

import asyncio
import json
import warnings

from orchestrator.api import create_app
from orchestrator.models import Workload
from tests.test_stage1 import REQUEST

# The pinned Starlette release deprecates HTTPX-backed TestClient.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="Using .*httpx.* with .*starlette.testclient.* is deprecated")
    from fastapi.testclient import TestClient


def polling_loop():
    # Periodic wakes keep cross-thread TestClient callbacks moving in the sandbox.
    loop = asyncio.new_event_loop()

    def wake():
        loop.call_later(0.05, wake)

    loop.call_soon(wake)
    return loop


def capture():
    records = []
    inventory = "/api/v1/inventory"
    plan = "/api/v1/placements/plan"
    reservations = "/api/v1/reservations"

    def request(method, path, expected_status, **fields):
        payload = Workload.model_validate(REQUEST | fields).model_dump() if method == "POST" else None
        response = client.request(method, path, json=payload)
        body = response.json() if response.content else None
        records.append({
            "method": method,
            "path": path,
            "request_json": payload,
            "status": response.status_code,
            "response_json": body,
        })
        assert response.status_code == expected_status, records[-1]
        return body

    with TestClient(create_app(), backend_options={"loop_factory": polling_loop}) as client:
        initial = request("GET", inventory, 200)
        assert initial["source"] == "simulated"
        assert request("POST", plan, 200)["selected"]["node"] == "gpu-sim-01"
        assert request("POST", plan, 200, required_gpu_memory_gb=24)["selected"]["node"] == "gpu-sim-02"
        created = request("POST", reservations, 201, workload_id="evidence-01")
        assert request("POST", reservations, 200, workload_id="evidence-01") == created
        assert request("GET", reservations, 200) == [created]
        assert request("GET", inventory, 200)["gpus"][0]["status"] == "reserved"
        assert request("DELETE", f"{reservations}/{created['reservation_id']}", 204) is None
        assert request("GET", inventory, 200) == initial
        assert request("GET", reservations, 200) == []
        rejected = request("POST", plan, 200, required_gpu_memory_gb=32)
        assert rejected["selected"] is None
        assert [item["reason"] for item in rejected["rejections"]] == [
            "insufficient_memory", "insufficient_memory", "occupied",
        ]
        conflict = request("POST", reservations, 409, required_gpu_memory_gb=32)
        assert conflict["detail"] == {"code": "no_capacity", "placement": rejected}

    return {
        "command": ".venv/bin/python -m docs.evidence.stage1.capture_api",
        "client": "fastapi.testclient.TestClient",
        "gpu_data": "simulated example capacities and workload requirements",
        "result": "PASS",
        "exit_code": 0,
        "exchanges": records,
    }


if __name__ == "__main__":
    print(json.dumps(capture(), indent=2))
