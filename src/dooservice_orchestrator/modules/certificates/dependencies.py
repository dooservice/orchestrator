from __future__ import annotations

from typing import Annotated

from dooservice_kernel.ports import Ports
from fastapi import Depends, Request

from .service import CertificateService


class CertificatesDependencies:
    @staticmethod
    def provide_certificate_service(request: Request) -> CertificateService:
        return Ports.of(request.app).get(CertificateService)


CertificateServiceDep = Annotated[CertificateService, Depends(CertificatesDependencies.provide_certificate_service)]
