from app.domain.identity.user import Role


async def _admin_headers(wiring) -> dict[str, str]:
    admin = await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)
    return {"Authorization": f"Bearer {wiring['token_service'].issue(admin)}"}


async def test_metrics_endpoint_reports_message_counters(client, wiring):
    headers = await _admin_headers(wiring)
    await client.post(
        "/webhooks/sms",
        data={
            "From": "+15551234567",
            "To": "+15559999999",
            "Body": "Hello!",
            "MessageSid": "SM-METRICS-1",
        },
    )

    response = await client.get("/metrics", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["messages_in_total"] >= 1
    assert body["llm_calls_total"] >= 1
    # messages_out_total isn't asserted here: this fixture wires a FakeSmsProvider
    # (a test double), not the real Console/Twilio adapters that increment it —
    # see tests/infrastructure/test_observability.py for that counter.


async def test_metrics_endpoint_requires_authentication(client, wiring):
    """Metrics are operational intelligence (traffic volumes, failed-login counts)
    and must not be readable anonymously."""
    response = await client.get("/metrics")
    assert response.status_code == 401


async def test_metrics_endpoint_rejects_viewer_role(client, wiring):
    viewer = await wiring["create_user"].execute("viewer@example.com", "s3cret123", Role.VIEWER)
    token = wiring["token_service"].issue(viewer)

    response = await client.get("/metrics", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 403
