from __future__ import annotations

from datetime import datetime
import json
import uuid

from dooservice_orchestrator.credentials.tokens import TokenCipher

from .domain import AgentCertificate
from .models import AcmeAccountModel, AgentCertificateModel


class AcmeAccountRepository:
    def __init__(self, cipher: TokenCipher) -> None:
        self.cipher = cipher

    async def key_for(self, directory_url: str, email: str, create_key) -> tuple[str, str]:
        model = await AcmeAccountModel.get_or_none(directory_url=directory_url)
        if model is None:
            model = await AcmeAccountModel.create(
                directory_url=directory_url,
                email=email,
                account_key=self.cipher.encrypt(create_key()),
            )
        return self.cipher.decrypt(model.account_key), model.account_url

    async def remember_account(self, directory_url: str, account_url: str) -> None:
        await AcmeAccountModel.filter(directory_url=directory_url).update(account_url=account_url)


class AgentCertificateRepository:
    async def find(self, agent_pk: uuid.UUID) -> AgentCertificate | None:
        model = await AgentCertificateModel.get_or_none(agent_pk=agent_pk)
        return model.to_struct() if model else None

    async def all(self) -> list[AgentCertificate]:
        return [model.to_struct() for model in await AgentCertificateModel.all()]

    async def forget(self, agent_pk: uuid.UUID) -> None:
        await AgentCertificateModel.filter(agent_pk=agent_pk).delete()

    async def record(
        self, agent_pk: uuid.UUID, domains: list[str], certificate: str, expires_at: datetime | None
    ) -> AgentCertificate:
        model, _ = await AgentCertificateModel.update_or_create(
            agent_pk=agent_pk,
            defaults={
                "domains": json.dumps(sorted(domains)),
                "certificate": certificate,
                "expires_at": expires_at,
            },
        )
        return model.to_struct()
