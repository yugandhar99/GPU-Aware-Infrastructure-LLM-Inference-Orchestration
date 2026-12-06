from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class Workload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    model_name: Name
    required_gpu_memory_gb: int = Field(gt=0)
    gpu_count: int = Field(ge=1, le=1, description="Stage 1 supports exactly one GPU.")
    team: Name
    priority: int = Field(ge=0)
    workload_id: Name | None = None


class Gpu(BaseModel):
    model_config = ConfigDict(frozen=True)

    node: str
    gpu_id: str
    memory_gb: int


class GpuStatus(Gpu):
    status: Literal["available", "occupied", "reserved"]
    reservation_id: UUID | None = None


class Inventory(BaseModel):
    source: Literal["simulated"] = "simulated"
    gpus: list[GpuStatus]


class Rejection(BaseModel):
    gpu: Gpu
    reason: Literal["insufficient_memory", "occupied", "reserved"]


class Placement(BaseModel):
    selected: Gpu | None
    rejections: list[Rejection]


class Reservation(BaseModel):
    model_config = ConfigDict(frozen=True)

    reservation_id: UUID
    workload: Workload
    gpu: Gpu
