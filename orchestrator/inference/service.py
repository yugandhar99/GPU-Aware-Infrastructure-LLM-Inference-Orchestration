import asyncio
import logging
from collections import deque
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
from uuid import UUID, uuid4

from ..observability import CapacityPlanner, Metrics
from ..models import Reservation, Workload
from ..scheduler import NoCapacity, Scheduler
from .backend import Backend, TransientInferenceError
from .models import InferenceLimits, InferenceRequest, JobStatus


logger = logging.getLogger(__name__)


class JobRejected(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


@dataclass
class Job:
    status: JobStatus
    deadline: float
    request: InferenceRequest | None
    submitted_at: float
    started_at: float | None = None

    def update(self, **changes) -> None:
        self.status = self.status.model_copy(update=changes)
        logger.info("inference_job", extra={
            "correlation_id": str(self.status.job_id),
            "job_state": self.status.state,
            "attempts": self.status.attempts,
            "error_code": self.status.error,
        })


class InferenceService:
    """All job state belongs to the app event loop. The shared scheduler locks its inventory."""

    def __init__(self, scheduler: Scheduler, backend: Backend, limits: InferenceLimits):
        self.scheduler = scheduler
        self.metrics = Metrics(limits.max_pending)
        slots = sum(gpu.status == "available" for gpu in scheduler.inventory().gpus)
        self.planner = CapacityPlanner(slots)
        self.metrics.recommended.set(self.planner.recommended)
        self.backend = backend
        self.limits = limits
        self.jobs: dict[UUID, Job] = {}
        self.keys: dict[tuple[str, str], tuple[bytes, UUID]] = {}
        self.pending: deque[UUID] = deque()
        self.active: dict[UUID, asyncio.Task] = {}
        self.changed = asyncio.Event()
        self.dispatcher: asyncio.Task | None = None

    def refresh_metrics(self) -> None:
        self.metrics.pending.set(len(self.pending))
        self.metrics.running.set(len(self.active))
        self.metrics.active.set(len(self.active))
        self.metrics.inventory(self.scheduler)

    def reject(self, status: int, reason: str) -> JobRejected:
        self.metrics.rejected.labels(reason).inc()
        return JobRejected(status, reason)

    async def start(self) -> None:
        self.changed = asyncio.Event()
        self.dispatcher = asyncio.create_task(self.dispatch())

    async def stop(self) -> None:
        assert self.dispatcher is not None
        self.dispatcher.cancel()
        await asyncio.gather(self.dispatcher, return_exceptions=True)
        self.dispatcher = None
        while self.pending:
            self.finish(self.jobs[self.pending.popleft()], state="cancelled")
        tasks = list(self.active.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def submit(self, request: InferenceRequest) -> tuple[JobStatus, bool]:
        key = None
        if request.idempotency_key is not None:
            key = (request.team, request.idempotency_key)
            fingerprint = sha256(request.model_dump_json().encode()).digest()
            if key in self.keys:
                previous, job_id = self.keys[key]
                if previous != fingerprint:
                    raise JobRejected(409, "idempotency_conflict")
                return self.get(request.team, job_id), False

        if not self.scheduler.can_ever_fit(request.required_gpu_memory_gb):
            raise self.reject(409, "no_eligible_gpu")
        if len(self.pending) >= self.limits.max_pending:
            raise self.reject(503, "queue_full")
        if len(self.jobs) >= self.limits.max_jobs:
            raise self.reject(503, "job_store_full")

        status = JobStatus(
            job_id=uuid4(), state="queued", team=request.team, model_name=request.model_name,
            required_gpu_memory_gb=request.required_gpu_memory_gb, timeout_ms=request.timeout_ms,
        )
        now = asyncio.get_running_loop().time()
        job = Job(status, now + request.timeout_ms / 1000, request, now)
        self.metrics.submitted.inc()
        self.jobs[status.job_id] = job
        self.pending.append(status.job_id)
        if key is not None:
            self.keys[key] = (fingerprint, status.job_id)
        job.update()
        self.changed.set()
        return status, True

    def get(self, team: str, job_id: UUID) -> JobStatus:
        job = self.jobs.get(job_id)
        if job is None or job.status.team != team:
            raise JobRejected(404, "job_not_found")
        return job.status

    def list(self, team: str, offset: int, limit: int) -> list[JobStatus]:
        matches = (job.status for job in self.jobs.values() if job.status.team == team)
        return list(islice(matches, offset, offset + limit))

    def cancel(self, team: str, job_id: UUID) -> JobStatus:
        status = self.get(team, job_id)
        job = self.jobs[job_id]
        if status.state == "cancelled":
            return status
        if status.state != "queued":
            raise JobRejected(409, "job_not_queued")
        self.pending.remove(job_id)
        self.finish(job, state="cancelled")
        self.changed.set()
        return job.status

    def finish(self, job: Job, **changes) -> None:
        job.request = None
        job.update(**changes)
        outcome = job.status.state
        now = asyncio.get_running_loop().time()
        self.metrics.completed.labels(outcome).inc()
        self.metrics.end_to_end.labels(outcome).observe(now - job.submitted_at)
        if job.started_at is not None:
            self.metrics.processing.labels(outcome).observe(now - job.started_at)

    async def dispatch(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            self.changed.clear()
            now = loop.time()
            for _ in range(len(self.pending)):
                job_id = self.pending.popleft()
                job = self.jobs[job_id]
                if job.deadline <= now:
                    self.finish(job, state="timed_out", error="deadline_exceeded")
                else:
                    self.pending.append(job_id)

            while self.pending and len(self.active) < self.limits.workers:
                job_id = self.pending[0]
                job = self.jobs[job_id]
                if job.deadline <= loop.time():
                    self.pending.popleft()
                    self.finish(job, state="timed_out", error="deadline_exceeded")
                    continue
                workload = Workload(
                    model_name=job.status.model_name,
                    team=job.status.team,
                    required_gpu_memory_gb=job.status.required_gpu_memory_gb,
                    gpu_count=1,
                    priority=0,
                )
                try:
                    reservation, _ = self.scheduler.reserve(workload, managed=True)
                except NoCapacity:
                    break
                self.pending.popleft()
                job.started_at = loop.time()
                job.update(state="running", simulated_gpu=reservation.gpu)
                task = asyncio.create_task(self.run(job))
                self.active[job_id] = task
                task.add_done_callback(
                    lambda task, job=job, reservation=reservation: self.complete(job, reservation, task)
                )

            now = loop.time()
            recommended = self.planner.sample(now, len(self.pending), len(self.active))
            self.metrics.recommended.set(recommended)
            deadline = min((self.jobs[job_id].deadline for job_id in self.pending), default=now + 1)
            deadline = min(deadline, now + 1)
            try:
                async with asyncio.timeout_at(deadline):
                    await self.changed.wait()
            except TimeoutError:
                pass

    async def run(self, job: Job) -> dict:
        request = job.request
        assert request is not None
        timer = asyncio.timeout_at(job.deadline)
        try:
            async with timer:
                for attempt in range(1, self.limits.transient_retries + 2):
                    if asyncio.get_running_loop().time() >= job.deadline:
                        return {"state": "timed_out", "error": "deadline_exceeded"}
                    if attempt > 1:
                        self.metrics.retries.inc()
                    job.update(attempts=attempt)
                    try:
                        result = await self.backend.infer(request, attempt)
                    except TransientInferenceError:
                        if asyncio.get_running_loop().time() >= job.deadline:
                            return {"state": "timed_out", "error": "deadline_exceeded"}
                        if attempt > self.limits.transient_retries:
                            return {"state": "failed", "error": "retries_exhausted"}
                    else:
                        if asyncio.get_running_loop().time() >= job.deadline:
                            return {"state": "timed_out", "error": "deadline_exceeded"}
                        return {"state": "succeeded", "result": result}
        except TimeoutError:
            if timer.expired():
                return {"state": "timed_out", "error": "deadline_exceeded"}
            raise
        raise AssertionError("retry loop exhausted without an outcome")

    def complete(self, job: Job, reservation: Reservation, task: asyncio.Task) -> None:
        self.scheduler.release(reservation.reservation_id, managed=True)
        del self.active[job.status.job_id]
        if task.cancelled():
            self.finish(job, state="cancelled")
        elif task.exception() is not None:
            self.finish(job, state="failed", error="backend_failure")
        else:
            self.finish(job, **task.result())
        self.changed.set()
