from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from .ports import JobTransport
from .queries import AgentQueries


class BusDependencies:
    @staticmethod
    def provide_transport(request: Request) -> JobTransport:
        return Ports.of(request.app).get(JobTransport)

    @staticmethod
    def provide_queries(request: Request) -> AgentQueries:
        return AgentQueries(Ports.of(request.app).get(JobTransport))


AppTransport = Annotated[JobTransport, Depends(BusDependencies.provide_transport)]
AppQueries = Annotated[AgentQueries, Depends(BusDependencies.provide_queries)]
