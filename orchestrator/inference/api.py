from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from .models import InferenceRequest, JobStatus, Team
from .service import InferenceService, JobRejected


TeamHeader = Annotated[Team, Header(alias="X-Team")]


class InferenceRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def route(request: Request) -> Response:
            try:
                return await handle(request)
            except JobRejected as error:
                raise HTTPException(error.status, detail={"code": error.code}) from None
            except RequestValidationError as error:
                details = [
                    {"loc": item["loc"], "type": item["type"]}
                    for item in error.errors()
                ]
                raise HTTPException(422, detail=details) from None

        return route


def inference_router(service: InferenceService) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/inference/jobs", tags=["inference"], route_class=InferenceRoute,
    )

    @router.post("", status_code=202, responses={
        200: {"model": JobStatus, "description": "Existing job replayed"},
        403: {"description": "Team header and request team differ"},
        409: {"description": "Idempotency conflict or impossible simulated GPU requirement"},
        503: {"description": "Pending queue or job store is full"},
    })
    async def submit(payload: InferenceRequest, team: TeamHeader, response: Response) -> JobStatus:
        if payload.team != team:
            raise JobRejected(403, "team_mismatch")
        if service.dispatcher is None or service.dispatcher.done():
            raise service.reject(503, "inference_unavailable")
        job, created = service.submit(payload)
        if not created:
            response.status_code = 200
        response.headers["Location"] = f"/api/v1/inference/jobs/{job.job_id}"
        response.headers["X-Correlation-ID"] = str(job.job_id)
        return job

    @router.get("")
    async def list_jobs(
        team: TeamHeader,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ) -> list[JobStatus]:
        return service.list(team, offset, limit)

    @router.get("/{job_id}", responses={404: {"description": "Job not found for this team"}})
    async def get_job(job_id: UUID, team: TeamHeader) -> JobStatus:
        return service.get(team, job_id)

    @router.delete("/{job_id}", responses={
        404: {"description": "Job not found for this team"},
        409: {"description": "Only queued jobs can be cancelled"},
    })
    async def cancel_job(job_id: UUID, team: TeamHeader) -> JobStatus:
        return service.cancel(team, job_id)

    return router
