"""Bounded local traffic. Output contains aggregate observations only."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API = "http://127.0.0.1:18184"
PROMETHEUS = "http://127.0.0.1:19194"
JOBS = "/api/v1/inference/jobs"
TEAM = "stage4-demo"


def call(base, path, method="GET", payload=None):
    request = Request(base + path, method=method, headers={
        "Content-Type": "application/json", "X-Team": TEAM,
    }, data=None if payload is None else json.dumps(payload).encode())
    try:
        with urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read()) if response.status != 204 else {}
    except HTTPError as error:
        return error.code, json.loads(error.read())


def submit(timeout=25000, memory=8):
    return call(API, JOBS, "POST", {
        "team": TEAM, "model_name": "stage4-mock", "prompt": "local demo fixture",
        "required_gpu_memory_gb": memory, "timeout_ms": timeout,
    })


def query(expression):
    code, body = call(PROMETHEUS, "/api/v1/query?" + urlencode({"query": expression}))
    assert code == 200 and body["status"] == "success"
    return body["data"]["result"]


def wait_for(check, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.25)
    raise RuntimeError("Timed out waiting for drill condition")


def alert(name):
    return query(f'ALERTS{{alertname="{name}",alertstate="firing"}}')


def finished(job, state):
    def check():
        code, result = call(API, f'{JOBS}/{job["job_id"]}')
        assert code == 200
        if result["state"] in {"succeeded", "failed", "timed_out", "cancelled"}:
            assert result["state"] == state
            return True
        return False

    wait_for(check, 26)


def scrape_ready():
    try:
        return query('up{job="stage4-api"} == 1')
    except OSError:
        return False


def main():
    wait_for(scrape_ready, 15)
    succeeded = 'orchestrator_inference_completed_total{outcome="succeeded"}'
    previous_success = int(float(wait_for(lambda: query(succeeded), 10)[0]["value"][1]))
    with ThreadPoolExecutor(max_workers=4) as workers:
        burst = list(workers.map(lambda _: submit(), range(14)))
    accepted = [job for code, job in burst if code == 202]
    overloaded = sum(code == 503 and job["detail"]["code"] == "queue_full" for code, job in burst)
    assert len(accepted) + overloaded == 14 and overloaded
    wait_for(lambda: alert("Stage4BacklogPressure"), 12)
    wait_for(lambda: query("orchestrator_gpu_simulation_recommended_workers == 2"), 6)
    print(f"Backlog alert firing; accepted={len(accepted)}, queue_full={overloaded}, recommendation=2", flush=True)
    for job in accepted:
        finished(job, "succeeded")
    assert submit(memory=999)[0] == 409

    reservations = []
    try:
        for _ in range(2):
            code, reservation = call(API, "/api/v1/reservations", "POST", {
                "team": TEAM, "model_name": "stage4-mock", "required_gpu_memory_gb": 8,
                "gpu_count": 1, "priority": 0,
            })
            assert code == 201
            reservations.append(reservation["reservation_id"])
        wait_for(lambda: alert("Stage4SimulatedCapacitySaturated"), 12)
        print("Simulated capacity alert firing with both schedulable slots reserved", flush=True)
    finally:
        for reservation in reservations:
            call(API, f"/api/v1/reservations/{reservation}", "DELETE")
    wait_for(lambda: not alert("Stage4SimulatedCapacitySaturated"), 8)

    for _ in range(4):
        code, job = submit(timeout=300)
        assert code == 202
        finished(job, "timed_out")
    wait_for(lambda: alert("Stage4ElevatedFailures"), 30)
    code, job = submit()
    assert code == 202
    finished(job, "succeeded")
    wait_for(lambda: query("orchestrator_gpu_simulation_recommended_workers == 1"), 10)
    expected_success = previous_success + len(accepted) + 1
    wait_for(lambda: query(f'{succeeded} == {expected_success}'), 8)
    wait_for(lambda: query("orchestrator_inference_running == 0"), 8)
    print("Elevated failure alert firing after four deadlines; follow-up succeeded; recommendation=1")
    for metric in (
        'up{job="stage4-api"}',
        "orchestrator_inference_submitted_total",
        "orchestrator_inference_completed_total",
        "orchestrator_inference_rejected_total",
        "orchestrator_inference_pending",
        "orchestrator_inference_running",
        "orchestrator_gpu_simulation_slots",
        "orchestrator_gpu_simulation_inference_reservations",
        'histogram_quantile(0.95, sum by(le) (rate(orchestrator_inference_end_to_end_seconds_bucket{outcome="succeeded"}[1m])))',
    ):
        print(metric, json.dumps(query(metric), sort_keys=True))


if __name__ == "__main__":
    main()
