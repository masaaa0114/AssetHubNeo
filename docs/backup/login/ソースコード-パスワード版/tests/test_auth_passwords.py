"""パスワードの照合（001-SPEC-02・001-SPEC-08）。"""

import base64

import pytest

from assethub.auth import passwords


def test_spec02_hash_has_scrypt_format_and_default_params():
    stored = passwords.hash_password("correct horse")
    scheme, log_n, r, p, salt, digest = stored.split("$")
    assert (scheme, log_n, r, p) == ("scrypt", "17", "8", "1")
    assert len(base64.b64decode(salt)) == 16
    assert len(base64.b64decode(digest)) == 32


def test_spec02_plaintext_is_not_in_stored_value():
    stored = passwords.hash_password("s3cret-plain-text", log_n=10)
    assert "s3cret-plain-text" not in stored


def test_spec02_same_password_gives_different_salts():
    a = passwords.hash_password("same", log_n=10)
    b = passwords.hash_password("same", log_n=10)
    assert a != b


def test_spec08_correct_password_verifies():
    stored = passwords.hash_password("pass word", log_n=10)
    assert passwords.verify_password("pass word", stored) is True


@pytest.mark.parametrize("attempt", ["wrong", "", "pass word "])
def test_spec08_wrong_or_empty_password_fails(attempt):
    stored = passwords.hash_password("pass word", log_n=10)
    assert passwords.verify_password(attempt, stored) is False


def test_spec08_1024_chars_is_accepted():
    pw = "a" * 1024
    stored = passwords.hash_password(pw, log_n=10)
    assert passwords.verify_password(pw, stored) is True


def test_spec08_over_1024_chars_fails_without_computing(monkeypatch):
    stored = passwords.hash_password("a" * 1024, log_n=10)

    def boom(*args, **kwargs):
        raise AssertionError("scrypt を呼んではいけない")

    monkeypatch.setattr(passwords.hashlib, "scrypt", boom)
    assert passwords.verify_password("a" * 1025, stored) is False


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "plain",
        "scrypt$x$8$1$AAAA$AAAA",
        "scrypt$10$8$1$!!$!!",
        "md5$10$8$1$AA==$AA==",
    ],
)
def test_spec02_malformed_stored_value_fails_closed(stored):
    assert passwords.verify_password("anything", stored) is False


def test_spec02_generate_secret_is_long_and_unique():
    a = passwords.generate_secret()
    b = passwords.generate_secret()
    assert a != b
    assert len(a) >= 43
