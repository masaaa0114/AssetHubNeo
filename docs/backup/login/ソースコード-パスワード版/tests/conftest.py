"""全テスト共通の仕掛け。127.0.0.1・::1 以外への接続を例外にする（001-NFR-09）。"""

import socket

import pytest

ALLOWED_HOSTS = {"127.0.0.1", "::1"}
RESOLVABLE_HOSTS = ALLOWED_HOSTS | {"localhost"}
YFINANCE_MODULES = (
    "assethub.integrations.stock_yfinance_price",
    "assethub.integrations.stock_yfinance_fin",
)


class ExternalConnectionBlocked(RuntimeError):
    """テスト中に外部へ接続しようとしたときの例外。"""


def _check(address):
    if isinstance(address, tuple) and address and address[0] not in ALLOWED_HOSTS:
        raise ExternalConnectionBlocked(f"外部への接続は禁止です: {address[0]}")


def _check_host(host):
    if isinstance(host, bytes):
        host = host.decode()
    if host is not None and host not in RESOLVABLE_HOSTS:
        raise ExternalConnectionBlocked(f"外部への名前解決は禁止です: {host}")


@pytest.fixture(autouse=True)
def _block_external_connections(monkeypatch):
    real_getaddrinfo = socket.getaddrinfo

    def guarded_getaddrinfo(host, *args, **kwargs):
        _check_host(host)
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def guarded_connect(self, address):
        _check(address)
        return real_connect(self, address)

    def guarded_connect_ex(self, address):
        _check(address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)


@pytest.fixture(autouse=True)
def _block_yfinance_load_raw(monkeypatch):
    """yfinance は curl_cffi で通信し socket を通らないため、load_raw を例外にする（006-SPEC-23）。"""
    import importlib

    def blocked(*args, **kwargs):
        raise ExternalConnectionBlocked("yfinance への接続は禁止です")

    for name in YFINANCE_MODULES:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError:
            continue
        monkeypatch.setattr(module, "load_raw", blocked)


class FakeClock:
    """テスト用の時計。advance で進める（001-SPEC-09）。"""

    def __init__(self, start=None):
        from datetime import datetime

        from assethub.clock import JST

        self._now = start or datetime(2026, 11, 16, 9, 0, 0, tzinfo=JST)

    def now(self):
        return self._now

    def advance(self, **kwargs):
        from datetime import timedelta

        self._now = self._now + timedelta(**kwargs)


@pytest.fixture
def fake_clock():
    return FakeClock()


TEST_SECRET = "test-secret-not-real"


@pytest.fixture
def settings(tmp_path):
    from assethub.config import Settings
    from assethub.db import init_db

    s = Settings(
        host="127.0.0.1",
        port=8000,
        db_path=tmp_path / "test.db",
        fx_interval_seconds=3600,
        password_hash="dummy-not-real",
        session_secret=TEST_SECRET,
    )
    init_db(s.db_path)
    return s


@pytest.fixture
def app(settings, fake_clock):
    from assethub.web.app import create_app

    return create_app(settings, clock=fake_clock, start_scheduler=False)


@pytest.fixture
def make_client(app):
    from starlette.testclient import TestClient

    def _make(host="testclient"):
        return TestClient(app, follow_redirects=False, client=(host, 50000))

    return _make


@pytest.fixture
def client(make_client):
    """未ログインのクライアント。リダイレクトは追わない。"""
    return make_client()


@pytest.fixture
def session_cookie(settings, fake_clock):
    """ログイン済みの Cookie ヘッダ値を作る（ログイン画面を通さず、セッションを直接作る）。"""
    from assethub.auth.sessions import SessionStore, sign_token
    from assethub.db import connect

    def _make():
        conn = connect(settings.db_path)
        try:
            token = SessionStore(conn, fake_clock).create()
        finally:
            conn.close()
        return token, f"assethub_session={sign_token(token, TEST_SECRET)}"

    return _make


@pytest.fixture
def logged_in_client(client, session_cookie):
    """ログイン済みのクライアント（Cookie ヘッダを毎回付ける）。"""
    _, cookie = session_cookie()
    client.headers["Cookie"] = cookie
    return client


@pytest.fixture
def add_asset(settings, fake_clock):
    """資産を DB に直接入れる（画面を通さない）。登録の日時は fake_clock の今。"""
    from assethub.db import connect

    def _add(
        name,
        value_yen,
        cost_yen=None,
        *,
        kind="securities",
        updated_on="2026-11-20",
        created_at=None,
    ):
        conn = connect(settings.db_path)
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO asset (kind, name, value_yen, cost_yen, currency,"
                    " updated_on, created_at) VALUES (?, ?, ?, ?, 'JPY', ?, ?)",
                    (
                        kind,
                        name,
                        value_yen,
                        cost_yen,
                        updated_on,
                        created_at or fake_clock.now().isoformat(),
                    ),
                )
            return cur.lastrowid
        finally:
            conn.close()

    return _add


@pytest.fixture
def three_assets(add_asset, fake_clock):
    """要件定義 §8 の3件セット。登録日時は A社株・投信X・普通預金の順にずらす。"""
    ids = {}
    ids["A社株"] = add_asset(
        "A社株", 1_500_000, 1_000_000, kind="securities", updated_on="2026-11-20"
    )
    fake_clock.advance(minutes=1)
    ids["投信X"] = add_asset(
        "投信X", 800_000, 1_000_000, kind="securities", updated_on="2026-11-18"
    )
    fake_clock.advance(minutes=1)
    ids["普通預金"] = add_asset(
        "普通預金", 300_000, None, kind="cash", updated_on="2026-11-21"
    )
    return ids


@pytest.fixture
def add_holding(settings, fake_clock):
    """保有を DB に直接入れる（画面・repository を通さない）。price・avg_cost は小数4桁の文字列。"""
    from assethub.db import connect

    def _add(
        broker,
        account,
        kind,
        code,
        name,
        quantity,
        price,
        price_on,
        avg_cost,
        *,
        created_at=None,
    ):
        conn = connect(settings.db_path)
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO holding (broker, account, kind, code, name,"
                    " quantity, price, price_on, avg_cost, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        broker,
                        account,
                        kind,
                        code,
                        name,
                        quantity,
                        price,
                        price_on,
                        avg_cost,
                        created_at or fake_clock.now().isoformat(),
                    ),
                )
            return cur.lastrowid
        finally:
            conn.close()

    return _add


@pytest.fixture
def add_trade(settings, fake_clock):
    """売買を DB に直接入れる（保有の数量・平均取得単価は変えない）。"""
    from assethub.db import connect

    def _add(holding_id, trade_type, traded_on, quantity, price, *, created_at=None):
        conn = connect(settings.db_path)
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO trade (holding_id, trade_type, traded_on,"
                    " quantity, price, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        holding_id,
                        trade_type,
                        traded_on,
                        quantity,
                        price,
                        created_at or fake_clock.now().isoformat(),
                    ),
                )
            return cur.lastrowid
        finally:
            conn.close()

    return _add


@pytest.fixture
def set_cash(settings):
    """現金（買付余力）を DB に直接入れる。同じ証券会社は上書き。"""
    from assethub.db import connect

    def _set(broker, amount):
        conn = connect(settings.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO cash_balance (broker, amount) VALUES (?, ?)"
                    " ON CONFLICT(broker) DO UPDATE SET amount = excluded.amount",
                    (broker, amount),
                )
        finally:
            conn.close()

    return _set


@pytest.fixture
def set_rate(settings):
    """手入力の米ドル/円レートを DB に直接入れる（id = 1 を上書き）。"""
    from assethub.db import connect

    def _set(rate, rate_on):
        conn = connect(settings.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO manual_fx_rate (id, rate, rate_on) VALUES (1, ?, ?)"
                    " ON CONFLICT(id) DO UPDATE SET rate = excluded.rate,"
                    " rate_on = excluded.rate_on",
                    (rate, rate_on),
                )
        finally:
            conn.close()

    return _set


@pytest.fixture
def three_holdings(add_holding, set_rate, fake_clock):
    """要件定義 §8 の保有3件セット（レート 150.00・2026-11-20 を入力済み）。登録日時は1分ずつずらす。"""
    ids = {}
    ids["トヨタ"] = add_holding(
        "A証券",
        "特定",
        "jp_stock",
        "7203",
        "トヨタ",
        100,
        "3000.0000",
        "2026-11-20",
        "2500.0000",
    )
    fake_clock.advance(minutes=1)
    ids["Apple"] = add_holding(
        "B証券",
        "NISA成長",
        "us_stock",
        "AAPL",
        "Apple",
        10,
        "200.0000",
        "2026-11-20",
        "150.0000",
    )
    fake_clock.advance(minutes=1)
    ids["インデックスX"] = add_holding(
        "A証券",
        "NISAつみたて",
        "fund",
        "FUND1",
        "インデックスX",
        1_000_000,
        "20000.0000",
        "2026-11-19",
        "15000.0000",
    )
    set_rate("150.0000", "2026-11-20")
    return ids


@pytest.fixture
def cash_set(set_cash):
    """要件定義 §8 の現金セット（A証券 500,000円、B証券 200,000円）。"""
    set_cash("A証券", 500_000)
    set_cash("B証券", 200_000)


STOCK_AT = "2026-11-25T09:00:00+09:00"


@pytest.fixture
def put_stock(settings):
    """登録銘柄を DB に直接入れる（repository を通さない）。"""
    from assethub.db import connect

    def _put(code, market="JP", *, name="", created_at=STOCK_AT):
        conn = connect(settings.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO watch_stock (code, market, name, created_at)"
                    " VALUES (?, ?, ?, ?)",
                    (code, market, name, created_at),
                )
        finally:
            conn.close()

    return _put


@pytest.fixture
def put_values(settings):
    """取得した値を DB に直接入れる。株価・財務1項目・決算予定日・分割の日・取得結果のうち、渡したものだけ。"""
    from assethub.db import connect

    def _put(
        code,
        *,
        price=None,
        metrics=None,
        earnings=None,
        splits=(),
        fetch=True,
        at=STOCK_AT,
        source="テスト",
    ):
        conn = connect(settings.db_path)
        try:
            with conn:
                if price is not None:
                    conn.execute(
                        "INSERT INTO stock_price (code, price, currency, price_on,"
                        " fetched_at, source) VALUES (?, ?, ?, ?, ?, ?)",
                        (code, *price, at, source),
                    )
                for field, value in (metrics or {}).items():
                    conn.execute(
                        "INSERT INTO stock_metric (code, field, value, disclosed_on,"
                        " period_end, fetched_at, source)"
                        " VALUES (?, ?, ?, '', '', ?, ?)",
                        (code, field, value, at, source),
                    )
                if earnings is not None:
                    conn.execute(
                        "INSERT INTO earnings_date (code, scheduled_on, fetched_at,"
                        " source) VALUES (?, ?, ?, ?)",
                        (code, earnings, at, source),
                    )
                for day in splits:
                    conn.execute(
                        "INSERT INTO stock_split (code, effective_on, fetched_at,"
                        " source) VALUES (?, ?, ?, ?)",
                        (code, day, at, source),
                    )
                if fetch:
                    conn.execute(
                        "INSERT INTO fetch_result (code, kind, field, source,"
                        " attempted_at, status, last_success_at)"
                        " VALUES (?, 'price', '', ?, ?, 'success', ?)",
                        (code, source, at, at),
                    )
        finally:
            conn.close()

    return _put


@pytest.fixture
def put_margin(settings):
    """信用残高を DB に直接入れる。rows は (kind, as_of, sell, buy) の並び。"""
    from assethub.db import connect

    def _put(code, rows, *, at=STOCK_AT, source="テスト"):
        conn = connect(settings.db_path)
        try:
            with conn:
                for kind, as_of, sell, buy in rows:
                    conn.execute(
                        "INSERT INTO margin_balance (code, kind, as_of, sell_balance,"
                        " buy_balance, fetched_at, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (code, kind, as_of, sell, buy, at, source),
                    )
        finally:
            conn.close()

    return _put
