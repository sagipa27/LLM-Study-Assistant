# Plan: SMS ↔ LLM Chat Backend (Clean Architecture + DDD)

> Implementation plan for Claude Code. Work through the phases in order.
> Do not start a phase until the previous phase's acceptance criteria pass.
> Keep the dependency rule at all times: domain → nothing, application → domain,
> infrastructure/interface → application + domain. Never the reverse.

---

## 1. Context

Build a backend service where users chat with an LLM over SMS:

1. User texts a service phone number.
2. Twilio hits our webhook.
3. We persist the inbound message, enqueue work, and ack the webhook fast (<2s).
4. A worker loads the conversation, builds a prompt from recent history, calls the LLM.
5. The generated reply is sent back to the user via Twilio.
6. Delivery status callbacks update message state.

> NOTE: The authoritative requirements live in the Notion test-project page.
> If any requirement below conflicts with it, the Notion page wins.
> [TODO: paste the exact functional requirements from the Notion page here.]

## 2. Tech stack (decided)

- **Language/framework:** Python 3.12+, FastAPI, Pydantic v2, Uvicorn
- **Database:** SQLite via **SQLAlchemy 2.x + Alembic** — no raw SQLite-specific SQL.
  The repository layer must depend only on the SQLAlchemy engine/session so switching
  to MySQL/Postgres is a connection-string change (`DATABASE_URL` env var) plus migrations.
  Avoid SQLite-only features; use portable column types and constraints.
- **SMS provider:** Twilio, behind an `SmsProvider` port (swappable)
- **LLM:** `LlmClient` port with **two adapters**:
  - `MockLlmClient` — deterministic canned responses; default in dev and tests
  - `OpenAiLlmClient` — real adapter; selected via `LLM_PROVIDER=openai`
- **Auth:** **JWT** (via `pyjwt` or `python-jose`) with **role-based access control**:
  - Roles: `admin` (full access, user management), `viewer` (read-only conversation endpoints)
  - Twilio webhooks are NOT JWT-protected — they use Twilio signature validation instead
- **Async processing:** in-process asyncio worker + task queue with a per-conversation
  lock (`asyncio.Lock` keyed by phone number) to preserve ordering. Wrapped behind a
  `MessageQueue` port so it can be swapped for Celery/Redis or ARQ later.
- **Tests:** pytest + pytest-asyncio + httpx `AsyncClient`; domain tests are pure,
  use-case tests use fake ports, API tests use the mock LLM and a mocked Twilio client.
- **Tooling:** ruff (lint + format), mypy (strict on `domain/` and `application/`).
- **Containers:** Dockerfile + docker-compose are required deliverables (see section 4).
- **Migrations:** auto-run on startup by default (`RUN_MIGRATIONS_ON_STARTUP=true`), so
  pointing `DATABASE_URL` at a fresh DB and booting is enough; `alembic upgrade head`
  remains the documented explicit path. Use Alembic batch mode (`render_as_batch=True`)
  so ALTER-style migrations work on SQLite and stay portable.

## 3. Non-functional requirements

- Webhook responds within Twilio's timeout: validate, persist, enqueue, return 200
  (empty TwiML). No LLM call in the request path.
- Idempotency: Twilio retries webhooks. Dedupe on `MessageSid` (unique constraint + upsert).
- Ordering: messages within one conversation processed sequentially (per-phone lock).
- Resilience: LLM call has timeout, retry with backoff, static fallback reply on exhaustion.
- Compliance: honor STOP/UNSUBSCRIBE (opt-out) and HELP keywords before any LLM processing.
- Security: JWT on all non-webhook endpoints; role checks via FastAPI dependencies;
  Twilio signature validation on webhooks; secrets only via env vars.
- Observability: structured logs (correlation by conversation ID), basic counters
  (messages in/out, LLM latency, failures).
- DB portability: all persistence through SQLAlchemy; CI can optionally run the test
  suite against Postgres to prove portability.

## 4. Containerization & reviewer experience

Goal: a reviewer gets a working system with `docker compose up` and nothing else —
SQLite auto-created, schema auto-migrated, admin seeded, mock LLM answering.

### Dockerfile (multi-stage)

- **Stage 1 (builder):** `python:3.12-slim`, install deps into a venv
  (`uv sync --frozen` or `pip install --no-cache-dir -r requirements.txt`).
- **Stage 2 (runtime):** `python:3.12-slim`, copy the venv + `app/`, create a
  non-root user, `EXPOSE 8000`.
- Entrypoint script: run migrations if `RUN_MIGRATIONS_ON_STARTUP=true`, seed the
  admin user if none exists, then `exec uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- Healthcheck: `CMD curl -f http://localhost:8000/healthz || exit 1`.
- Add `.dockerignore` (venv, .git, __pycache__, tests, *.db, .env).

### docker-compose.yml

- **`api` service (default profile):** builds the Dockerfile, port `8000:8000`,
  env from `.env` (with safe defaults baked into `.env.example`), named volume
  mounted at `/data` so the SQLite file (`sqlite+aiosqlite:////data/app.db`)
  survives restarts. Runs entirely with mock LLM and no credentials.
- **`postgres` profile (optional):** `postgres:16-alpine` service + the same `api`
  pointed at `DATABASE_URL=postgresql+asyncpg://...`, with `depends_on:
  condition: service_healthy`. Exists to demonstrate the DB swap:
  `docker compose --profile postgres up` and nothing else changes.
- **`dev` convenience (optional):** bind-mount `./app` with `--reload` for local iteration.

### Reviewer flow (goes in README)

```bash
cp .env.example .env      # defaults already work
docker compose up --build # api on :8000, migrated, admin seeded
./scripts/simulate_sms.sh "Hello!"   # posts a fake Twilio webhook payload
# watch logs: inbound -> worker -> mock LLM -> outbound
curl -H "Authorization: Bearer $TOKEN" localhost:8000/conversations
```

`scripts/simulate_sms.sh` posts a form-encoded payload (`From`, `To`, `Body`,
`MessageSid`) to `/webhooks/sms`; signature validation is skipped when
`TWILIO_AUTH_TOKEN` is unset (log a warning), so the flow is testable without Twilio.

## 5. Directory structure

```
app/
  domain/
    conversation/
      conversation.py          # Aggregate root
      message.py               # Entity
      status.py                # ConversationStatus: ACTIVE | OPTED_OUT
      events.py                # InboundMessageReceived, ReplyGenerated, ReplySent, UserOptedOut
    identity/
      user.py                  # User entity (for auth), Role enum: ADMIN | VIEWER
    shared/
      phone_number.py          # Value object, E.164 validation
      message_body.py          # Value object, SMS length/segmentation rules
  application/
    ports/
      conversation_repository.py   # Protocol
      user_repository.py           # Protocol
      sms_provider.py              # send(to, body) -> provider_message_id
      llm_client.py                # generate(prompt_context) -> Completion
      message_queue.py             # enqueue(task), per-conversation ordering contract
      token_service.py             # issue/verify JWT (port, so domain of auth stays testable)
    use_cases/
      handle_inbound_sms.py    # dedupe, persist, opt-out check, enqueue
      generate_reply.py        # load history, build prompt, call LLM port
      send_reply.py            # call SMS port, update message status
      handle_delivery_status.py
      handle_opt_out.py
      authenticate_user.py     # login -> JWT with role claim
    services/
      prompt_builder.py        # history windowing / token budget policy
  infrastructure/
    persistence/
      models.py                # SQLAlchemy ORM models (separate from domain objects)
      conversation_repository.py
      user_repository.py
      database.py              # engine/session from DATABASE_URL (sqlite default)
      migrations/              # Alembic
    sms/twilio_provider.py
    llm/
      mock_client.py
      openai_client.py
      factory.py               # picks adapter from LLM_PROVIDER
    queue/asyncio_queue.py     # in-process worker + per-phone locks
    auth/jwt_service.py        # pyjwt implementation of token_service port
  interface/
    http/
      deps.py                  # get_current_user, require_role("admin"), db session
      webhook_router.py        # POST /webhooks/sms, POST /webhooks/sms/status (Twilio sig)
      conversation_router.py   # GET /conversations, GET /conversations/{id}/messages (JWT)
      auth_router.py           # POST /auth/login, POST /auth/users (admin only)
      schemas.py               # Pydantic request/response DTOs
    workers/reply_worker.py    # consumes queue -> GenerateReply -> SendReply
  main.py                      # composition root: settings, wiring, lifespan starts worker
  settings.py                  # pydantic-settings: DATABASE_URL, LLM_PROVIDER, JWT_SECRET, TWILIO_*
tests/
  domain/ | application/ | infrastructure/ | api/
scripts/
  simulate_sms.sh              # posts fake Twilio webhook payload to /webhooks/sms
  entrypoint.sh                # migrate (if enabled) -> seed admin -> uvicorn
Dockerfile                     # multi-stage, non-root, healthcheck
docker-compose.yml             # api (sqlite default) + optional postgres profile
.dockerignore
.env.example                   # working defaults: sqlite + mock LLM, no credentials
```

## 6. Domain model

- **Conversation (aggregate root)**
  - Identity: user phone number (+ service number if multi-number).
  - State: `ACTIVE` | `OPTED_OUT`.
  - Invariants: cannot append outbound message when opted out; inbound STOP transitions
    to OPTED_OUT and raises `UserOptedOut`.
- **Message (entity within Conversation)**
  - direction: inbound | outbound
  - body: MessageBody
  - status: received | queued | processing | sent | delivered | failed
  - provider_message_id (unique, nullable for outbound until sent)
  - llm_metadata (model, tokens) for outbound
- **User (identity context, separate from Conversation)**
  - email/username, hashed password (bcrypt via passlib), role: ADMIN | VIEWER
  - Kept in its own module — auth is a supporting subdomain, don't mix it into the chat aggregate.
- **Value objects:** PhoneNumber (E.164), MessageBody (non-empty, length rules).
- **Domain events:** InboundMessageReceived, ReplyGenerated, ReplySent, UserOptedOut.

## 7. Implementation phases

### Phase 0 — Scaffolding
- `uv` or `poetry` project, ruff, mypy, pytest, pre-commit; settings via pydantic-settings.
- Alembic initialized against SQLite (batch mode); `DATABASE_URL` drives the engine.
- Dockerfile, docker-compose.yml, `.dockerignore`, `.env.example`, `scripts/entrypoint.sh`.
- **Accept:** `pytest` runs (empty suite); `docker compose up --build` boots the API
  and `/healthz` returns 200 from inside and outside the container.

### Phase 1 — Domain layer (pure, no I/O)
- Value objects, Message, Conversation, User, events, invariants. No SQLAlchemy/FastAPI imports.
- Unit tests: phone validation, opt-out invariant, message append rules, role enum.
- **Accept:** domain tests pass; `mypy --strict app/domain` clean.

### Phase 2 — Application layer with fake ports
- Define all ports as `Protocol`s.
- Use cases: HandleInboundSms (dedupe + opt-out + enqueue), GenerateReply, SendReply,
  HandleOptOut, HandleDeliveryStatus, AuthenticateUser.
- PromptBuilder: last N messages within a token budget, system prompt from settings.
- Tests with in-memory fakes.
- **Accept:** duplicate MessageSid → no second message; STOP → confirmation, no LLM call;
  happy path → exactly one outbound reply; bad credentials → auth failure.

### Phase 3 — Infrastructure adapters
- SQLAlchemy models + repositories (unique index on provider_message_id) + Alembic migration.
- Asyncio queue adapter with per-phone ordering lock.
- Twilio adapter: send + signature validation helper.
- LLM adapters: mock (deterministic) and OpenAI (timeout, 2 retries with backoff,
  fallback message on failure); factory reads `LLM_PROVIDER`.
- JWT service: HS256, exp + role claims; password hashing.
- **Accept:** repository round-trip tests pass on SQLite; same tests pass on Postgres
  when `DATABASE_URL` points at one (portability proof); JWT issue/verify tests pass.

### Phase 4 — Interface layer
- Webhook routes with Twilio signature middleware → HandleInboundSms → empty TwiML 200.
- Auth routes: login (JWT), create user (admin only). Seed admin from env on first boot.
- Conversation routes: JWT-protected, `viewer` can read, `admin` can also delete/manage.
- Lifespan hook starts the reply worker.
- **Accept:** e2e test — simulated Twilio webhook in, mock LLM, mocked Twilio send out,
  statuses correct end-to-end; unauthenticated request to /conversations → 401;
  viewer hitting admin route → 403.

### Phase 5 — Hardening & polish
- Structured logging with correlation IDs, basic metrics, rate limit per phone number.
- README: setup, env vars (`DATABASE_URL`, `LLM_PROVIDER`, `OPENAI_API_KEY`,
  `JWT_SECRET`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`), architecture diagram,
  how to switch SQLite → Postgres/MySQL, decisions/trade-offs.
- `scripts/simulate_sms.sh` documented as the primary way to exercise the flow.
- **Accept:** fresh clone → `cp .env.example .env` → `docker compose up --build` →
  `./scripts/simulate_sms.sh "Hello"` shows the full inbound→LLM→outbound cycle;
  `docker compose --profile postgres up` works with zero code changes.

## 8. Conventions for Claude Code

- Small commits per task with descriptive messages.
- Every use case gets tests before wiring adapters.
- Domain objects never import SQLAlchemy/FastAPI/Pydantic; repositories map ORM models ↔ domain objects explicitly.
- Ports are `Protocol`s in `application/ports`, implemented in `infrastructure`, wired only in `main.py`.
- Async end to end (async SQLAlchemy session, httpx-based Twilio/OpenAI calls).
- Default runtime config: SQLite + MockLlmClient — the project must run with zero external credentials.
- When ambiguous, prefer the simplest implementation that keeps ports swappable; note open questions in `NOTES.md` instead of guessing silently.

## 9. Open questions (resolve against the Notion spec before Phase 2)

- [ ] Are Twilio sandbox credentials provided, or should sending also have a mock/console adapter?
- [ ] Which OpenAI model does the assignment expect (default: gpt-4o-mini)?
- [ ] Is conversation history windowing specified (N messages vs token budget)?
- [ ] Which endpoints must be role-protected, and are exactly two roles enough?
- [ ] Any required endpoints beyond webhook + conversations (admin, metrics)?