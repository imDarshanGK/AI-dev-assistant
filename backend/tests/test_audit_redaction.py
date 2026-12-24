import pytest

from app.services.audit import REDACTED, redact


@pytest.mark.parametrize(
    "key", ["api-key", "X-API-Key", "private_key", "private-key", "Cookie"]
)
def test_redact_masks_sensitive_key_names(key):
    assert redact({key: "abc"}) == {key: REDACTED}


def test_redact_keeps_ordinary_keys():
    assert redact({"email": "a@b.com"}) == {"email": "a@b.com"}
