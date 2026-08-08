import re
from dataclasses import dataclass

_E164_PATTERN = re.compile(r"^\+[1-9]\d{1,14}$")


@dataclass(frozen=True, slots=True)
class PhoneNumber:
    """A phone number in E.164 format, e.g. +15551234567."""

    value: str

    def __post_init__(self) -> None:
        if not _E164_PATTERN.match(self.value):
            raise ValueError(f"Invalid E.164 phone number: {self.value!r}")

    def __str__(self) -> str:
        return self.value
