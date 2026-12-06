import time
import unittest

from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from orchestrator.api import create_app
from orchestrator.inference.backend import MockBackend
from orchestrator.inference.models import InferenceLimits
from orchestrator.observability import CapacityPlanner


JOBS = "/api/v1/inference/jobs"
TEAM = "private-test-team"
HEADERS = {"X-Team": TEAM}
PAYLOAD = {
    "team": TEAM, "model_name": "private-test-model", "prompt": "private-test-prompt",
    "required_gpu_memory_gb": 8, "timeout_ms": 5000,
}


class ObservabilityTests(unittest.TestCase):
    def submit(self, client, **changes):
        return client.post(JOBS, headers=HEADERS, json={**PAYLOAD, **changes})

    def scrape(self, client):
        response = client.get("/metrics")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/plain", response.headers["content-type"])
        return response.text

    def value(self, body, name, **labels):
        for family in text_string_to_metric_families(body):
            for sample in family.samples:
                if sample.name == "orchestrator_" + name and sample.labels == labels:
                    return sample.value
        self.fail(f"Missing metric {name} with labels {labels}")

    def wait_state(self, client, job, state):
        path = f"{JOBS}/{job['job_id']}"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if client.get(path, headers=HEADERS).json()["state"] == state:
                return
            time.sleep(.005)
        self.fail(f"Expected state {state}")

    def test_replay_retry_and_label_cardinality(self):
        app = create_app(inference_backend=MockBackend(fault="transient_once"))
        with TestClient(app) as client:
            job = self.submit(client, idempotency_key="private-key").json()
            self.assertEqual(self.submit(client, idempotency_key="private-key").status_code, 200)
            self.wait_state(client, job, "succeeded")
            client.get("/private-unmatched-path")
            body = self.scrape(client)
        for private in (TEAM, PAYLOAD["model_name"], PAYLOAD["prompt"], "private-key",
                        job["job_id"], "/private-unmatched-path"):
            self.assertNotIn(private, body)
        self.assertEqual(self.value(body, "http_requests_total", route=JOBS, status_class="2xx"), 2)
        self.assertGreaterEqual(self.value(body, "http_requests_total", route=JOBS + "/{job_id}", status_class="2xx"), 1)
        self.assertEqual(self.value(body, "http_requests_total", route="unmatched", status_class="4xx"), 1)
        self.assertEqual(self.value(body, "inference_submitted_total"), 1)
        self.assertEqual(self.value(body, "inference_retries_total"), 1)
        self.assertEqual(self.value(body, "inference_completed_total", outcome="succeeded"), 1)
        self.assertEqual(self.value(body, "inference_processing_seconds_count", outcome="succeeded"), 1)
        self.assertGreater(self.value(body, "inference_end_to_end_seconds_sum", outcome="succeeded"), 0)

    def test_queued_cancellation_overload_and_shutdown(self):
        app = create_app(inference_backend=MockBackend(delay_seconds=10),
                         inference_limits=InferenceLimits(workers=1, max_pending=1))
        with TestClient(app) as client:
            job = self.submit(client).json()
            self.wait_state(client, job, "running")
            queued = self.submit(client).json()
            self.assertEqual(self.submit(client).status_code, 503)
            self.assertEqual(self.submit(client, required_gpu_memory_gb=999).status_code, 409)
            body = self.scrape(client)
            for metric in ("inference_pending", "inference_running", "gpu_simulation_inference_reservations"):
                self.assertEqual(self.value(body, metric), 1)
            for reason in ("queue_full", "no_eligible_gpu"):
                self.assertEqual(self.value(body, "inference_rejected_total", reason=reason), 1)
            for _ in range(2):
                self.assertEqual(client.delete(f"{JOBS}/{queued['job_id']}", headers=HEADERS).status_code, 200)
            self.assertEqual(self.submit(client).status_code, 202)
        with TestClient(app) as client:
            body = self.scrape(client)
        self.assertEqual(self.value(body, "inference_submitted_total"), 3)
        self.assertEqual(self.value(body, "inference_completed_total", outcome="cancelled"), 3)
        self.assertEqual(self.value(body, "inference_processing_seconds_count", outcome="cancelled"), 1)
        self.assertEqual(self.value(body, "inference_end_to_end_seconds_count", outcome="cancelled"), 3)
        self.assertEqual(self.value(body, "gpu_simulation_slots", state="available"), 2)
        for metric in ("inference_pending", "inference_running", "gpu_simulation_inference_reservations"):
            self.assertEqual(self.value(body, metric), 0)

    def test_timeout_histograms_distinguish_queue_and_processing(self):
        app = create_app(inference_backend=MockBackend(delay_seconds=.3),
                         inference_limits=InferenceLimits(workers=1))
        with TestClient(app) as client:
            running = self.submit(client, timeout_ms=200).json()
            self.wait_state(client, running, "running")
            queued = self.submit(client, timeout_ms=20).json()
            for job in (running, queued):
                self.wait_state(client, job, "timed_out")
            body = self.scrape(client)
        self.assertEqual(self.value(body, "inference_completed_total", outcome="timed_out"), 2)
        self.assertEqual(self.value(body, "inference_processing_seconds_count", outcome="timed_out"), 1)
        self.assertEqual(self.value(body, "inference_end_to_end_seconds_count", outcome="timed_out"), 2)
        self.assertEqual(self.value(body, "gpu_simulation_slots", state="reserved"), 0)

    def test_failure_and_job_store_rejection(self):
        app = create_app(inference_backend=MockBackend(fault="failure"),
                         inference_limits=InferenceLimits(max_jobs=1))
        with TestClient(app) as client:
            job = self.submit(client).json()
            self.wait_state(client, job, "failed")
            self.assertEqual(self.submit(client).status_code, 503)
            body = self.scrape(client)
        self.assertEqual(self.value(body, "inference_completed_total", outcome="failed"), 1)
        self.assertEqual(self.value(body, "inference_rejected_total", reason="job_store_full"), 1)
        self.assertEqual(self.value(body, "gpu_simulation_slots", state="reserved"), 0)

    def test_controller_cooldown_and_simulation_ceiling(self):
        planner = CapacityPlanner(slots=2, minimum=1, maximum=4, cooldown=5)
        self.assertEqual(planner.sample(0, 0, 0), 1)
        self.assertEqual(planner.sample(1, 4, 1), 2)
        self.assertEqual(planner.sample(3, 0, 0), 2)
        self.assertEqual(planner.sample(6, 9, 2), 2)
        self.assertEqual(planner.sample(7, 0, 0), 1)
        self.assertEqual(planner.sample(12, 0, 0), 1)
        self.assertEqual(CapacityPlanner(slots=0).sample(0, 9, 0), 0)
