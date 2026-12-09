from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from .repository import JobRepository
from .service import JobDispatcher


class JobsDependencies:
    @staticmethod
    def provide_job_repository() -> JobRepository:
        return JobRepository()

    @staticmethod
    def provide_job_dispatcher(request: Request) -> JobDispatcher:
        return JobDispatcher.of(request.app)


JobRepositoryDep = Annotated[JobRepository, Depends(JobsDependencies.provide_job_repository)]


JobDispatcherDep = Annotated[JobDispatcher, Depends(JobsDependencies.provide_job_dispatcher)]
