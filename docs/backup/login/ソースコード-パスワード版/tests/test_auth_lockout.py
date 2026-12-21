"""ログイン失敗の制限（001-SPEC-09、001-AC-05-01、001-AC-05-02、001-AC-05-03）。"""

import sqlite3

import pytest

from assethub.auth.lockout import LoginThrottle
from assethub.db import connect, init_db


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "t.db"
    init_db(path)
    return path


@pytest.fixture
def conn(db_path):
    c = connect(db_path)
    yield c
    c.close()


def fail_times(throttle, n):
    for _ in range(n):
        throttle.record_failure()


# 001-AC-05-01
def test_ac05_01_not_locked_initially(conn, fake_clock):
    assert LoginThrottle(conn, fake_clock).is_locked() is False


def test_ac05_01_locked_after_five_failures(conn, fake_clock):
    t = LoginThrottle(conn, fake_clock)
    fail_times(t, 4)
    assert t.is_locked() is False
    t.record_failure()
    assert t.is_locked() is True


def test_ac05_02_success_after_four_failures_resets_to_zero(conn, fake_clock):
    t = LoginThrottle(conn, fake_clock)
    fail_times(t, 4)
    t.reset()
    row = conn.execute("SELECT failed_count FROM login_failure WHERE id = 1").fetchone()
    assert row["failed_count"] == 0
    fail_times(t, 4)
    assert t.is_locked() is False


def test_ac05_03_boundary_14m59s_locked_15m_unlocked(conn, fake_clock):
    t = LoginThrottle(conn, fake_clock)
    fail_times(t, 5)
    fake_clock.advance(minutes=14, seconds=59)
    assert t.is_locked() is True
    fake_clock.advance(seconds=1)
    assert t.is_locked() is False


def test_ac05_03_after_15m_count_is_treated_as_zero(conn, fake_clock):
    t = LoginThrottle(conn, fake_clock)
    fail_times(t, 5)
    fake_clock.advance(minutes=15)
    t.record_failure()
    assert t.is_locked() is False
    row = conn.execute("SELECT failed_count FROM login_failure WHERE id = 1").fetchone()
    assert row["failed_count"] == 1


def test_ac05_01_failure_while_locked_does_not_update(conn, fake_clock):
    t = LoginThrottle(conn, fake_clock)
    fail_times(t, 5)
    before = tuple(
        conn.execute(
            "SELECT failed_count, last_failed_at FROM login_failure"
        ).fetchone()
    )
    fake_clock.advance(minutes=10)
    t.record_failure()
    after = tuple(
        conn.execute(
            "SELECT failed_count, last_failed_at FROM login_failure"
        ).fetchone()
    )
    assert after == before
    fake_clock.advance(minutes=5)  # 最初の5回目から15分
    assert t.is_locked() is False


def test_ac05_01_lock_survives_restart(db_path, fake_clock):
    c1 = connect(db_path)
    fail_times(LoginThrottle(c1, fake_clock), 5)
    c1.close()
    c2 = connect(db_path)
    try:
        assert LoginThrottle(c2, fake_clock).is_locked() is True
    finally:
        c2.close()


def test_ac05_01_failed_at_is_stored_with_offset(conn, fake_clock):
    fail_times(LoginThrottle(conn, fake_clock), 1)
    row = conn.execute(
        "SELECT last_failed_at FROM login_failure WHERE id = 1"
    ).fetchone()
    assert row["last_failed_at"] == fake_clock.now().isoformat()
    assert row["last_failed_at"].endswith("+09:00")


def test_ac05_01_unreadable_store_raises_instead_of_allowing(db_path, fake_clock):
    c = connect(db_path)
    t = LoginThrottle(c, fake_clock)
    c.close()
    with pytest.raises(sqlite3.Error):
        t.is_locked()
    with pytest.raises(sqlite3.Error):
        t.record_failure()
    with pytest.raises(sqlite3.Error):
        t.reset()


class _InterleavingConn:
    """最初の書き込みの直前（読み取りの後）に、別の接続の失敗記録を差し込む。"""

    def __init__(self, inner, interfere):
        self._inner = inner
        self._interfere = interfere
        self._done = False

    def execute(self, sql, *args):
        if not self._done and sql.lstrip().upper().startswith("INSERT"):
            self._done = True
            self._interfere()
        return self._inner.execute(sql, *args)

    def __enter__(self):
        return self._inner.__enter__()

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)


# 001-AC-05-01
def test_ac05_01_concurrent_failure_is_not_lost(db_path, fake_clock):
    other = connect(db_path)
    mine = connect(db_path)
    try:
        other_throttle = LoginThrottle(other, fake_clock)
        wrapped = _InterleavingConn(mine, other_throttle.record_failure)
        LoginThrottle(wrapped, fake_clock).record_failure()
        row = mine.execute(
            "SELECT failed_count FROM login_failure WHERE id = 1"
        ).fetchone()
        assert row["failed_count"] == 2
    finally:
        other.close()
        mine.close()
