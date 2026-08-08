# Open questions & assumptions

Per `Plan.md` section 9 — the Notion spec was not available while implementing,
so these are the assumptions made. Resolve against the real spec if it conflicts.

- **Twilio sandbox credentials**: none provided. `TwilioSmsProvider` is implemented
  against Twilio's real API shape, but with no `TWILIO_AUTH_TOKEN` set, signature
  validation is skipped (with a logged warning) so the flow is testable via
  `scripts/simulate_sms.sh` without real credentials.
- **OpenAI model**: defaulting to `gpt-4o-mini` per the plan's own default, via
  `OPENAI_MODEL` env var. `MockLlmClient` is the default (`LLM_PROVIDER=mock`).
- **Conversation history windowing**: implemented as "last N messages"
  (`CONVERSATION_HISTORY_WINDOW`, default 10), not a token-budget policy — simpler
  and sufficient for SMS-length messages. Can be swapped for token counting in
  `app/application/services/prompt_builder.py` without touching use cases.
- **Role-protected endpoints**: two roles (`admin`, `viewer`) as specified.
  `viewer` can read conversations; `admin` can additionally manage users and
  conversations. Webhooks are exempt (Twilio signature instead of JWT).
- **Endpoints beyond webhook + conversations**: added `/auth/login`,
  `/auth/users` (admin-only, create user), and `/healthz`. No separate metrics
  endpoint added beyond structured logs/counters (Phase 5) unless the spec
  requires one.
- **Allowed subjects**: a generic secondary-school subject list is used as the
  default (`ALLOWED_SUBJECTS`). The real curriculum scope is a product decision
  and should replace it.

---

## ⚠️ Blocking items before any real deployment

These are not code TODOs — they are decisions the operator must make, and the
system should not go live with students without them.

1. **`CRISIS_RESOURCE_TEXT` must be set to a real safeguarding resource.**
   The built-in fallback deliberately names no helpline, because a wrong or
   out-of-region number is worse than a generic "talk to a trusted adult".
   It needs to match the jurisdiction and age group actually served.
2. **The crisis path needs a human escalation route.** Right now a disclosure
   sends an automated resource message and is logged — nothing notifies a
   safeguarding lead. For a service used by minors, an automated reply is
   very likely not sufficient on its own; confirm the policy with whoever owns
   safeguarding, and wire an alert if required.
3. **Age of the user base is unknown to this codebase.** If under-18s are in
   scope, data retention, parental-consent and safeguarding-reporting duties
   (COPPA / GDPR-K / local equivalents) apply to the stored conversation
   history and none of that is implemented here.
4. **Moderation decisions are logged but not reviewable.** There's no queue for
   a human to audit false positives/negatives. That's the main feedback loop
   for tuning the rules, and it doesn't exist yet.
