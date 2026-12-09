"""Copies in the platform's buckets are sealed, and only this server's links open them."""

from __future__ import annotations

import base64
import json
import os
from unittest import mock
import uuid

from dooservice_transport.sealed_backup import BackupSeal
from fastapi import FastAPI
import httpx
import pytest

from dooservice_orchestrator.credentials.tokens import TokenCipher
from dooservice_orchestrator.modules.storage.domain import StoredDownload
from dooservice_orchestrator.modules.storage.errors import StorageNotConfiguredError
from dooservice_orchestrator.modules.storage.exports import unsealed_downloads
from dooservice_orchestrator.modules.storage.exports.unsealed_downloads import UnsealedDownloads
from dooservice_orchestrator.modules.storage.models import BackupCopyModel, CopyState
from dooservice_orchestrator.modules.storage.vault.sealing import BackupSealing
from dooservice_orchestrator.testing.factories import Factory

from .conftest import build_storage, platform_config

MASTER = base64.b64encode(b"k" * 32).decode()


async def test_a_copy_in_the_platforms_bucket_is_sealed_with_its_organizations_key(
    app: FastAPI, factory: Factory
) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(platform_config(1))
    storage.sealing = BackupSealing(MASTER)

    [plan] = await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", "a-scheduled-full.zip", 1024)
    await storage.copies.settle("b1", "location-1", CopyState.STORED, org.id, 1024)
    found = await storage.download(org.id, "b1")

    assert plan["seal_key"] == found.seal_key == storage.sealing.key_for(org.id)
    assert (await BackupCopyModel.get(backup_id="b1")).sealed is True


async def test_without_a_seal_key_nothing_is_sealed(app: FastAPI, factory: Factory) -> None:
    org = await factory.org(await factory.signed_in_user("owner@example.com"))
    storage, _ = build_storage(platform_config(1))

    [plan] = await storage.plan_upload(org.id, "b1", "e1", "shop", "shop", "a-scheduled-full.zip", 1024)

    assert "seal_key" not in plan


def test_a_seal_key_of_the_wrong_size_stops_the_orchestrator() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        BackupSealing(base64.b64encode(b"short").decode())


def downloads() -> UnsealedDownloads:
    return UnsealedDownloads(TokenCipher("session-secret"), "https://api.example.com")


def test_a_link_from_this_server_names_its_backup() -> None:
    org = uuid.uuid4()
    link = downloads().link(org, "b1")

    assert link.startswith("https://api.example.com/api/v2/backup-downloads/v1:")
    assert downloads().opened(link.rsplit("/", 1)[-1]) == (org, "b1")


def test_a_claim_written_by_hand_opens_nothing() -> None:
    """The cipher returns unsealed text as it is; taking it would hand out anybody's backups."""
    forged = json.dumps({"org": "00000000-0000-0000-0000-000000000001", "backup": "b1", "until": 9e12})

    with pytest.raises(StorageNotConfiguredError):
        downloads().opened(forged)


async def test_the_stream_is_the_zip_that_was_sealed() -> None:
    key = BackupSeal.key_for(b"k" * 32, "org")
    original = os.urandom(5000)
    seal, prefix = BackupSeal(key), os.urandom(16)
    body = BackupSeal.header(4096, prefix) + seal.seal(prefix, 0, original[:4096], False)
    body += seal.seal(prefix, 1, original[4096:], True)
    found = StoredDownload(url="https://bucket.test/obj", object_key="o/a.zip", seal_key=base64.b64encode(key).decode())
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = transport
        return real(*args, **kwargs)

    with mock.patch.object(unsealed_downloads.httpx, "AsyncClient", side_effect=client):
        streamed = b"".join([chunk async for chunk in UnsealedDownloads.unsealed(found)])

    assert streamed == original
