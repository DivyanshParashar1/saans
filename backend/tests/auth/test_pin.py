import pytest

from saans.auth.pin import hash_pin, valid_pin, verify_pin


def test_hash_format_and_verify():
    h = hash_pin("1234", iterations=1000)
    scheme, iters, salt, digest = h.split("$")
    assert (scheme, iters) == ("pbkdf2", "1000") and salt and digest
    assert verify_pin("1234", h)
    assert not verify_pin("1235", h)


def test_salted():
    assert hash_pin("1234", iterations=1000) != hash_pin("1234", iterations=1000)


@pytest.mark.parametrize("bad", ["", "123", "12345", "abcd", "12 4"])
def test_invalid_pins(bad):
    assert not valid_pin(bad)
    with pytest.raises(ValueError):
        hash_pin(bad)


@pytest.mark.parametrize("stored", [None, "", "garbage", "bcrypt$1$a$b", "pbkdf2$x$y$z"])
def test_malformed_hash_never_verifies(stored):
    assert not verify_pin("1234", stored)
