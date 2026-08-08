#!/bin/sh
# Posts a fake Twilio inbound-SMS webhook payload to a running instance.
#
# If TWILIO_AUTH_TOKEN is available (from the environment or .env) the request is
# signed with Twilio's real algorithm, so this keeps working once you configure
# real credentials — signature validation is active from that point on, and an
# unsigned request is correctly rejected with 403. With no token configured the
# server skips validation, so an unsigned POST is fine.
#
# Set MY_NUMBER in .env to your own verified mobile and the reply comes to your
# phone; otherwise a dummy sender is used and the outbound leg is rejected by
# Twilio (trial accounts only message verified numbers).
#
# Usage:
#   ./scripts/simulate_sms.sh "Hello!"
#   ./scripts/simulate_sms.sh "STOP"
#   FROM=+15551234567 ./scripts/simulate_sms.sh "Hi"     # override for one run

set -e

BASE_URL="${BASE_URL:-http://localhost:8000}"

# Reads a key from .env unless it's already set in the environment.
from_env() {
    _key="$1"
    _current=$(printenv "$_key" 2>/dev/null || true)
    if [ -n "$_current" ]; then
        printf '%s' "$_current"
    elif [ -f .env ]; then
        sed -n "s/^$_key=//p" .env | tr -d '\r'
    fi
}

MY_NUMBER="$(from_env MY_NUMBER)"
TWILIO_FROM_NUMBER="$(from_env TWILIO_FROM_NUMBER)"
TWILIO_AUTH_TOKEN="$(from_env TWILIO_AUTH_TOKEN)"

# This simulates the INBOUND leg, so the roles are from the student's point of
# view: FROM is the student's handset, TO is the Twilio service number they
# texted. The reply then travels the other way, back to FROM — which is why
# FROM must be a number you can actually receive on.
FROM="${FROM:-${MY_NUMBER:-+15551234567}}"
TO="${TO:-${TWILIO_FROM_NUMBER:-+15559999999}}"
BODY="${1:-Hello!}"
MESSAGE_SID="SM$(date +%s)$$"
URL="$BASE_URL/webhooks/sms"

SIGNATURE_HEADER=""
if [ -n "$TWILIO_AUTH_TOKEN" ]; then
    # Twilio's scheme: URL + each param as key||value, sorted by key, then
    # HMAC-SHA1 with the auth token, base64-encoded. Params here sort to
    # Body, From, MessageSid, To.
    DATA="${URL}Body${BODY}From${FROM}MessageSid${MESSAGE_SID}To${TO}"
    SIGNATURE=$(printf '%s' "$DATA" \
        | openssl dgst -sha1 -hmac "$TWILIO_AUTH_TOKEN" -binary \
        | openssl base64)
    SIGNATURE_HEADER="X-Twilio-Signature: $SIGNATURE"
    echo "POST $URL  (signed)  From=$FROM  To=$TO  Body=\"$BODY\""
else
    echo "POST $URL  (unsigned — no TWILIO_AUTH_TOKEN set)  From=$FROM  To=$TO  Body=\"$BODY\""
fi

if [ -n "$SIGNATURE_HEADER" ]; then
    curl -sS -X POST "$URL" -H "$SIGNATURE_HEADER" \
        --data-urlencode "From=$FROM" \
        --data-urlencode "To=$TO" \
        --data-urlencode "Body=$BODY" \
        --data-urlencode "MessageSid=$MESSAGE_SID"
else
    curl -sS -X POST "$URL" \
        --data-urlencode "From=$FROM" \
        --data-urlencode "To=$TO" \
        --data-urlencode "Body=$BODY" \
        --data-urlencode "MessageSid=$MESSAGE_SID"
fi

echo

# ---------------------------------------------------------------------------
# Show what the backend actually did with it.
#
# The reply is produced asynchronously (the webhook returns immediately, by
# design), so poll briefly rather than reading straight away — otherwise you
# race the worker and see the inbound message with no reply yet.
#
# Best-effort: this needs the admin credentials from .env and a reachable API.
# If anything is missing we print the manual commands instead of failing, since
# the SMS itself has already been delivered successfully by this point.
# ---------------------------------------------------------------------------
ADMIN_EMAIL="$(from_env ADMIN_EMAIL)"
ADMIN_PASSWORD="$(from_env ADMIN_PASSWORD)"

TOKEN=""
if [ -n "$ADMIN_EMAIL" ] && [ -n "$ADMIN_PASSWORD" ]; then
    TOKEN=$(curl -s -X POST "$BASE_URL/auth/login" \
        -H "Content-Type: application/json" \
        -d "{\"email\":\"$ADMIN_EMAIL\",\"password\":\"$ADMIN_PASSWORD\"}" \
        | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')
fi

if [ -z "$TOKEN" ]; then
    echo "Sent. Could not log in as $ADMIN_EMAIL to display the result — check it"
    echo "manually once the API is up:"
    echo
    echo "  TOKEN=\$(curl -s -X POST $BASE_URL/auth/login \\"
    echo "    -H 'Content-Type: application/json' \\"
    echo "    -d '{\"email\":\"$ADMIN_EMAIL\",\"password\":\"<password>\"}' \\"
    echo "    | sed -n 's/.*\"access_token\":\"\\([^\"]*\\)\".*/\\1/p')"
    echo "  curl -H \"Authorization: Bearer \$TOKEN\" $BASE_URL/conversations"
    exit 0
fi

CONVERSATION_ID=""
CONVERSATION_ROW=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
    CONVERSATION_ROW=$(curl -s -H "Authorization: Bearer $TOKEN" \
        "$BASE_URL/conversations?limit=100" \
        | tr '{' '\n' \
        | grep -F "\"phone_number\":\"$FROM\"" \
        | head -1)
    CONVERSATION_ID=$(printf '%s' "$CONVERSATION_ROW" | sed -n 's/.*"id":"\([^"]*\)".*/\1/p')
    [ -n "$CONVERSATION_ID" ] && break
    sleep 1
done

STATUS=$(printf '%s' "$CONVERSATION_ROW" | sed -n 's/.*"status":"\([^"]*\)".*/\1/p')
if [ "$STATUS" = "opted_out" ]; then
    echo
    echo "  ⚠ This conversation is OPTED OUT (an earlier STOP)."
    echo "    Ordinary messages are recorded but deliberately get no reply."
    echo "    Send START to resubscribe:  ./scripts/simulate_sms.sh \"START\""
fi

if [ -z "$CONVERSATION_ID" ]; then
    echo "Sent, but no conversation found for $FROM yet. Try:"
    echo "  curl -H \"Authorization: Bearer \$TOKEN\" $BASE_URL/conversations"
    exit 0
fi

# Wait for the worker to append the reply.
#
# The condition is "the LAST message is outbound", not "an outbound exists":
# any conversation with history already contains outbound messages, so the
# looser check returns immediately and prints the exchange before the reply has
# been generated — making a working system look broken.
#
# An opted-out conversation never gets a reply, so don't wait at all there.
#
# 40s, not 15: with LLM_PROVIDER=openai and topic scoping on there are two model
# calls per message, each with its own timeout and retries. Timing out early
# prints a stale snapshot in which the reply is simply missing — which reads as
# a failure when the reply is merely still in flight.
REPLY_READY=""
for _ in $(seq 1 40); do
    MESSAGES=$(curl -s -H "Authorization: Bearer $TOKEN" \
        "$BASE_URL/conversations/$CONVERSATION_ID/messages?limit=100")
    [ "$STATUS" = "opted_out" ] && break
    LAST_DIRECTION=$(printf '%s' "$MESSAGES" | tr '{' '\n' | grep -F '"direction"' \
        | tail -1 | sed -n 's/.*"direction":"\([^"]*\)".*/\1/p')
    if [ "$LAST_DIRECTION" = "outbound" ]; then
        REPLY_READY=1
        break
    fi
    sleep 1
done

# Only the tail: a conversation accumulates, and printing all of it buries the
# exchange you just triggered.
echo "Conversation $CONVERSATION_ID (latest exchange):"
echo "$MESSAGES" \
    | tr '{' '\n' \
    | grep -F '"direction"' \
    | sed -n 's/.*"direction":"\([^"]*\)".*"body":"\([^"]*\)".*"status":"\([^"]*\)".*/  [\1 \/ \3] \2/p' \
    | tail -4

# Judge only the newest reply. Checking whether *any* outbound is queued means
# one historical failure (say, from a period when Twilio was misconfigured)
# warns forever, even once sending has been working again for a while.
LATEST_OUTBOUND_STATUS=$(printf '%s' "$MESSAGES" | tr '{' '\n' \
    | grep -F '"direction":"outbound"' | tail -1 \
    | sed -n 's/.*"status":"\([^"]*\)".*/\1/p')

if [ -z "$REPLY_READY" ] && [ "$STATUS" != "opted_out" ]; then
    echo
    echo "  NOTE: no reply yet after 40s — it may still be generating."
    echo "        Re-run the messages query shortly, or check the API logs."
elif [ "$LATEST_OUTBOUND_STATUS" = "queued" ]; then
    echo
    echo "  NOTE: the latest reply is still 'queued', so the send was rejected"
    echo "        (check the API logs for the Twilio error code). Failed sends"
    echo "        are not currently retried."
fi

echo
echo "Full detail:"
echo "  curl -H \"Authorization: Bearer \$TOKEN\" $BASE_URL/conversations/$CONVERSATION_ID/messages"
