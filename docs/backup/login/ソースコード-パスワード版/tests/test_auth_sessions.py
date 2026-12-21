"""セッション（001-SPEC-10、001-SPEC-11、001-AC-06-01）。"""

import hashlib

import pytest

from assethub.auth.sessions import SessionStore, sign_token, unsign_token
from assethub.db import connect, init_db

SECRET = "x" * 43


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "t.db"
    init_db(path)
    c = connect(path)
    yield c
    c.close()


@pytest.fixture
def store(conn, fake_clock):
    return SessionStore(conn, fake_clock)


def rows(conn):
    return conn.execute("SELECT * FROM session").fetchall()


def test_spec11_create_stores_only_hash(store, conn):
    token = store.create()
    assert len(token) >= 43  # 32 バイトの乱数
    [row] = rows(conn)
    assert row["token_hash"] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in row["token_hash"]


def test_spec11_tokens_are_unique(store):
    assert store.create() != store.create()


def test_spec11_valid_token_is_accepted(store):
    assert store.touch(store.create()) is True


def test_spec11_unknown_token_is_rejected(store):
    assert store.touch("nonexistent") is False


def test_spec11_13_days_23h_59m_59s_is_valid(store, fake_clock):
    token = store.create()
    fake_clock.advance(days=14, seconds=-1)
    assert store.touch(token) is True


def test_spec11_exactly_14_days_is_expired(store, fake_clock):
    token = store.create()
    fake_clock.advance(days=14)
    assert store.touch(token) is False


def test_spec11_touch_extends_expiry(store, fake_clock):
    token = store.create()
    fake_clock.advance(days=10)
    assert store.touch(token) is True
    fake_clock.advance(days=10)  # 作成から 20 日、最終操作から 10 日
    assert store.touch(token) is True


def test_spec11_failed_touch_does_not_extend(store, fake_clock, conn):
    token = store.create()
    fake_clock.advance(days=14)
    store.touch(token)
    [row] = rows(conn)
    assert row["last_seen_at"] == row["created_at"]


# 001-AC-06-01
def test_ac06_01_deleted_session_cannot_be_used(store):
    token = store.create()
    store.delete(token)
    assert store.touch(token) is False


def test_spec10_delete_unknown_token_does_not_fail(store):
    store.delete("nonexistent")


def test_spec10_delete_only_target(store):
    a, b = store.create(), store.create()
    store.delete(a)
    assert store.touch(b) is True


def test_spec11_purge_removes_only_expired(store, fake_clock, conn):
    old = store.create()
    fake_clock.advance(days=14)
    new = store.create()
    assert store.purge_expired() == 1
    assert len(rows(conn)) == 1
    assert store.touch(new) is True
    assert store.touch(old) is False


def test_spec11_session_survives_reconnect(tmp_path, fake_clock):
    path = tmp_path / "t.db"
    init_db(path)
    c1 = connect(path)
    token = SessionStore(c1, fake_clock).create()
    c1.close()
    c2 = connect(path)
    assert SessionStore(c2, fake_clock).touch(token) is True
    c2.close()


def test_spec11_cookie_roundtrip():
    value = sign_token("abc", SECRET)
    assert value.startswith("abc.")
    assert unsign_token(value, SECRET) == "abc"


def test_spec11_cookie_tampered_token_is_rejected():
    sig = sign_token("abc", SECRET).split(".", 1)[1]
    assert unsign_token(f"abd.{sig}", SECRET) is None


def test_spec11_cookie_tampered_signature_is_rejected():
    value = sign_token("abc", SECRET)
    assert unsign_token(value[:-1] + ("A" if value[-1] != "A" else "B"), SECRET) is None


def test_spec11_cookie_signed_with_other_secret_is_rejected():
    assert unsign_token(sign_token("abc", "y" * 43), SECRET) is None


@pytest.mark.parametrize("bad", ["", "abc", ".", "abc.", ".sig", "a.b.c"])
def test_spec11_cookie_malformed_is_rejected(bad):
    assert unsign_token(bad, SECRET) is None


def test_spec11_cookie_with_urlsafe_token_roundtrip(store):
    token = store.create()
    assert unsign_token(sign_token(token, SECRET), SECRET) == token
