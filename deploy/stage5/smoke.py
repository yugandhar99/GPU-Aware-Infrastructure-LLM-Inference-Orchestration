"""Check real HTTP inside an isolated disposable API container."""
import json
import os
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def request(path, payload=None):
    headers = {"X-Team": "team-a", "Content-Type": "application/json"}
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request("http://127.0.0.1:8000" + path, data=data, headers=headers)
    with urlopen(req, timeout=2) as response:
        return response.status, response.read()


assert (os.getuid(), os.getgid()) == (65534, 65534)
with open("/proc/1/status", encoding="ascii") as process_status:
    fields = dict(line.rstrip().split(":", 1) for line in process_status)
assert fields["NoNewPrivs"].strip() == "1"
assert int(fields["CapEff"].strip(), 16) == 0
assert os.statvfs("/app").f_flag & os.ST_RDONLY
for attempt in range(40):
    try:
        status, body = request("/healthz")
        assert status == 200 and json.loads(body) == {"status": "ok"}
        break
    except URLError:
        if attempt == 39:
            raise
        time.sleep(0.25)

jobs = "/api/v1/inference/jobs"
status, body = request(jobs, {
    "model_name": "stage5-smoke", "prompt": "synthetic smoke test",
    "team": "team-a",
    "required_gpu_memory_gb": 12,
})
assert status == 202
job = json.loads(body)
for _ in range(40):
    status, body = request(f"{jobs}/{job['job_id']}")
    assert status == 200
    current = json.loads(body)
    if current["state"] == "succeeded":
        assert current["result"]["source"] == "synthetic_mock"
        break
    assert current["state"] in {"queued", "running"}, current["state"]
    time.sleep(0.25)
else:
    raise RuntimeError("Synthetic job did not finish")
status, body = request("/metrics")
assert status == 200 and b'inference_completed_total' in body
print("PASS: non-root UID/GID, read-only root, zero effective capabilities, no-new-privileges, HTTP health, synthetic job completion and metrics")
