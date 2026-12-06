from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..models import Gpu, Name


Team = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")]
JobState = Literal["queued", "running", "succeeded", "failed", "timed_out", "cancelled"]
JobError = Literal["backend_failure", "retries_exhausted", "deadline_exceeded"]


class InferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    model_name: Name
    prompt: Annotated[str, StringConstraints(min_length=1, max_length=4096, pattern=r"\S")]
    team: Team
    required_gpu_memory_gb: int = Field(gt=0)
    timeout_ms: int = Field(default=5000, ge=1, le=30000)
    idempotency_key: Name | None = None


class InferenceLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    max_pending: int = Field(default=32, ge=1, le=256)
    workers: int = Field(default=2, ge=1, le=8)
    max_jobs: int = Field(default=1024, ge=1, le=10000)
    transient_retries: int = Field(default=1, ge=0, le=2)


class SyntheticResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: Literal["synthetic_mock"] = "synthetic_mock"
    text: str


class JobStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: UUID
    state: JobState
    team: Team
    model_name: Name
    required_gpu_memory_gb: int
    timeout_ms: int
    attempts: int = 0
    simulated_gpu: Gpu | None = None
    result: SyntheticResult | None = None
    error: JobError | None = None
