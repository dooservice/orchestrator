from __future__ import annotations

from spica.http.responses import Schema


class ConnectKeyResponse(Schema):
    public_key: str


class ConnectLinkResponse(Schema):
    url: str
