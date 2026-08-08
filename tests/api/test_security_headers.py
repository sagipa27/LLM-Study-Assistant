async def test_security_headers_present_on_every_response(client, wiring):
    # Note: this doesn't exercise the real Server-header suppression — that's
    # injected by uvicorn below the ASGI app (`--no-server-header`, see
    # docs/SECURITY.md), which the in-process test transport never adds in the
    # first place. Verified manually against a real running server instead.
    response = await client.get("/healthz")

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"


async def test_no_hsts_header_outside_production(client, wiring):
    response = await client.get("/healthz")
    assert "Strict-Transport-Security" not in response.headers
