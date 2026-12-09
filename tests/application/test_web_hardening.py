"""What every request and response goes through: a page that is not the panel cannot make a
signed-in browser change anything, bodies have a ceiling, the headers are there and the
interactive documentation is closed."""

from __future__ import annotations

from httpx import AsyncClient

PANEL = "http://localhost:5173"


async def test_a_page_that_is_not_the_panel_cannot_change_anything(client: AsyncClient) -> None:
    """A customer's Odoo site shares the panel's registrable domain, so the session cookie
    travels with a form it posts; the Origin it sends gives it away."""
    refused = await client.post("/api/v2/auth/logout", headers={"Origin": "https://shop.dooservice.sh"})

    assert refused.status_code == 403
    assert refused.json()["code"] == "origin_not_allowed"


async def test_the_panel_and_callers_without_a_browser_pass(client: AsyncClient) -> None:
    from_panel = await client.post("/api/v2/auth/logout", headers={"Origin": PANEL})
    without_origin = await client.post("/api/v2/auth/logout")

    assert from_panel.status_code != 403
    assert without_origin.status_code != 403


async def test_a_body_larger_than_any_the_api_takes_is_refused(client: AsyncClient) -> None:
    refused = await client.post("/api/v2/auth/logout", content=b"x" * 2_000_001)

    assert refused.status_code == 413


async def test_responses_carry_the_security_headers_and_the_docs_are_closed(client: AsyncClient) -> None:
    answered = await client.get("/health")

    assert answered.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in answered.headers["content-security-policy"]
    assert (await client.get("/openapi.json")).status_code == 404
