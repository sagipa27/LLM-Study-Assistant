#!/usr/bin/env python
"""Fails if .env.example contains a real value for any secret-bearing key.

.env.example is committed; .env is not. Pasting a live credential into the
template is a one-keystroke mistake that puts it in git history permanently,
and history rewriting is the only cure. This makes the mistake loud instead.

Wired into .pre-commit-config.yaml.
"""

import pathlib
import sys

TEMPLATE = pathlib.Path(__file__).resolve().parent.parent / ".env.example"

# Keys whose values must always be empty in the template.
SECRET_KEYS = {
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_API_KEY_SID",
    "TWILIO_API_KEY_SECRET",
    "OPENAI_API_KEY",
}

# Keys that carry a deliberate dev placeholder — flagged only if the value looks
# like a real credential rather than the documented placeholder.
PLACEHOLDER_KEYS = {
    "JWT_SECRET": "dev-secret-change-me-please-use-something-longer-in-prod",
    "ADMIN_PASSWORD": "admin1234",
}


def main() -> int:
    if not TEMPLATE.exists():
        print(f"{TEMPLATE} not found", file=sys.stderr)
        return 1

    problems: list[str] = []
    for lineno, raw in enumerate(TEMPLATE.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()

        if key in SECRET_KEYS and value:
            problems.append(f"  {TEMPLATE.name}:{lineno}  {key} must be empty (found a value)")
        elif key in PLACEHOLDER_KEYS and value != PLACEHOLDER_KEYS[key]:
            problems.append(
                f"  {TEMPLATE.name}:{lineno}  {key} should stay as the documented "
                f"placeholder, not a real value"
            )

    if problems:
        print("Secret-looking values found in the committed env template:\n", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        print(
            "\nPut real credentials in .env (gitignored), not .env.example.\n"
            "If one was already committed, rotate it — removing it from the file "
            "does not remove it from git history.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
