"""期限切れセッションの掃除の組み込み（001-AC-04-02、001-SPEC-11、001-R-05）。"""

import asyncio
import time
from decimal import Decimal

from starlette.testclient import TestClient

from assethub.auth.sessions import SessionStore
from assethub.db import connect
from assethub.integrations.fx_frankfurter import FxQuote
from assethub.web.app import create_app


def wait_until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def count_rows(settings):
    conn = connect(settings.db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM session").fetchone()[0]
    finally:
        conn.close()


def make_fetcher(clock):
    def fetch():
        return FxQuote(Decimal("150.25"), clock.now(), "fake")

    return fetch


def seed_expired_and_valid(settings, clock):
    conn = connect(settings.db_path)
    try:
        store = SessionStore(conn, clock)
        store.create()  # 14 日後に期限切れになる行
        clock.advance(days=14)
        store.create()  # 有効な行
    finally:
        conn.close()


def test_ac_04_02_startup_purges_expired_session_rows_but_keeps_valid(
    settings, fake_clock
):
    seed_expired_and_valid(settings, fake_clock)
    assert count_rows(settings) == 2

    async def blocking_sleep(_n):
        await asyncio.Event().wait()

    app = create_app(
        settings,
        clock=fake_clock,
        fx_fetcher=make_fetcher(fake_clock),
        sleep=blocking_sleep,
    )
    with TestClient(app):
        assert wait_until(lambda: count_rows(settings) == 1)
        time.sleep(0.05)
        assert count_rows(settings) == 1


def test_ac_04_02_periodic_run_purges_rows_that_expire_while_running(
    settings, fake_clock
):
    conn = connect(settings.db_path)
    try:
        SessionStore(conn, fake_clock).create()
    finally:
        conn.close()
    sleeps = []

    async def sleep(_n):
        sleeps.append(1)
        if len(sleeps) == 1:
            fake_clock.advance(days=14)  # 次の実行までに期限が切れる
            return
        await asyncio.Event().wait()

    app = create_app(
        settings, clock=fake_clock, fx_fetcher=make_fetcher(fake_clock), sleep=sleep
    )
    with TestClient(app):
        assert wait_until(lambda: len(sleeps) >= 2)
        assert wait_until(lambda: count_rows(settings) == 0)
