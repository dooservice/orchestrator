"""One type for every route that takes an agent's JWT, so their length limits cannot drift apart."""

from __future__ import annotations

from typing import Annotated

from dooservice_transport.user_key import UserPublicKey
import nkeys
from pydantic import AfterValidator, Field

from .constants import AGENT_CREDENTIAL_MAX_LENGTH, NATS_PUBLIC_KEY_MAX_LENGTH


class NatsUserKeyField:
    @staticmethod
    def checked(text: str) -> str:
        if not text:
            return text
        try:
            UserPublicKey(text)
        except nkeys.ErrInvalidPublicKey as error:
            raise ValueError("not a NATS user public key") from error
        return text


AgentCredential = Annotated[str, Field(min_length=1, max_length=AGENT_CREDENTIAL_MAX_LENGTH)]
NatsUserKey = Annotated[str, Field(max_length=NATS_PUBLIC_KEY_MAX_LENGTH), AfterValidator(NatsUserKeyField.checked)]
