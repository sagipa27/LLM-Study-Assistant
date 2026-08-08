#!/bin/sh
# End-to-end smoke test: answers "is this actually working?" with a pass/fail
# list instead of logs you have to interpret.
#
# Exercises the real HTTP surface — no test doubles — so it verifies the wiring
# that unit tests deliberately don't: config, migrations, auth, the worker, and
# the SMS provider that's actually configured.
#
#   ./scripts/verify.sh
#   BASE_URL=http://localhost:8000 ./scripts/verify.sh
#
# Exit code 0 if everything passed, 1 otherwise (so CI can use it).

BASE_URL="${BASE_URL:-http://localhost:8000}"

PASS=0
FAIL=0
WARN=0

ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; PASS=$((PASS + 1)); }
bad()  { printf '  \033[31m✗\033[0m %s\n' "$1"; FAIL=$((FAIL + 1)); }
warn() { printf '  \033[33m!\033[0m %s\n' "$1"; WARN=$((WARN + 1)); }
info() { printf '    %s\n' "$1"; }

from_env() {
    _current=$(printenv "$1" 2>/dev/null || true)
    if [ -n "$_current" ]; then printf '%s' "$_current"
    elif [ -f .env ]; then sed -n "s/^$1=//p" .env | tr -d '\r'; fi
}

json_field() { sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p"; }

# A fresh number per run, so prior opt-out state can't affect the result.
TEST_FROM="+1555${$}$(date +%S)"
TEST_FROM=$(printf '%s' "$TEST_FROM" | cut -c1-15)
TWILIO_AUTH_TOKEN="$(from_env TWILIO_AUTH_TOKEN)"
TWILIO_FROM_NUMBER="$(from_env TWILIO_FROM_NUMBER)"
ADMIN_EMAIL="$(from_env ADMIN_EMAIL)"
ADMIN_PASSWORD="$(from_env ADMIN_PASSWORD)"
TEST_TO="${TWILIO_FROM_NUMBER:-+15559999999}"

post_webhook() {
    _body="$1"
    _sid="SMVERIFY$(date +%s)$$$2"
    if [ -n "$TWILIO_AUTH_TOKEN" ]; then
        _data="${BASE_URL}/webhooks/smsBody${_body}From${TEST_FROM}MessageSid${_sid}To${TEST_TO}"
        _sig=$(printf '%s' "$_data" \
            | openssl dgst -sha1 -hmac "$TWILIO_AUTH_TOKEN" -binary | openssl base64)
        curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE_URL/webhooks/sms" \
            -H "X-Twilio-Signature: $_sig" \
            --data-urlencode "From=$TEST_FROM" --data-urlencode "To=$TEST_TO" \
            --data-urlencode "Body=$_body" --data-urlencode "MessageSid=$_sid"
    else
        curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE_URL/webhooks/sms" \
            --data-urlencode "From=$TEST_FROM" --data-urlencode "To=$TEST_TO" \
            --data-urlencode "Body=$_body" --data-urlencode "MessageSid=$_sid"
    fi
}

echo
echo "Verifying $BASE_URL"
echo

# ---------------------------------------------------------------- 1. reachable
echo "API"
if [ "$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$BASE_URL/healthz")" = "200" ]; then
    ok "responding on /healthz"
else
    bad "not responding on /healthz — is it running?"
    info "docker compose up --build"
    echo; exit 1
fi

# --------------------------------------------------------------------- 2. auth
echo
echo "Auth"
TOKEN=$(curl -s -X POST "$BASE_URL/auth/login" -H "Content-Type: application/json" \
    -d "{\"email\":\"$ADMIN_EMAIL\",\"password\":\"$ADMIN_PASSWORD\"}" | json_field access_token)
if [ -n "$TOKEN" ]; then
    ok "admin login ($ADMIN_EMAIL)"
else
    bad "admin login failed for '$ADMIN_EMAIL'"
    info "Seeded only when no user exists: docker compose down -v && docker compose up"
    info "A CRLF .env also breaks this — see README troubleshooting"
    echo; exit 1
fi

if [ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE_URL/conversations")" = "401" ]; then
    ok "unauthenticated requests rejected"
else
    bad "unauthenticated request was NOT rejected"
fi

# ------------------------------------------------------------------ 3. webhook
echo
echo "Inbound webhook"
CODE=$(post_webhook "Explain photosynthesis" a)
if [ "$CODE" = "200" ]; then
    [ -n "$TWILIO_AUTH_TOKEN" ] && ok "accepted a signed webhook" || ok "accepted a webhook (unsigned; no auth token set)"
elif [ "$CODE" = "403" ]; then
    bad "webhook rejected the signature (403)"
    info "Behind a tunnel? set TRUST_PROXY_HEADERS=true and restart"
else
    bad "webhook returned HTTP $CODE"
fi

if [ -n "$TWILIO_AUTH_TOKEN" ]; then
    UNSIGNED=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE_URL/webhooks/sms" \
        --data-urlencode "From=$TEST_FROM" --data-urlencode "To=$TEST_TO" \
        --data-urlencode "Body=x" --data-urlencode "MessageSid=SMUNSIGNED$$")
    [ "$UNSIGNED" = "403" ] && ok "unsigned webhook rejected" \
                            || bad "unsigned webhook was accepted (HTTP $UNSIGNED) — validation is off"
fi

# ------------------------------------------------------- 4. the worker replied
echo
echo "Reply pipeline"
CONV=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
    CONV=$(curl -s -H "Authorization: Bearer $TOKEN" "$BASE_URL/conversations?limit=100" \
        | tr '{' '\n' | grep -F "\"phone_number\":\"$TEST_FROM\"" | head -1)
    [ -n "$CONV" ] && break
    sleep 1
done

if [ -z "$CONV" ]; then
    bad "inbound message was not persisted"
    echo; exit 1
fi
ok "inbound message persisted"

CONV_ID=$(printf '%s' "$CONV" | json_field id)
MESSAGES=""
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    MESSAGES=$(curl -s -H "Authorization: Bearer $TOKEN" \
        "$BASE_URL/conversations/$CONV_ID/messages?limit=100")
    printf '%s' "$MESSAGES" | grep -q '"direction":"outbound"' && break
    sleep 1
done

OUTBOUND=$(printf '%s' "$MESSAGES" | tr '{' '\n' | grep -F '"direction":"outbound"' | tail -1)
if [ -z "$OUTBOUND" ]; then
    bad "no reply was generated (worker or LLM problem)"
    info "docker compose logs --tail=50 api"
else
    ok "reply generated"
    STATUS=$(printf '%s' "$OUTBOUND" | json_field status)
    TWILIO_LIVE=""
    [ -n "$(from_env TWILIO_ACCOUNT_SID)" ] && [ -n "$TWILIO_FROM_NUMBER" ] && TWILIO_LIVE=1

    case "$STATUS" in
        sent|delivered)
            ok "reply handed to the SMS provider (status=$STATUS)"
            ;;
        queued)
            if [ -n "$TWILIO_LIVE" ]; then
                # Expected: this check uses a synthetic number, which a real
                # Twilio account refuses (unverified on trial / unroutable).
                # Flagging it as a failure would make the whole check cry wolf.
                ok "reply generated and queued for sending"
                info "Not delivered, because $TEST_FROM is a synthetic test number"
                info "that Twilio won't accept. To prove real delivery, use your"
                info "verified handset: ./scripts/simulate_sms.sh \"Hello\""
            else
                bad "reply stuck at 'queued' with the console provider — it should"
                bad "never fail to 'send'. Check: docker compose logs --tail=50 api"
            fi
            ;;
        failed)
            bad "reply marked failed"
            ;;
        *)
            warn "unexpected reply status '$STATUS'"
            ;;
    esac
fi

# ------------------------------------------------------------- 5. compliance
echo
echo "Compliance keywords"
post_webhook "STOP" b >/dev/null
sleep 2
ST=$(curl -s -H "Authorization: Bearer $TOKEN" "$BASE_URL/conversations?limit=100" \
    | tr '{' '\n' | grep -F "\"phone_number\":\"$TEST_FROM\"" | json_field status)
[ "$ST" = "opted_out" ] && ok "STOP opts the user out" || bad "STOP did not opt out (status=$ST)"

post_webhook "START" c >/dev/null
sleep 2
ST=$(curl -s -H "Authorization: Bearer $TOKEN" "$BASE_URL/conversations?limit=100" \
    | tr '{' '\n' | grep -F "\"phone_number\":\"$TEST_FROM\"" | json_field status)
[ "$ST" = "active" ] && ok "START resubscribes" || bad "START did not resubscribe (status=$ST)"

# ------------------------------------------------------------ 6. configuration
echo
echo "Active configuration"
if [ -n "$(from_env TWILIO_ACCOUNT_SID)" ] && [ -n "$TWILIO_FROM_NUMBER" ]; then
    info "SMS: Twilio ($TWILIO_FROM_NUMBER) — replies are really sent"
else
    info "SMS: console provider — replies are logged, not sent"
fi
SCOPING="$(from_env TOPIC_SCOPING_ENABLED)"
if [ "$(from_env LLM_PROVIDER)" = "openai" ]; then
    if [ "$SCOPING" = "true" ]; then
        info "LLM: OpenAI ($(from_env OPENAI_MODEL)) — topic scoping ON (off-topic refused)"
    else
        info "LLM: OpenAI ($(from_env OPENAI_MODEL)) — answers any subject"
    fi
else
    info "LLM: mock — canned replies; topic scoping inert whatever it is set to"
fi
[ -n "$(from_env TWILIO_AUTH_TOKEN)" ] \
    && info "Webhooks: signature validation ON" \
    || info "Webhooks: signature validation OFF (no auth token)"

# ---------------------------------------------------------------- summary
echo
printf '%s passed' "$PASS"
[ "$WARN" -gt 0 ] && printf ', %s warning(s)' "$WARN"
[ "$FAIL" -gt 0 ] && printf ', %s FAILED' "$FAIL"
echo
echo

[ "$FAIL" -eq 0 ] || exit 1
exit 0
