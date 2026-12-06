from contextlib import asynccontextmanager
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response, status

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .inference.api import inference_router
from .inference.backend import Backend, MockBackend
from .inference.models import InferenceLimits
from .inference.service import InferenceService
from .kubernetes import KubernetesWorkload, WorkloadPlan, render_plan
from .models import Inventory, Placement, Reservation, Workload
from .scheduler import NoCapacity, Scheduler, WorkloadConflict


def create_app(
    *, inference_backend: Backend | None = None, inference_limits: InferenceLimits | None = None,
) -> FastAPI:
    scheduler = Scheduler()
    inference = InferenceService(
        scheduler,
        inference_backend if inference_backend is not None else MockBackend(),
        inference_limits if inference_limits is not None else InferenceLimits(),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await inference.start()
        try:
            yield
        finally:
            await inference.stop()

    app = FastAPI(title="Simulated GPU Scheduler", version="1.0.0", lifespan=lifespan)
    app.include_router(inference_router(inference))

    @app.middleware("http")
    async def count_requests(request: Request, call_next):
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            if route != "/metrics":
                inference.metrics.http.labels(route, f"{status_code // 100}xx").inc()

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        inference.refresh_metrics()
        return Response(generate_latest(inference.metrics.registry),
                        media_type=CONTENT_TYPE_LATEST)

    @app.get("/healthz")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    @app.get("/api/v1/inventory")
    async def inventory() -> Inventory:
        return scheduler.inventory()

    @app.post("/api/v1/placements/plan")
    async def plan(workload: Workload) -> Placement:
        return scheduler.plan(workload)

    @app.post("/api/v1/kubernetes/plans", responses={
        409: {"description": "No eligible simulated GPU"},
    })
    async def kubernetes_plan(workload: KubernetesWorkload) -> WorkloadPlan:
        placement = scheduler.plan(workload)
        if placement.selected is None:
            raise HTTPException(409, detail={
                "code": "no_capacity",
                "placement": placement.model_dump(mode="json"),
            })
        return render_plan(workload, placement)

    @app.post("/api/v1/reservations", status_code=status.HTTP_201_CREATED, responses={
        200: {"model": Reservation, "description": "Existing reservation replayed"},
        409: {"description": "No capacity or workload identifier conflict"},
    })
    async def reserve(workload: Workload, response: Response) -> Reservation:
        try:
            reservation, created = scheduler.reserve(workload)
        except NoCapacity as error:
            raise HTTPException(409, detail={
                "code": "no_capacity",
                "placement": error.placement.model_dump(mode="json"),
            }) from error
        except WorkloadConflict as error:
            raise HTTPException(409, detail={
                "code": "workload_conflict",
                "message": "This team and workload_id already have a reservation with different requirements.",
            }) from error
        if not created:
            response.status_code = status.HTTP_200_OK
        return reservation

    @app.get("/api/v1/reservations")
    async def reservations() -> list[Reservation]:
        return scheduler.reservations()

    @app.delete("/api/v1/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def release(reservation_id: UUID) -> Response:
        if not scheduler.release(reservation_id):
            raise HTTPException(404, detail="Reservation not found.")
        inference.changed.set()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return app


app = create_app()
