from starlette.requests import Request


def public_url_for(request: Request, *, trust_proxy_headers: bool) -> str:
    """Reconstructs the URL Twilio actually signed.

    Twilio computes its signature over the public URL it was configured with
    (e.g. https://abc.ngrok-free.app/webhooks/sms). Behind a tunnel or load
    balancer the app sees the *internal* request instead
    (http://127.0.0.1:8000/webhooks/sms), so validating against `request.url`
    compares a different string and every genuine webhook fails with 403.

    X-Forwarded-* headers are trivially spoofable by any client, so trusting
    them is only safe when something in front of the app is guaranteed to
    overwrite them. That is why this is opt-in (TRUST_PROXY_HEADERS) rather
    than automatic: enabling it on a directly-exposed service would let an
    attacker choose the URL their signature is checked against, which defeats
    the validation entirely.
    """
    if not trust_proxy_headers:
        return str(request.url)

    forwarded_proto = request.headers.get("x-forwarded-proto")
    forwarded_host = request.headers.get("x-forwarded-host") or request.headers.get("host")

    url = request.url
    if forwarded_proto:
        # Some proxies send a comma-separated chain; the first hop is the client-facing one.
        url = url.replace(scheme=forwarded_proto.split(",")[0].strip())
    if forwarded_host:
        url = url.replace(netloc=forwarded_host.split(",")[0].strip())
    return str(url)
