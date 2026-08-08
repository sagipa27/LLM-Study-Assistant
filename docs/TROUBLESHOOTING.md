# Troubleshooting

Symptoms first. Most of these were hit while building this against a real
Twilio trial account.

## Login returns 401 under Docker but works locally

A CRLF `.env`. `docker compose` passes `env_file` values through verbatim, so a
file authored on Windows yields `ADMIN_PASSWORD=admin1234\r` — the admin is
seeded with a password containing a carriage return and the one you type never
matches.

```bash
file .env                 # should NOT say "with CRLF line terminators"
sed -i 's/\r$//' .env
```

`.gitattributes` forces LF on checkout and `Settings` strips whitespace
defensively. The same hazard breaks `scripts/*.sh` inside the container, where
`#!/bin/sh\r` is reported as a missing *interpreter* rather than a missing
carriage return.

## Changing `ADMIN_PASSWORD` has no effect

The admin is seeded only when no user exists, and the volume survives
`docker compose down`. Use `docker compose down -v`.

## `docker compose up` exits at the seed step

`ADMIN_PASSWORD` must satisfy the password policy (8+ characters, not a common
password), or `seed_admin` raises and the entrypoint aborts before the API
starts.

## No reply to an ordinary message

The conversation is probably opted out from an earlier `STOP` — that's the
opt-out working, not a fault. `scripts/simulate_sms.sh` warns when this is the
case. Send `START` to resubscribe.

## A reply is generated but never arrives

Check the status via `GET /conversations/{id}/messages`. A failed send leaves
the message at `queued`; failed sends are not retried (see *Future
improvements* in the README).

## "Twilio not fully configured — using ConsoleSmsProvider"

The warning names the empty variables. Usual cause: `.env` overwritten by
`cp .env.example .env` — use `cp -n`. Restart after editing `.env`.

## Webhook returns 403 "Invalid Twilio signature"

Either an unsigned request (use `scripts/simulate_sms.sh`, which signs
automatically), or you're behind a tunnel without `TRUST_PROXY_HEADERS=true`.

## Twilio rejects the send

Failures are logged with the error code and a docs link.

| Code | Meaning | Fix |
|---|---|---|
| **21608** | Destination not verified (trial) | Add under Verified Caller IDs |
| **21606** | `From` not valid/SMS-capable | Usually a missing `+` — caught at startup now |
| **21612 / 21408** | Can't route to that destination | **Not config-fixable** — use a number in the destination country, or `REPLY_MODE=twiml` |
| **HTTP 401** | Credentials rejected | Wrong key/secret |
| **HTTP 422** | Authenticated, payload refused | Read the code in the body — usually 21608 |

A **422 is good news**: authentication worked, only the payload was refused.

Cross-border A2P (e.g. a `+49` number texting a `+34` handset) is restricted in
many markets regardless of verification. `REPLY_MODE=twiml` sidesteps this
entirely — there is no outbound API call to reject.

## Twilio 400 "Invalid template name"

The current free trial only lets the **REST API** send pre-approved template
messages — the console's "Try out SMS" panel has a *Select a template* dropdown
and generates `Body=sms_appointment_reminders`, a template identifier rather
than free text. Arbitrary generated text is refused, so `REPLY_MODE=async`
cannot deliver a tutor's answer on a trial account.

`REPLY_MODE=twiml` is unaffected: the reply is returned in the webhook response
and Twilio delivers it as a reply to a user-initiated message, with no outbound
API send to restrict. Combined with ngrok (so Twilio can reach the webhook),
this is the way to see a real generated answer arrive on a handset with a free
account.

Note this error only appears once authentication actually succeeds. A wrong or
mismatched credential fails earlier with 401/422, so reaching a 400 is itself a
sign the credentials are right.

## ngrok: "authentication failed"

ngrok needs a free account: `ngrok config add-authtoken <token>`.

Also note ngrok forwards to whatever already listens on :8000 — if you're
running Docker, don't start a second server alongside it.

## I committed a credential

Rotate it. Removing it from the file does not remove it from git history. The
pre-commit guard prevents this for `.env.example`, but only after
`pre-commit install`.
