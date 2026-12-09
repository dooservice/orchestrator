from __future__ import annotations

from dooservice_kernel.errors import NotFoundError


class JobNotFoundError(NotFoundError):
    code = "job_not_found"
    title = "Job Not Found"

    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id} does not exist")


class ResultNamesAnotherJobError(ValueError):
    def __init__(self, named: str) -> None:
        super().__init__(f"the result's body names job {named}, not the one in its subject")
