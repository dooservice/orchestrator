from __future__ import annotations

from dooservice_kernel.http import Schema


class ConnectKeyResponse(Schema):
    public_key: str


class ConnectLinkResponse(Schema):
    url: str
