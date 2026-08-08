# Security

This document maps this codebase's design and implementation decisions to the
[OWASP Top 10 (2021)](https://owasp.org/Top10/). It's meant to make security
review fast: for each category, what's implemented, where, and what's
explicitly out of scope and why.

Run the automated checks:

```bash
pytest                                          # 108 tests, incl. security-specific ones below
ruff check .                                    # lint
mypy app                                        # type-check (strict on domain/application)
bandit -r app -x app/infrastructure/persistence/migrations   # SAST — 0 findings, 2 justified nosec
pip-audit -r requirements.txt                   # dependency CVEs — 0 known vulnerabilities
```

All four are wired into `.pre-commit-config.yaml`.

---

## A01:2021 – Broken Access Control

- JWT + two-role RBAC (`admin`, `viewer`) enforced via the `require_roles`
  FastAPI dependency (`app/interface/http/deps.py`). `POST /auth/users` and
  `GET /metrics` are admin-only; a viewer token gets `403`
  (`tests/api/test_auth.py`, `tests/api/test_metrics.py`).
- `/metrics` is **not** public: message volumes and failed-login counts tell an
  attacker whether a credential-stuffing run is landing.
- Read endpoints are bounded (`limit` capped at 100 via `Query(le=...)`) so a
  caller can't request an unbounded result set as a memory-exhaustion vector.
- Webhook routes are intentionally exempt from JWT — Twilio can't produce
  one — and are instead protected by request-signature validation (see A08).
- All entity IDs are server-generated UUIDs (`uuid4`, generated in the
  domain layer), not sequential integers, so there's nothing to enumerate.
- `TrustedHostMiddleware` (`app/main.py`) rejects requests with a spoofed
  `Host` header before they reach any route.

## A02:2021 – Cryptographic Failures

- Passwords are hashed with bcrypt (`app/infrastructure/auth/password_hasher.py`),
  salted and adaptively-costed by the library; input is safely truncated to
  bcrypt's 72-byte limit rather than raising or silently mishandling longer
  input.
- JWTs are signed HS256 and **verified with an explicit single-algorithm
  allowlist** (`jwt.decode(..., algorithms=[self._algorithm])` in
  `jwt_service.py`) — this is the specific mitigation for the classic
  "`alg: none`" / algorithm-confusion JWT attack.
- All secrets (`JWT_SECRET`, `ADMIN_PASSWORD`, `OPENAI_API_KEY`,
  `TWILIO_AUTH_TOKEN`) come from environment variables only; `.env` is
  gitignored and dockerignored. `Settings._check_secrets()`
  (`app/settings.py`) warns if `JWT_SECRET` is under 32 characters and
  **hard-fails startup** under `ENVIRONMENT=production` if `JWT_SECRET` or
  `ADMIN_PASSWORD` are still their dev-mode defaults.
- `Strict-Transport-Security` is sent when `ENVIRONMENT=production`
  (`security_headers.py`) — omitted otherwise since local/dev HTTP has no TLS
  to pin.
- No secrets or credentials ever appear in log output (checked by code
  review of every `logger.*` call site).

## A03:2021 – Injection

- **SQL injection**: all persistence goes through SQLAlchemy's async ORM with
  bound parameters — no raw SQL string interpolation anywhere in the codebase.
- **Log injection / log forging**: `sanitize_for_log()`
  (`app/infrastructure/observability.py`) strips `\r`/`\n`/`\t` from
  user-controlled text (SMS body, email) before it's interpolated into a log
  line, so an attacker can't craft an SMS that fakes additional log entries
  (CWE-117). Covered by `tests/infrastructure/test_log_sanitization.py`.
- **Command injection**: no shell/subprocess calls are made with
  user-controlled input anywhere in the request path.
- Signature comparison uses `hmac.compare_digest` (constant-time), not `==`,
  closing the timing side-channel that a naive comparison would open.
- All typed request input is validated by Pydantic at the boundary
  (`EmailStr`, length-bounded `password: str = Field(max_length=128)`,
  `Literal["admin", "viewer"]` for role) before it reaches any use case.

## A04:2021 – Insecure Design

- **Rate limiting** is a first-class port (`InMemoryRateLimiter`), applied to
  both inbound SMS (`RATE_LIMIT_PER_MINUTE`, per phone number) and login
  attempts (`LOGIN_RATE_LIMIT_PER_MINUTE`, per client IP) — the latter
  specifically to slow down credential stuffing (see A07). Both evict expired
  keys; the keys are attacker-controlled, so retaining them forever would be a
  slow memory-exhaustion vector (`tests/infrastructure/test_memory_bounds.py`).
- **Password hashing runs off the event loop** (`asyncio.to_thread`). bcrypt at
  cost 12 is ~200ms of CPU; inline, every login would stall *all* concurrent
  traffic for that long, which is both a latency problem and a cheap DoS
  amplifier on an unauthenticated endpoint.
- **Optimistic locking on the Conversation aggregate** (`version` column).
  Without it, a slow LLM reply could write stale state back over an opt-out
  that landed mid-generation and message an unsubscribed user — a compliance
  violation, not just a lost update. Regression test:
  `tests/application/test_optout_race.py`.
- **Password policy**: minimum length + a common-password blocklist
  (`app/application/use_cases/create_user.py`), enforced before a user is
  ever created.
- **Idempotency by design**: inbound webhooks dedupe on `MessageSid`
  (`HandleInboundSms`), so a malicious or buggy retry storm can't multiply
  LLM calls or outbound SMS sends.
- **Compliance is a domain invariant, not an afterthought**: STOP/HELP are
  resolved before any LLM call ever happens, and
  `Conversation.record_outbound_reply` raises `ConversationOptedOutError` if
  anything tries to send an LLM-generated reply to an opted-out user — this
  can't be bypassed by a bug in a single use case, because it's enforced in
  the aggregate itself.
- **Fail-safe external calls**: the OpenAI adapter has a timeout, bounded
  retries with backoff, and a static fallback reply — an LLM outage degrades
  gracefully instead of hanging the request or crashing the worker.

## A05:2021 – Security Misconfiguration

- `FastAPI(..., debug=False)` explicitly, plus a global
  `@app.exception_handler(Exception)` (`app/main.py`) that returns a generic
  `{"detail": "Internal server error"}` for *any* unhandled exception —
  the full exception is logged server-side (`logger.exception`) but never
  reaches the client. Verified by
  `tests/api/test_error_handling.py`, which asserts a deliberately-thrown
  exception containing a fake secret never appears in the response body.
- `SecurityHeadersMiddleware` adds `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  `Permissions-Policy`, and `Cache-Control: no-store` to every response, and
  defensively strips a `Server` header if the app ever set one. The actual
  `Server: uvicorn` fingerprint, though, is injected by uvicorn itself below
  the ASGI app (middleware can't touch it) — that's suppressed at the real
  source instead, via `--no-server-header` /
  `uvicorn.run(..., server_header=False)` in `scripts/entrypoint.sh`,
  `docker-compose.yml`, and `app/main.py`'s dev entrypoint. Verified manually
  against a real running uvicorn instance (`curl -I`, no `Server` header) —
  this specific check can't be exercised through the in-process ASGI test
  transport, which never sees a real server's headers.
- CORS is closed by default (`ALLOWED_ORIGINS=[]`) — no cross-origin browser
  access unless explicitly configured.
- `.dockerignore`/`.gitignore` keep `.env`, `__pycache__`, `*.db`, and tests
  out of both git history and the built image; the container runs as a
  non-root user (`Dockerfile`).
- See A02 for the startup checks against insecure defaults.

## A06:2021 – Vulnerable and Outdated Components

- `requirements.txt`/`requirements-dev.txt` pin **exact** versions (not
  ranges) for reproducible builds and a concrete target for scanning.
- `pip-audit -r requirements.txt` → **0 known vulnerabilities** at time of
  writing, wired into pre-commit so it re-runs on every dependency bump.
- `bandit` SAST → **0 findings** (two lines marked `# nosec` with an inline
  justification comment — a bind-all-interfaces dev entrypoint that isn't
  what the container actually runs, and two dev-mode default "password"
  strings that are guarded separately by the production startup check —
  see A02/A05).
- Deliberately **no `twilio` SDK dependency**: signature validation is ~15
  lines of stdlib `hmac`/`hashlib` against Twilio's documented algorithm, and
  sending is a single `httpx` POST — smaller dependency surface for
  equivalent functionality.

## A07:2021 – Identification and Authentication Failures

- Passwords: bcrypt-hashed, minimum-length + blocklist policy (see A04).
- JWTs: HS256, single-algorithm-verified (see A02), configurable expiry
  (`JWT_EXPIRE_MINUTES`, default 60).
- **Login is rate-limited per client IP** (`InMemoryRateLimiter`,
  `LOGIN_RATE_LIMIT_PER_MINUTE`, default 5/min) — independent of which
  account is targeted, so it also throttles distributed credential stuffing
  across many emails. A `failed_logins_total` counter and a `WARNING` log
  line (with the email sanitized, see A03) back this for monitoring.
- **No user enumeration**: wrong email and wrong password both return the
  identical `401 "Invalid email or password"` (`AuthenticateUser`) — timing
  is not perfectly constant (bcrypt only runs when a user is found), which is
  a known, accepted trade-off common to this style of auth; a fully
  constant-time comparison would mean hashing a dummy password on every
  miss, which wasn't judged worth the complexity here.
- Stateless JWT means there's no server-side session store to fixate.

## A08:2021 – Software and Data Integrity Failures

- Twilio webhook payloads are **cryptographically verified before being
  trusted at all** — `validate_signature()`
  (`app/infrastructure/sms/twilio_signature.py`) recomputes Twilio's
  HMAC-SHA1 over the exact URL + sorted form params and compares it against
  `X-Twilio-Signature` before `HandleInboundSms` ever runs. An unsigned or
  mis-signed request never reaches application code (`403`), and each
  rejection increments `invalid_webhook_signature_total`.
- The signed URL is reconstructed from `X-Forwarded-*` **only** when
  `TRUST_PROXY_HEADERS` is explicitly enabled (`app/interface/http/public_url.py`).
  Those headers are client-spoofable, so honouring them unconditionally would
  let a caller pick the URL their signature is validated against and forge
  webhooks at will. Default is off; `tests/api/test_proxy_signature.py` pins
  both that a forged header is ignored when untrusted, and that genuine
  tunnelled requests validate when it is on.
- No deserialization of untrusted pickled/serialized objects anywhere in the
  codebase (all wire formats are form-encoded or JSON, parsed by
  Starlette/Pydantic).
- Alembic migrations are version-controlled and applied deterministically
  (`alembic upgrade head`); the same repository test suite is designed to run
  against Postgres via `TEST_DATABASE_URL`, so a schema change is validated
  against more than one engine before it ships.

## A09:2021 – Security Logging and Monitoring Failures

- Every log line carries a `correlation_id` (the conversation's phone
  number, propagated via `contextvars` so it survives the hop into the
  background queue task) — `app/infrastructure/observability.py`.
- `GET /metrics` exposes counters built specifically for security monitoring,
  on top of the general in/out/latency ones from Phase 5:
  `failed_logins_total`, `login_rate_limited_total`,
  `invalid_webhook_signature_total`, `http_401_total`, `http_403_total`,
  `http_429_total`, `unhandled_exceptions_total`, `sms_send_failures_total`.
  A sudden spike in any of these is exactly what you'd want to alert on for
  a credential-stuffing run, a scanning campaign, or a forged-webhook attempt.
- Failed logins, rate-limit hits, and invalid signatures are all logged at
  `WARNING` with enough context to investigate; every unhandled exception is
  logged at full detail server-side (`logger.exception`) even though the
  client response is generic (see A05).

## OWASP Top 10 for LLM Applications

The Top 10 above predates LLM-specific risk, so the relevant entries from the
[OWASP LLM Top 10](https://owasp.org/www-project-top-10-for-large-language-model-applications/):

- **LLM01 Prompt Injection** — SMS bodies are fully attacker-controlled, so
  injection is *possible by construction*. Defence is layered:
  1. A deterministic pre-screen (`KeywordContentModerator`) catches structural
     injection patterns before any model call. Refusals are answered from a
     fixed response table, so a blocked message never reaches the model and
     cannot influence generation at all.
  2. The system prompt states the trust boundary, and role separation keeps
     user content in `user` turns — including inside the topic classifier,
     which would otherwise be injectable itself
     (`tests/infrastructure/test_llm_moderator.py`).
  3. Refusals for injection and off-topic use *identical* wording, so an
     attacker gets no oracle telling them which probe tripped which filter.

  Prompt-level defences are probabilistic, so the real containment is
  architectural: the model has **no tools, no retrieval, and no authority**, and
  its output is only ever sent back to the same phone number that produced the
  input. A successful injection makes the assistant reply oddly to its own
  author — it cannot reach another student's data or take an action.
- **LLM Scope / misuse control (topic restriction)** — the service only answers
  questions about the configured `ALLOWED_SUBJECTS`. Scoping is done by an LLM
  classifier (`LlmTopicModerator`), **not** by keyword blocklists, because in an
  e-learning product the two are not interchangeable: coursework legitimately
  discusses drugs (pharmacology), weapons and genocide (history), sex
  (biology and literature), and hazardous reactions (chemistry). A keyword
  filter blocks exactly the students who most need help.
  `tests/infrastructure/test_keyword_moderator.py` pins twelve such questions as
  must-allow. The classifier **fails open**: a classifier outage degrades the
  product to an unscoped tutor rather than one that refuses everybody, and the
  deterministic safety layer keeps running regardless.
- **Safeguarding (crisis routing)** — self-harm and abuse disclosures are
  detected deterministically (no dependence on a model call that could fail or
  be rate-limited) and answered with support resources, never with a scope
  refusal. This path deliberately **overrides the STOP opt-out**: a student who
  unsubscribed and later discloses self-harm still receives the resource
  message. Crisis rules are tuned to over-trigger — a student quoting a novel
  getting an unnecessary support message is recoverable; a missed disclosure is
  not. `CRISIS_RESOURCE_TEXT` must be set to a real regional resource before
  deployment; the built-in default names no helpline.
- **LLM04 Model Denial of Service** — inbound SMS is rate-limited per phone
  number, and the LLM call has a timeout and bounded retries, so a single
  sender can't drive unbounded model spend.
- **LLM02 Insecure Output Handling** — model output is only ever written to an
  SMS body and to JSON responses; it's never rendered as HTML, executed, or
  used to build a query, so there's no injection sink downstream.
- **LLM06 Sensitive Information Disclosure** — conversation history is windowed
  per phone number, so one user's history can never enter another user's
  prompt. No secrets are placed in the system prompt.

## A10:2021 – Server-Side Request Forgery (SSRF)

Not applicable in the traditional sense: the app never fetches a URL
supplied by an end user or webhook payload. The only two outbound HTTP calls
are to Twilio and OpenAI, both against a fixed base URL from server-side
config (`app/infrastructure/sms/twilio_provider.py`,
`app/infrastructure/llm/openai_client.py`) — never influenced by request
bodies. The inbound webhook's own URL is used only as an input to signature
verification, never dereferenced.

---

## Explicitly out of scope / residual risk

- **In-memory rate limiting and correlation-id state are per-process.** A
  multi-instance deployment would need these backed by shared state (Redis,
  etc.) — noted in `README.md`'s trade-offs section. Same caveat applies to
  the in-process message queue.
- **No WAF / network-layer protections** (these are assumed to be handled by
  the deployment platform, not the application).
- **No mTLS between services** — the Twilio/OpenAI adapters trust the
  system's CA bundle for TLS to those endpoints, which is the standard
  posture for talking to public HTTPS APIs.
- **No automated dependency-update PRs** (e.g. Dependabot/Renovate) are
  configured in this repo, since that's a platform/CI setting rather than
  application code — `pip-audit` is wired in so a manual bump is verified at
  the time it happens.
