import asyncio
import json
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.inference.backend import MockBackend
from orchestrator.inference.models import InferenceLimits


JOBS = "/api/v1/inference/jobs"
RESERVATIONS = "/api/v1/reservations"
INVENTORY = "/api/v1/inventory"
TEAM = {"X-Team": "team-a"}
OTHER = {"X-Team": "team-b"}
PAYLOAD = {
    "model_name": "demo-model", "prompt": "a synthetic prompt",
    "team": "team-a", "required_gpu_memory_gb": 12,
}


class GatedBackend:
    def __init__(self):
        self.release = asyncio.Event()
        self.running = 0
        self.peak = 0

    async def infer(self, request, attempt):
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await self.release.wait()
            return await MockBackend(delay_seconds=0).infer(request, attempt)
        finally:
            self.running -= 1


class StageThreeTests(unittest.TestCase):
    def setUp(self):
        self.start_app()

    def start_app(self, **options):
        self.app = create_app(**options)
        self.client = self.enterContext(TestClient(self.app, headers=TEAM))

    def submit(self, **changes):
        return self.client.post(JOBS, json=PAYLOAD | changes)

    def accepted(self, **changes):
        response = self.submit(**changes)
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["state"], "queued")
        return response.headers["Location"]

    def wait_for(self, path, state):
        deadline = time.monotonic() + 4
        while True:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            job = response.json()
            if job["state"] == state:
                return job
            if job["state"] not in {"queued", "running"} or time.monotonic() >= deadline:
                self.fail(f"Expected {state}, got {job}")
            time.sleep(0.005)

    def assert_inventory_free(self):
        self.assertEqual(
            [gpu["status"] for gpu in self.client.get(INVENTORY).json()["gpus"]],
            ["available", "available", "occupied"],
        )

    def reserve_24gb(self):
        response = self.client.post(RESERVATIONS, json={
            "model_name": "manual", "team": "inference", "required_gpu_memory_gb": 24,
            "priority": 0, "gpu_count": 1,
        })
        self.assertEqual(response.status_code, 201)
        return f"{RESERVATIONS}/{response.json()['reservation_id']}"

    def test_mock_is_deterministic_and_output_is_synthetic(self):
        first = self.submit()
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.headers["X-Correlation-ID"], first.json()["job_id"])
        self.assertEqual(first.headers["Location"], f"{JOBS}/{first.json()['job_id']}")
        done = self.wait_for(first.headers["Location"], "succeeded")
        again = self.wait_for(self.accepted(), "succeeded")
        different = self.wait_for(self.accepted(prompt="different"), "succeeded")
        self.assertEqual(done["result"], again["result"])
        self.assertNotEqual(done["result"], different["result"])
        self.assertEqual(done["result"]["source"], "synthetic_mock")
        self.assertEqual(done["simulated_gpu"]["node"], "gpu-sim-01")
        self.assertEqual(done["attempts"], 1)
        self.assertNotIn("prompt", done)
        self.assertNotIn(PAYLOAD["prompt"], json.dumps(done))
        self.assert_inventory_free()

    def test_team_scope_and_pagination(self):
        first, second = self.accepted(), self.accepted()
        other = self.client.post(JOBS, headers=OTHER, json=PAYLOAD | {"team": "team-b"})
        self.assertEqual(other.status_code, 202)
        self.assertEqual(self.client.post(JOBS, headers=OTHER, json=PAYLOAD).status_code, 403)
        self.assertEqual(self.client.get(first, headers=OTHER).status_code, 404)
        self.assertEqual(self.client.delete(first, headers=OTHER).status_code, 404)
        self.assertEqual(self.client.get(other.headers["Location"]).status_code, 404)
        self.assertEqual(
            [f"{JOBS}/{job['job_id']}" for job in self.client.get(JOBS, params={
                "limit": 1, "offset": 1,
            }).json()], [second],
        )
        self.assertEqual(len(self.client.get(JOBS, headers=OTHER).json()), 1)

    def test_validation_and_impossible_capacity(self):
        for changes in (
            {"prompt": "  "}, {"prompt": "x" * 4097}, {"prompt": 123}, {"model_name": ""},
            {"team": "bad team"}, {"idempotency_key": " "}, {"timeout_ms": 0},
            {"timeout_ms": 30001}, {"required_gpu_memory_gb": "12"},
            {"required_gpu_memory_gb": True}, {"fault": "failure"},
        ):
            with self.subTest(changes=list(changes)):
                response = self.submit(**changes)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(PAYLOAD["prompt"], response.text)
                self.assertNotIn("input", response.json()["detail"][0])
        self.assertEqual(self.client.get(JOBS, headers={"X-Team": ""}).status_code, 422)
        with TestClient(create_app()) as anonymous:
            self.assertEqual(anonymous.get(JOBS).status_code, 422)
        self.assertEqual(self.client.get(f"{JOBS}/invalid").status_code, 422)
        self.assertEqual(self.client.get(JOBS, params={"limit": 101}).status_code, 422)
        response = self.submit(required_gpu_memory_gb=32)
        self.assertEqual((response.status_code, response.json()["detail"]["code"]),
                         (409, "no_eligible_gpu"))

    def test_concurrent_idempotency_and_team_scoped_keys(self):
        barrier = Barrier(8)

        def submit():
            barrier.wait(timeout=4)
            return self.submit(idempotency_key="same")

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: submit(), range(8)))
        self.assertEqual(sorted(r.status_code for r in responses), [200] * 7 + [202])
        self.assertEqual(len({r.json()["job_id"] for r in responses}), 1)
        self.assertEqual(self.submit(idempotency_key="same", prompt="changed").status_code, 409)
        other = self.client.post(JOBS, headers=OTHER, json=PAYLOAD | {
            "team": "team-b", "idempotency_key": "same",
        })
        self.assertEqual(other.status_code, 202)
        self.assertNotEqual(other.json()["job_id"], responses[0].json()["job_id"])

    def test_worker_and_queue_limits_with_cancellation(self):
        backend = GatedBackend()
        self.start_app(inference_backend=backend, inference_limits=InferenceLimits(
            workers=1, max_pending=1,
        ))
        first = self.accepted()
        self.wait_for(first, "running")
        second = self.accepted(idempotency_key="queued")
        response = self.submit()
        self.assertEqual((response.status_code, response.json()["detail"]["code"]),
                         (503, "queue_full"))
        self.assertEqual(self.submit(idempotency_key="queued").status_code, 200)
        self.assertEqual(self.client.delete(first).status_code, 409)
        cancelled = self.client.delete(second)
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["state"], "cancelled")
        self.assertEqual(cancelled.json()["attempts"], 0)
        self.assertEqual(cancelled.json(), self.client.delete(second).json())
        third = self.accepted()
        self.client.portal.call(backend.release.set)
        self.wait_for(first, "succeeded")
        self.wait_for(third, "succeeded")
        self.assertEqual(backend.peak, 1)
        self.assert_inventory_free()

    def test_gpu_contention_and_managed_reservation_protection(self):
        backend = GatedBackend()
        self.start_app(inference_backend=backend, inference_limits=InferenceLimits(workers=4))
        first = self.accepted(required_gpu_memory_gb=24)
        self.wait_for(first, "running")
        second = self.accepted(required_gpu_memory_gb=24)
        self.assertEqual(self.client.get(second).json()["state"], "queued")
        gpu = self.client.get(INVENTORY).json()["gpus"][1]
        self.assertEqual(gpu["status"], "reserved")
        self.assertEqual(self.client.get(RESERVATIONS).json(), [])
        self.assertEqual(self.client.delete(f"{RESERVATIONS}/{gpu['reservation_id']}").status_code, 404)
        self.client.portal.call(backend.release.set)
        self.wait_for(first, "succeeded")
        self.wait_for(second, "succeeded")
        self.assertEqual(backend.peak, 1)
        self.assert_inventory_free()

    def test_two_distinct_devices_run_concurrently(self):
        backend = GatedBackend()
        self.start_app(inference_backend=backend)
        first, second = self.accepted(), self.accepted()
        running = [self.wait_for(path, "running") for path in (first, second)]
        self.assertEqual({job["simulated_gpu"]["node"] for job in running},
                         {"gpu-sim-01", "gpu-sim-02"})
        self.client.portal.call(backend.release.set)
        for path in (first, second):
            self.wait_for(path, "succeeded")
        self.assertEqual(backend.peak, 2)
        self.assert_inventory_free()

    def test_manual_release_wakes_queue_and_queued_job_expires(self):
        reservation = self.reserve_24gb()
        waiting = self.accepted(required_gpu_memory_gb=24)
        expiring = self.accepted(required_gpu_memory_gb=24, timeout_ms=100)
        expired = self.wait_for(expiring, "timed_out")
        self.assertEqual((expired["attempts"], expired["error"]), (0, "deadline_exceeded"))
        self.assertEqual(self.client.get(waiting).json()["state"], "queued")
        self.assertEqual(self.client.delete(reservation).status_code, 204)
        self.wait_for(waiting, "succeeded")
        self.assert_inventory_free()

    def test_failure_timeout_and_retry_recovery(self):
        class SelectiveFaultBackend:
            async def infer(self, request, attempt):
                fault = request.model_name if request.model_name != "healthy" else None
                return await MockBackend(delay_seconds=0, fault=fault).infer(request, attempt)

        self.start_app(inference_backend=SelectiveFaultBackend())
        for fault, state, error, attempts in (
            ("failure", "failed", "backend_failure", 1),
            ("transient_once", "succeeded", None, 2),
            ("transient", "failed", "retries_exhausted", 2),
            ("timeout", "timed_out", "deadline_exceeded", 1),
        ):
            with self.subTest(fault=fault):
                path = self.accepted(
                    model_name=fault, required_gpu_memory_gb=24,
                    timeout_ms=150 if fault == "timeout" else 5000,
                )
                job = self.wait_for(path, state)
                self.assertEqual((job["error"], job["attempts"]), (error, attempts))
                self.assertNotIn("injected mock failure", json.dumps(job))
                self.assert_inventory_free()
                self.wait_for(self.accepted(model_name="healthy", required_gpu_memory_gb=24),
                              "succeeded")
                self.assert_inventory_free()

    def test_job_store_limit_retains_replay(self):
        self.start_app(inference_limits=InferenceLimits(max_jobs=1))
        path = self.accepted(idempotency_key="retained")
        self.wait_for(path, "succeeded")
        response = self.submit()
        self.assertEqual((response.status_code, response.json()["detail"]["code"]),
                         (503, "job_store_full"))
        self.assertEqual(self.submit(idempotency_key="retained").headers["Location"], path)

    def test_shutdown_cancels_jobs_and_releases_capacity(self):
        backend = GatedBackend()
        app = create_app(inference_backend=backend, inference_limits=InferenceLimits(workers=1))
        with TestClient(app, headers=TEAM) as client:
            self.client = client
            active, queued = self.accepted(), self.accepted()
            self.wait_for(active, "running")
            self.assertEqual(self.client.get(queued).json()["state"], "queued")
        self.assertEqual(backend.running, 0)
        with TestClient(app, headers=TEAM) as client:
            self.client = client
            for path in (active, queued):
                self.assertEqual(client.get(path).json()["state"], "cancelled")
            self.assert_inventory_free()
