from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from spica.modules.ports import Ports

from .service import CollectorService


class CollectorDependencies:
    @staticmethod
    def provide_collector_service(request: Request) -> CollectorService:
        return Ports.of(request.app).get(CollectorService)


CollectorServiceDep = Annotated[CollectorService, Depends(CollectorDependencies.provide_collector_service)]
