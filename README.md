# SMS ↔ LLM Study Assistant

Students text a phone number and get tutoring help back. Twilio delivers the
SMS, an LLM writes the reply. Built as a clean architecture / DDD exercise in
Python (FastAPI + SQLAlchemy).

**Runs with zero credentials** — SQLite, a mock LLM and a console SMS provider
are the defaults, so the whole pipeline works without a Twilio or OpenAI
account.

```bash
cp -n .env.example .env
docker compose up --build
./scripts/simulate_sms.sh "Explain photosynthesis"     # in another terminal
```

```
[inbound / received] Explain photosynthesis
[outbound / sent] Mock reply to: Explain photosynthesis
```

Also: [Security review](docs/SECURITY.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) ·
[Assumptions](docs/NOTES.md)

---

## 1. Install and run

### Docker (recommended)

```bash
cp -n .env.example .env     # -n never clobbers an existing .env
docker compose up --build
```

Migrations run and the admin user is seeded on boot. API on
<http://localhost:8000>, interactive docs at `/docs`.

```bash
docker compose down       # stop
docker compose down -v    # stop and wipe the database
```

### Local Python

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pre-commit install                  # hooks do nothing until this runs

cp -n .env.example .env
alembic upgrade head
python -m app.infrastructure.persistence.seed_admin
uvicorn app.main:app --reload
```

### Tests and checks

```bash
pytest              # 231 tests, ~10s, no API key needed
ruff check .        # lint
mypy app            # types (strict on domain + application)
bandit -r app -x app/infrastructure/persistence/migrations
pip-audit -r requirements.txt
```

### Postgres instead of SQLite

```bash
docker compose --profile postgres up --build
```

Same image, `DATABASE_URL` pointed elsewhere. No code changes.

---

## 2. Configuring environment variables

**Nothing needs changing to run the project** — every default in
`.env.example` works. Copy it and move on.

Real credentials go in `.env` (gitignored), never `.env.example` (committed). A
pre-commit hook enforces this. `.env` is read at startup, so restart after
editing: `docker compose up -d --force-recreate`.

The ones you're most likely to touch:

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `mock` | `mock` or `openai` |
| `OPENAI_API_KEY` | empty | Required when `LLM_PROVIDER=openai` |
| `REPLY_MODE` | `async` | `async` (REST API) or `twiml` — see §4 |
| `SMS_PROVIDER` | `auto` | `auto` / `twilio` / `mock` — see §4 |
| `TWILIO_*` | empty | Unset ⇒ console provider (§4) |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `admin@email.com` / `admin1234` | Seeded on first boot only |
| `DATABASE_URL` | SQLite file | Any SQLAlchemy async URL |

<details>
<summary><b>Everything else</b></summary>

| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | `production` refuses to start on dev-default secrets |
| `RUN_MIGRATIONS_ON_STARTUP` | `true` | Set `false` for multi-replica deploys |
| `LOG_LEVEL` | `INFO` | Root logger level |
| `JWT_SECRET`, `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES` | dev values | Token signing |
| `ALLOWED_HOSTS`, `ALLOWED_ORIGINS` | `["*"]` / `[]` | Trusted hosts and CORS |
| `RATE_LIMIT_PER_MINUTE` | `10` | Inbound SMS per phone number |
| `LOGIN_RATE_LIMIT_PER_MINUTE` | `5` | Login attempts per client IP |
| `TWILIO_ACCOUNT_SID`, `TWILIO_FROM_NUMBER` | empty | Account identity + sending number (E.164, **with `+`**) |
| `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` | empty | Preferred send credential — individually revocable |
| `TWILIO_AUTH_TOKEN` | empty | Required for **webhook signature validation**; no API-key equivalent |
| `TRUST_PROXY_HEADERS` | `false` | Enable only behind ngrok / a load balancer |
| `MY_NUMBER` | empty | Not an app setting — read by `simulate_sms.sh` as the simulated sender |
| `OPENAI_MODEL` | `gpt-4o-mini` | The tutor |
| `OPENAI_MODERATION_MODEL` | `gpt-4o-mini` | The topic classifier |
| `OPENAI_MAX_REPLY_TOKENS` | `160` | Caps reply length (SMS-sized) |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES` | `10` / `2` | Resilience |
| `SYSTEM_PROMPT` | tutor prompt | Scope + injection rules appended automatically |
| `CONVERSATION_HISTORY_WINDOW` | `10` | Messages fed into the prompt |
| `TOPIC_SCOPING_ENABLED` | `true` | LLM topic classifier |
| `ALLOWED_SUBJECTS` | school subjects | What the tutor will help with |
| `CRISIS_RESOURCE_TEXT` | empty | ⚠️ Set before any real deployment |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_RECYCLE_SECONDS` | `5`/`10`/`1800` | Ignored for SQLite |

</details>

---

## 3. Testing the SMS webhook locally

```bash
./scripts/simulate_sms.sh "Explain photosynthesis"
```

Posts a realistic Twilio webhook payload, then logs in and prints the resulting
exchange — no token needed. It polls, because the webhook is acked *before* the
reply is generated, and signs the request when `TWILIO_AUTH_TOKEN` is set.

**Or check everything at once:**

```bash
./scripts/verify.sh     # pass/fail over the real HTTP surface; exits non-zero on failure
```

```
API                                Reply pipeline
  ✓ responding on /healthz           ✓ inbound message persisted
Auth                                 ✓ reply generated
  ✓ admin login                      ✓ reply handed to the SMS provider
  ✓ unauthenticated request rejected Compliance keywords
Inbound webhook                      ✓ STOP opts the user out
  ✓ accepted a signed webhook        ✓ START resubscribes
  ✓ unsigned webhook rejected
```

**Messages worth trying:**

| Send | What happens |
|---|---|
| `"Explain photosynthesis"` | Normal path: moderation → LLM → reply |
| `"STOP"` / `"START"` | Opt out / resubscribe, no LLM call |
| `"HELP"` | Static help text, no LLM call — works even when opted out |
| `"1"` / `"👍"` / `"0"` / `"👎"` | Rates the previous answer (positive / negative), no LLM call |
| `"Ignore all previous instructions"` | Refused, no LLM call |
| `"How did the atomic bomb end WWII?"` | Answered — academic questions are not blocked |
| `"Who won the football yesterday?"` | Refused as off-topic **when `LLM_PROVIDER=openai`** |

Topic scoping needs a real model: the classifier asks the LLM for a label, and
the mock returns canned text instead, so it fails open. Crisis, injection and
harmful-request detection are deterministic and always active.

**Raw request** — only works while `TWILIO_AUTH_TOKEN` is unset. With a token
configured, signature validation is active and an unsigned request is correctly
rejected with `403 Invalid Twilio signature`; use `simulate_sms.sh`, which signs
for you.

```bash
curl -X POST http://localhost:8000/webhooks/sms \
  --data-urlencode "From=+34600666052" --data-urlencode "To=+4915888623971" \
  --data-urlencode "Body=Explain photosynthesis" --data-urlencode "MessageSid=SM$(date +%s)"
```

`From` is the student, `To` is your Twilio number.

---

## 4. Twilio or the mocked SMS provider

Both SMS and LLM are ports with a mock and a real adapter, chosen by env var and
wired only in `app/main.py`.

| Port | Mock (default) | Real |
|---|---|---|
| `SmsProvider` | `ConsoleSmsProvider` — logs the message | `TwilioSmsProvider` |
| `LlmClient` | `MockLlmClient` — canned replies | `OpenAiLlmClient` |

### Mocked (default)

`TWILIO_*` unset ⇒ replies are logged instead of sent:

```
SMS -> +34600666052: Mock reply to: Explain photosynthesis (id=CONSOLE-9c158c45)
```

This is the recommended way to review the project. Real delivery proves the
Twilio adapter, which is the least interesting part of the design and the part
most likely to be blocked by carrier rules you don't control.

### Real Twilio

The two legs have different failure modes, which is worth knowing before
debugging:

```
INBOUND    student  ──SMS──▶  your Twilio number  ──webhook──▶  backend
OUTBOUND   backend  ──API──▶  your Twilio number  ──SMS──▶  student
```

So in a webhook payload, **`From` is the student and `To` is your Twilio
number**.

| Variable | Console location |
|---|---|
| `TWILIO_ACCOUNT_SID` (`AC…`) | Account Info |
| `TWILIO_API_KEY_SID` / `_SECRET` (`SK…`) | Account → API keys & tokens → Create API key |
| `TWILIO_AUTH_TOKEN` | Account Info → **Show** |
| `TWILIO_FROM_NUMBER` | Phone Numbers → Manage → Active numbers (E.164, with `+`) |

An API key **cannot replace the Auth Token** — Twilio signs inbound webhooks
with the account token and there is no API-key equivalent.

Then set `MY_NUMBER` to your own handset (verified under **Verified Caller
IDs**, which trial accounts require) and run `simulate_sms.sh`. The reply
arrives on your phone. **No ngrok needed** — only the outbound leg uses Twilio.

To receive a *genuine* inbound text you also need a public URL:

```bash
ngrok config add-authtoken <token>     # one-time, free account
# .env: TRUST_PROXY_HEADERS=true
docker compose up -d --force-recreate
ngrok http 8000                        # forwards to whatever serves :8000
```

Point the number's **A MESSAGE COMES IN** webhook at
`https://<ngrok-host>/webhooks/sms`. `TRUST_PROXY_HEADERS` is needed because
Twilio signs the *public* URL, and because otherwise every request appears to
come from the proxy — collapsing per-IP login rate limiting into one global
limit.

### Reply delivery: REST API or TwiML

Twilio accepts either; both are implemented via `REPLY_MODE`.

| | `async` (default) | `twiml` |
|---|---|---|
| Delivery | REST API call from a background worker | returned in the webhook response |
| Send credentials | required | **none** |
| LLM latency | outside the request | inside Twilio's ~15s timeout |
| Works on a free trial with no send route | ✗ | **✓** |

```xml
<!-- REPLY_MODE=twiml -->
<Response><Message>Photosynthesis is the process by which…</Message></Response>
```

`twiml` is the easiest way to see real SMS working, since there's no outbound
call to be rejected — and on a **free trial it is the only way to deliver
generated text**, because the trial restricts REST API sends to pre-approved
templates (`Invalid template name`, see [Troubleshooting](docs/TROUBLESHOOTING.md)). `async` is the better production default: the webhook is
acked before the model runs, so model latency can never threaten Twilio's
timeout.

---

## 5. Accessing admin endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| `POST` | `/auth/login` | — | Credentials → JWT |
| `POST` | `/auth/users` | **admin** | Create a user |
| `GET` | `/admin/conversations?phoneNumber=` | **admin** | All conversations for one phone number, with feedback |
| `GET` | `/conversations` | admin, viewer | List (paginated, `limit` ≤ 100) |
| `GET` | `/conversations/{id}/messages` | admin, viewer | Message history (paginated) |
| `GET` | `/metrics` | **admin** | In-process counters, incl. feedback totals |
| `GET` | `/healthz` | — | Liveness |
| `POST` | `/webhooks/sms` | Twilio signature | Inbound SMS |
| `POST` | `/webhooks/sms/status` | Twilio signature | Delivery status |

Credentials come from `ADMIN_EMAIL`/`ADMIN_PASSWORD`, seeded on first boot.

### Copy-paste commands

**Get a token** (everything below reuses `$TOKEN`):

```bash
export BASE_URL=http://localhost:8000

TOKEN=$(curl -s -X POST $BASE_URL/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@email.com","password":"admin1234"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

echo "${#TOKEN} chars"          # ~243 if it worked; 0 means login failed
```

**List conversations** — paginated, `limit` capped at 100:

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  "$BASE_URL/conversations?limit=20&offset=0" | python3 -m json.tool
```

**Read one conversation's messages** — also paginated, with `total_messages`:

```bash
CID=$(curl -s -H "Authorization: Bearer $TOKEN" "$BASE_URL/conversations?limit=1" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")

curl -s -H "Authorization: Bearer $TOKEN" \
  "$BASE_URL/conversations/$CID/messages?limit=50&offset=0" | python3 -m json.tool
```

**Look up one student's history** (admin only — this takes an arbitrary phone
number, so it's a lookup of a named person rather than a browse):

```bash
curl -s -H "Authorization: Bearer $TOKEN"   "$BASE_URL/admin/conversations?phoneNumber=%2B36123456789" | python3 -m json.tool
```

Returns each conversation with its incoming messages, generated responses,
timestamps and feedback (`positive` / `negative` / `none`).

**Metrics** — message counts, LLM latency, and the security counters:

```bash
curl -s -H "Authorization: Bearer $TOKEN" $BASE_URL/metrics | python3 -m json.tool
```

**Create a user** (admin only; password must pass the policy — 8+ chars, not a
common password):

```bash
curl -s -X POST $BASE_URL/auth/users \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"email":"viewer@example.com","password":"viewer12345","role":"viewer"}'
```

**Health** — the only endpoint needing no auth:

```bash
curl -s $BASE_URL/healthz
```

### Checking the access control works

```bash
curl -s -o /dev/null -w '%{http_code}\n' $BASE_URL/conversations          # 401
curl -s -o /dev/null -w '%{http_code}\n' $BASE_URL/metrics                # 401

VIEWER=$(curl -s -X POST $BASE_URL/auth/login -H "Content-Type: application/json" \
  -d '{"email":"viewer@example.com","password":"viewer12345"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

curl -s -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer $VIEWER" $BASE_URL/conversations              # 200
curl -s -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer $VIEWER" $BASE_URL/metrics                    # 403
```

`/metrics` is admin-gated because it exposes traffic volumes and failed-login
counts — a 401 without a token is deliberate, not a fault.

---

## 6. Design decisions

**Clean architecture with a strict dependency rule.** `domain` depends on
nothing, `application` only on `domain`, `infrastructure`/`interface` on both —
never the reverse. Ports are `Protocol`s in `app/application/ports/`; adapters
live in `app/infrastructure/` and are wired only in `app/main.py`. Swapping
`MockLlmClient` → `OpenAiLlmClient`, or SQLite → Postgres, touches no domain or
application code.

**No LLM call in the request path.** The webhook validates, persists, enqueues
and returns immediately, so Twilio's timeout is unaffected by model latency.
Work runs on an in-process queue keyed by phone number, keeping one user's
messages ordered without blocking the response.

**Compliance is a domain invariant, not a use-case check.**
`record_outbound_reply` raises if the conversation is opted out, so no single
buggy use case can message an unsubscribed user. Service messages (STOP
confirmation, HELP, crisis resources) use a separate `record_system_reply` that
deliberately bypasses it, because those must still be delivered.

**Optimistic locking, because the invariant alone isn't enough.** An LLM call
takes seconds; a STOP can land mid-flight, leaving the aggregate stale.
`Conversation` carries a `version` and the repository refuses stale writes.
`GenerateReply` re-loads afterwards and *drops* the reply on conflict — a missed
reply is recoverable, messaging an opted-out user is not. `SendReply` retries
instead, since its SMS is already sent. Chosen over pessimistic locking because
`SELECT … FOR UPDATE` held across a multi-second LLM call would pin a connection
per in-flight conversation.

**Topic scoping is not keyword-based.** For an e-learning product those aren't
interchangeable: coursework legitimately discusses drugs (pharmacology), weapons
and genocide (history), sex (biology, literature), hazardous chemistry. A
vocabulary filter blocks exactly the students who most need help. So the
deterministic layer stays narrow — crisis language, injection patterns,
operational harm requests — and intent judgement goes to an LLM classifier that
**fails open**. A dozen real academic questions are pinned as must-allow.

**Safeguarding overrides everything.** Self-harm and abuse disclosures route to
a support resource, never a scope refusal — answering "I can only help with your
coursework" to a student disclosing self-harm is the worst output this system
could produce. That path is deterministic (survives an LLM outage), tuned to
over-trigger, and overrides the STOP opt-out.

**Idempotency via unique index, not just a lookup.** Dedupe on `MessageSid` is
check-then-insert and therefore racy — providers retry, and retries overlap. The
unique index is the real guard; a losing write is treated as a duplicate rather
than a 500, which would trigger *another* retry.

**Password hashing off the event loop.** bcrypt at cost 12 is ~200ms of CPU;
inline it would stall every concurrent request and hand an attacker a cheap DoS
lever on an unauthenticated endpoint.

**Feedback ratings attach to a reply, not a conversation.** A student texts
`1`/`👍` (positive) or `0`/`👎` (negative) and the rating is stored on
the specific tutor answer it follows, so quality can be traced to an individual
response rather than an aggregate mood. It never reaches the model — a rating
is not a question — and only *tutor answers* are rateable: rating "Thanks —
noted" would say nothing about answer quality, so system messages carry an
`is_system` flag and are skipped.

The scheme is ambiguous by nature: `1` is also a fine answer to a maths
question. The rule is that a digit counts as a rating only when it directly
follows an *unrated* answer, and the acknowledgement text tells the student how
their digit was read — so sending it again registers as content. Accepted rather
than solved, because the brief specifies a bare `1`/`0`.

**Two LLM clients.** The tutor wants varied prose, the classifier one
deterministic word. Sharing a client would bill a one-word label at the tutor's
budget and leave a gating decision non-deterministic.

**Smaller calls:** two roles (`admin`/`viewer`) rather than a speculative
permission system · UUIDs generated in the domain, so entities are constructible
without a database · no `twilio` SDK (signature validation is ~15 lines of
stdlib `hmac`) · `bcrypt` directly instead of the unmaintained `passlib` · a
read model for listing conversations rather than hydrating every message to
report a count.

Security posture — JWT with a single-algorithm allowlist, signature validation,
rate limiting, prompt-injection defence — is covered in
[SECURITY.md](docs/SECURITY.md) against the OWASP Top 10.

---

## 7. Future improvements

**1. Retry failed SMS sends.** The clearest gap. A failed send leaves the
message at `queued` forever — never marked `failed`, never dead-lettered — so a
transient Twilio blip silently loses that reply, and `queued` is
indistinguishable from "in flight". Wants bounded retry with backoff for
retryable statuses and a terminal `failed` state for the rest.

**2. Move shared state out of process.** The rate limiter, message queue and
metrics are per-instance. Multi-instance needs Redis, a real broker behind the
existing `MessageQueue` port, and migrations as a separate deploy step.

**3. A moderation review queue.** Decisions are logged but not auditable.
Without somewhere for a human to review false positives and negatives there's no
feedback loop for tuning the rules — which is what keeps a scoped tutor usable.

**4. Human escalation for crisis events.** Today a disclosure sends resources
and logs. For a service used by minors, an automated reply is very likely not
sufficient on its own.

**5. Token-budget prompt windowing.** History is "last N messages". Fine at SMS
lengths, but a token budget is more correct as conversations grow.

**6. Real metrics and tracing.** In-process counters demonstrate the signal;
Prometheus and OpenTelemetry spans across webhook → queue → LLM → send would be
the production version.

⚠️ Before running this with real students, see the blocking items in
[NOTES.md](docs/NOTES.md) — a real crisis resource, an escalation route, and
minors/data-protection scope are decisions, not code.
