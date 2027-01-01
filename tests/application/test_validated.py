"""The shared rules for what a request may carry, each refusing with its own code."""

from __future__ import annotations

from pydantic import BaseModel, HttpUrl, ValidationError
import pytest
from spica.fields.validated import CustomDomain, DisplayName, EmailAddress, Hour, OtpCode, Password, TimeZoneName

from dooservice_orchestrator.fields.validated import CardholderName, StorageEndpoint
from dooservice_orchestrator.modules.projects.names import ProjectName, ProjectNames


class Carrier(BaseModel):
    email: EmailAddress = "a@b.co"
    name: DisplayName = "Acme"
    password: Password = "long enough"
    code: OtpCode = "123456"
    zone: TimeZoneName = ""
    hour: Hour = 0
    project: ProjectName = "shop"
    domain: CustomDomain = "erp.acme.com"
    endpoint: StorageEndpoint = HttpUrl("https://s3.example.com")
    cardholder: CardholderName = "Ana Ríos"


def code_of(**values) -> str:
    with pytest.raises(ValidationError) as refused:
        Carrier(**values)
    return refused.value.errors()[0]["type"]


def test_an_email_is_trimmed_and_lowered() -> None:
    assert Carrier(email="  Ops@Client.COM ").email == "ops@client.com"


@pytest.mark.parametrize(
    ("values", "code"),
    [
        ({"email": "nope"}, "invalid_email"),
        ({"name": " a "}, "string_too_short"),
        ({"password": "short"}, "string_too_short"),
        ({"code": "12a456"}, "invalid_code"),
        ({"zone": "Mars/Base"}, "invalid_time_zone"),
        ({"hour": 24}, "less_than_equal"),
        ({"project": "www"}, "reserved_name"),
        ({"project": "Shop"}, "invalid_name"),
        ({"project": "-shop"}, "invalid_name"),
        ({"project": "shop-development-a1b2"}, "reserved_name"),
        ({"domain": "acme"}, "invalid_domain"),
        ({"domain": "erp.acme.c0m"}, "invalid_domain"),
        ({"domain": "erp_x.acme.com"}, "invalid_name"),
        ({"endpoint": "http://s3.example.com"}, "url_scheme"),
        ({"cardholder": "Ana 2"}, "invalid_cardholder"),
    ],
)
def test_a_malformed_value_is_refused_with_its_code(values: dict, code: str) -> None:
    assert code_of(**values) == code


def test_good_values_pass_as_written() -> None:
    carried = Carrier(zone="America/Lima", domain="ERP.Acme.com", project="my-shop")
    assert (carried.zone, carried.domain, carried.project) == ("America/Lima", "erp.acme.com", "my-shop")


def test_a_name_is_usable_when_it_passes_every_rule() -> None:
    assert ProjectNames.usable("my-shop")
    assert not ProjectNames.usable("www")
    assert not ProjectNames.usable("ab")


async def test_a_422_names_each_field_with_its_code(client) -> None:
    response = await client.post("/api/v2/auth/register", json={"email": "x", "password": "1", "display_name": "A"})

    assert response.status_code == 422
    assert {(problem["field"], problem["code"]) for problem in response.json()["fields"]} == {
        ("email", "invalid_email"),
        ("password", "string_too_short"),
        ("display_name", "string_too_short"),
    }
