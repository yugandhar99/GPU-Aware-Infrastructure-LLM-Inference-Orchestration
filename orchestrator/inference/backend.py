import asyncio
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal, Protocol

from .models import InferenceRequest, SyntheticResult


class TransientInferenceError(Exception):
    pass


class Backend(Protocol):
    async def infer(self, request: InferenceRequest, attempt: int) -> SyntheticResult:
        """Return a result and cooperate with asyncio cancellation."""
        ...


@dataclass(frozen=True)
class MockBackend:
    """Fault controls are available only when constructing a local app in Python."""

    delay_seconds: float = 0.01
    fault: Literal["failure", "transient_once", "transient", "timeout"] | None = None

    async def infer(self, request: InferenceRequest, attempt: int) -> SyntheticResult:
        await asyncio.sleep(self.delay_seconds)
        if self.fault == "failure":
            raise RuntimeError("injected mock failure")
        if self.fault == "transient" or (self.fault == "transient_once" and attempt == 1):
            raise TransientInferenceError
        if self.fault == "timeout":
            await asyncio.sleep(request.timeout_ms / 1000 + 1)
        fingerprint = sha256(request.model_dump_json(include={"model_name", "prompt"}).encode())
        return SyntheticResult(text=f"Synthetic mock response {fingerprint.hexdigest()[:16]}")
