"""パスワードの照合値の生成と照合（001-SPEC-02・001-SPEC-08）。

形式: scrypt$<log2 N>$<r>$<p>$<塩 base64>$<値 base64>
"""

import base64
import binascii
import hashlib
import hmac
import secrets

MAX_PASSWORD_LENGTH = 1024
DEFAULT_LOG_N = 17
_R = 8
_P = 1
_SALT_BYTES = 16
_DKLEN = 32


def _derive(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    n = 2**log_n
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=_DKLEN,
        maxmem=128 * n * r * 2 + 1024 * 1024,
    )


def hash_password(password: str, *, log_n: int = DEFAULT_LOG_N) -> str:
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = _derive(password, salt, log_n, _R, _P)
    return "$".join(
        [
            "scrypt",
            str(log_n),
            str(_R),
            str(_P),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        ]
    )


def verify_password(password: str, stored: str) -> bool:
    if len(password) > MAX_PASSWORD_LENGTH:
        return False
    try:
        scheme, log_n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = (
            base64.b64decode(salt, validate=True),
            base64.b64decode(digest, validate=True),
        )
        actual = _derive(password, expected[0], int(log_n), int(r), int(p))
    except (ValueError, binascii.Error):
        return False
    return hmac.compare_digest(actual, expected[1])


def generate_secret() -> str:
    return secrets.token_urlsafe(32)
