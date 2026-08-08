import pytest

from app.domain.shared.phone_number import PhoneNumber


def test_accepts_valid_e164():
    assert str(PhoneNumber("+15551234567")) == "+15551234567"


@pytest.mark.parametrize(
    "raw",
    ["5551234567", "+0551234567", "not-a-number", "+", "", "+1234567890123456"],
)
def test_rejects_invalid_e164(raw):
    with pytest.raises(ValueError):
        PhoneNumber(raw)


def test_equality_by_value():
    assert PhoneNumber("+15551234567") == PhoneNumber("+15551234567")
