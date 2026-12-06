from collections import Counter

from prometheus_client import CollectorRegistry, Counter as MetricCounter, Gauge, Histogram

from .scheduler import Scheduler


OUTCOMES = ("succeeded", "failed", "timed_out", "cancelled")
REJECTIONS = ("no_eligible_gpu", "queue_full", "job_store_full", "inference_unavailable")
LATENCY_BUCKETS = (.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 20, 30)
PREFIX = "orchestrator_"


class CapacityPlanner:
    """Recommend one step at a time, bounded by configured simulation slots."""

    def __init__(self, slots: int, minimum: int = 1, maximum: int = 8, cooldown: float = 5):
        self.maximum = min(maximum, slots)
        self.minimum = min(minimum, self.maximum)
        self.recommended = self.minimum
        self.cooldown = cooldown
        self.next_change = float("-inf")

    def sample(self, now: float, pending: int, running: int) -> int:
        if pending and pending + running > self.recommended:
            target = min(self.maximum, self.recommended + 1)
        elif not pending and running < self.recommended:
            target = max(self.minimum, self.recommended - 1)
        else:
            target = self.recommended
        if target != self.recommended and now >= self.next_change:
            self.recommended = target
            self.next_change = now + self.cooldown
        return self.recommended


class Metrics:
    def __init__(self, max_pending: int):
        self.registry = CollectorRegistry()

        def counter(name, help_text, labels=()):
            return MetricCounter(PREFIX + name, help_text, labels, registry=self.registry)

        def gauge(name, help_text, labels=()):
            return Gauge(PREFIX + name, help_text, labels, registry=self.registry)

        def histogram(name, help_text):
            return Histogram(PREFIX + name, help_text, ("outcome",),
                             buckets=LATENCY_BUCKETS, registry=self.registry)

        self.http = counter("http_requests_total", "API requests by matched route and status class.",
                            ("route", "status_class"))
        self.submitted = counter("inference_submitted_total", "Newly accepted mock inference jobs.")
        self.completed = counter("inference_completed_total", "Terminal mock inference jobs.", ("outcome",))
        self.rejected = counter("inference_rejected_total", "Capacity and availability rejections.", ("reason",))
        self.retries = counter("inference_retries_total", "Additional backend attempts started.")
        self.pending = gauge("inference_pending", "Jobs waiting for a worker or simulated slot.")
        self.running = gauge("inference_running", "Jobs assigned a worker and simulated reservation.")
        gauge("inference_pending_limit", "Configured pending queue limit.").set(max_pending)
        self.processing = histogram("inference_processing_seconds", "Local wall time from dispatch to terminal state, including retries.")
        self.end_to_end = histogram("inference_end_to_end_seconds", "Local wall time from admission to terminal state, including queue wait.")
        self.gpus = gauge("gpu_simulation_slots", "SIMULATED inventory slot count by state.", ("state",))
        self.capacity = gauge("gpu_simulation_schedulable_slots", "SIMULATED capacity, including reserved and available slots.")
        self.memory = gauge("gpu_simulation_fixture_memory_gb", "SIMULATED sum of configured memory fixture values by slot state.", ("state",))
        self.active = gauge("gpu_simulation_inference_reservations", "Current SIMULATED inference reservations.")
        self.recommended = gauge("gpu_simulation_recommended_workers", "Hypothetical worker recommendation from simulated slot and queue counts.")
        for outcome in OUTCOMES:
            self.completed.labels(outcome)
            self.processing.labels(outcome)
            self.end_to_end.labels(outcome)
        for reason in REJECTIONS:
            self.rejected.labels(reason)

    def inventory(self, scheduler: Scheduler) -> None:
        slots = Counter()
        memory = Counter()
        for gpu in scheduler.inventory().gpus:
            slots[gpu.status] += 1
            memory[gpu.status] += gpu.memory_gb
        for state in ("available", "reserved", "occupied"):
            self.gpus.labels(state).set(slots[state])
            self.memory.labels(state).set(memory[state])
        self.capacity.set(slots["available"] + slots["reserved"])
