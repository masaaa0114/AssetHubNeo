"""ログイン・ログアウト（001-SPEC-08・09・10・11・18）。"""

import dataclasses
import re
import sqlite3

import pytest
from starlette.testclient import TestClient

from assethub.auth.middleware import SESSION_COOKIE
from assethub.auth.passwords import hash_password
from assethub.db import connect
from assethub.web.app import create_app

PASSWORD = "correct-horse"
DISCLAIMER = "本アプリは自分の判断を補助する道具であり、投資助言ではありません。最終判断は自分が行います。"
ERROR_TEXT = "パスワードが違います"
LOCK_TITLE = "ログインを一時的に止めています"
LOCK_BODY = "5回続けて失敗したため、15分間はログインできません。"


@pytest.fixture
def login_app(settings, fake_clock):
    real = dataclasses.replace(settings, password_hash=hash_password(PASSWORD, log_n=4))
    return create_app(real, clock=fake_clock, start_scheduler=False)


@pytest.fixture
def lc(login_app):
    return TestClient(login_app, follow_redirects=False, client=("testclient", 50000))


def _failed_count(settings):
    conn = connect(settings.db_path)
    try:
        row = conn.execute(
            "SELECT failed_count FROM login_failure WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    return 0 if row is None else row["failed_count"]


def _fail(lc, n):
    for _ in range(n):
        r = lc.post("/login", data={"password": "wrong"})
        assert r.status_code == 200


# --- 001-AC-04-01 / SPEC-08: 成功 ---


def test_ac_04_01_correct_password_redirects_with_cookie(lc):
    r = lc.post("/login", data={"password": PASSWORD})
    assert r.status_code == 303
    assert r.headers["location"] == "/"
    assert SESSION_COOKIE in r.cookies


def test_ac_04_01_session_cookie_passes_auth(lc, login_app):
    """発行された Cookie で、認証つきのルートに入れる。"""

    @login_app.get("/_probe")
    def probe():
        return {"ok": True}

    lc.post("/login", data={"password": PASSWORD})
    assert lc.get("/_probe").status_code == 200


# --- 001-AC-04-03 / SPEC-08: 失敗 ---


@pytest.mark.parametrize(
    "data",
    [
        {"password": "wrong"},
        {"password": ""},
        {},
        {"password": "a" * 1025},
    ],
    ids=["wrong", "empty", "missing-field", "too-long"],
)
def test_ac_04_03_failure_shows_error_without_cookie(lc, settings, data):
    r = lc.post("/login", data=data)
    assert r.status_code == 200
    assert "set-cookie" not in r.headers
    assert r.text.count(ERROR_TEXT) == 1
    assert 'id="password-error"' in r.text
    assert 'data-key="login-error"' in r.text
    assert 'aria-invalid="true"' in r.text
    assert 'aria-describedby="password-error"' in r.text
    assert _failed_count(settings) == 1


def test_ac_04_03_error_comes_right_after_password_input(lc):
    r = lc.post("/login", data={"password": "wrong"})
    assert re.search(
        r'<input[^>]*id="password"[^>]*>\s*<p[^>]*id="password-error"', r.text
    )


def test_spec_08_password_not_echoed(lc):
    r = lc.post("/login", data={"password": "secret-typed-value"})
    assert "secret-typed-value" not in r.text


def test_spec_08_normal_page_has_no_error(lc):
    r = lc.get("/login")
    assert r.status_code == 200
    assert ERROR_TEXT not in r.text
    assert 'id="login-form"' in r.text
    assert 'method="post"' in r.text and 'action="/login"' in r.text
    assert 'name="password"' in r.text and 'type="password"' in r.text
    assert 'autocomplete="current-password"' in r.text
    assert 'data-key="login-submit"' in r.text
    assert "AssetHub" in r.text
    assert "disabled" not in r.text
    assert 'data-key="login-locked"' not in r.text


def test_spec_08_login_page_has_manifest_link_and_no_nav(lc):
    r = lc.get("/login")
    assert r.text.count('<link rel="manifest" href="/manifest.webmanifest">') == 1
    assert "<nav" not in r.text
    assert "<header" not in r.text


# --- 001-AC-05-01 / SPEC-09: 拒否中 ---


def test_ac_05_01_sixth_attempt_with_correct_password_is_rejected(lc, settings):
    _fail(lc, 5)
    r = lc.post("/login", data={"password": PASSWORD})
    assert r.status_code == 429
    assert "set-cookie" not in r.headers
    assert LOCK_TITLE in r.text
    assert LOCK_BODY in r.text
    assert ERROR_TEXT not in r.text
    assert _failed_count(settings) == 5


def test_ac_05_01_locked_get_is_200_with_disabled_controls(lc):
    _fail(lc, 5)
    r = lc.get("/login")
    assert r.status_code == 200
    assert 'data-key="login-locked"' in r.text
    assert 'role="alert"' in r.text
    assert LOCK_TITLE in r.text
    assert LOCK_BODY in r.text
    assert ERROR_TEXT not in r.text
    inp = re.search(r'<input[^>]*id="password"[^>]*>', r.text).group(0)
    assert "disabled" in inp
    btn = re.search(r'<button[^>]*data-key="login-submit"[^>]*>', r.text).group(0)
    assert "disabled" in btn


def test_ac_05_01_locked_post_does_not_extend_lock(lc, fake_clock, settings):
    _fail(lc, 5)
    fake_clock.advance(minutes=10)
    assert lc.post("/login", data={"password": "wrong"}).status_code == 429
    fake_clock.advance(minutes=5)  # 最初の5回目から15分
    r = lc.post("/login", data={"password": PASSWORD})
    assert r.status_code == 303


# --- 001-AC-05-02 ---


def test_ac_05_02_fifth_attempt_with_correct_password_succeeds_and_resets(lc, settings):
    _fail(lc, 4)
    assert _failed_count(settings) == 4
    r = lc.post("/login", data={"password": PASSWORD})
    assert r.status_code == 303
    assert _failed_count(settings) == 0


# --- 001-AC-05-03 ---


def test_ac_05_03_lock_boundary_at_15_minutes(lc, fake_clock):
    _fail(lc, 5)
    fake_clock.advance(minutes=14, seconds=59)
    assert lc.post("/login", data={"password": PASSWORD}).status_code == 429
    fake_clock.advance(seconds=1)
    r = lc.post("/login", data={"password": PASSWORD})
    assert r.status_code == 303
    assert SESSION_COOKIE in r.cookies


def test_ac_05_03_get_after_15_minutes_is_normal(lc, fake_clock):
    _fail(lc, 5)
    fake_clock.advance(minutes=15)
    r = lc.get("/login")
    assert 'data-key="login-locked"' not in r.text


# --- SPEC-09: 記録を読めないときは 500 ---


def test_spec_09_unreadable_failure_record_returns_500(login_app, settings):
    conn = sqlite3.connect(settings.db_path)
    conn.execute("DROP TABLE login_failure")
    conn.commit()
    conn.close()
    c = TestClient(
        login_app,
        follow_redirects=False,
        client=("testclient", 50000),
        raise_server_exceptions=False,
    )
    r = c.post("/login", data={"password": PASSWORD})
    assert r.status_code == 500
    assert "set-cookie" not in r.headers


# --- 001-AC-07-04 / SPEC-11: Cookie の属性 ---


def test_ac_07_04_secure_cookie_with_forwarded_proto_from_loopback(login_app):
    c = TestClient(login_app, follow_redirects=False, client=("127.0.0.1", 50000))
    r = c.post(
        "/login",
        data={"password": PASSWORD},
        headers={"X-Forwarded-Proto": "https"},
    )
    cookie = r.headers["set-cookie"]
    assert "Secure" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie or "SameSite=Lax" in cookie
    assert "Path=/" in cookie
    assert "Max-Age=1209600" in cookie


def test_ac_07_04_no_secure_without_forwarded_proto(login_app):
    c = TestClient(login_app, follow_redirects=False, client=("127.0.0.1", 50000))
    r = c.post("/login", data={"password": PASSWORD})
    assert "Secure" not in r.headers["set-cookie"]
    assert "HttpOnly" in r.headers["set-cookie"]


def test_ac_07_04_forwarded_proto_not_trusted_from_other_host(lc):
    r = lc.post(
        "/login",
        data={"password": PASSWORD},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert "Secure" not in r.headers["set-cookie"]


# --- 001-AC-06-01 / SPEC-10: ログアウト ---


def test_ac_06_01_logout_invalidates_session(lc, login_app):
    @login_app.get("/_probe")
    def probe():
        return {"ok": True}

    r = lc.post("/login", data={"password": PASSWORD})
    cookie = r.headers["set-cookie"].split(";")[0]
    out = lc.post("/logout")
    assert out.status_code == 303
    assert out.headers["location"] == "/login"
    assert "Max-Age=0" in out.headers["set-cookie"]
    # 同じ Cookie を持ち続けても、サーバー側で無効
    again = TestClient(login_app, follow_redirects=False, client=("testclient", 1))
    r2 = again.get("/_probe", headers={"Cookie": cookie})
    assert r2.status_code == 302
    assert r2.headers["location"] == "/login"


# --- 001-AC-06-02 ---


def test_ac_06_02_logout_when_not_logged_in(lc):
    r = lc.post("/logout")
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_spec_10_get_logout_is_405(lc, logged_in_client):
    assert logged_in_client.get("/logout").status_code == 405
    # 未ログインは SPEC-07 に従い /login へ移動する（POST だけが公開）
    assert lc.get("/logout").status_code == 302


# --- 001-AC-15-01 / SPEC-18: 免責 ---


@pytest.mark.parametrize("state", ["normal", "error", "locked"])
def test_ac_15_01_disclaimer_once_on_login_page(lc, state):
    if state == "normal":
        r = lc.get("/login")
    elif state == "error":
        r = lc.post("/login", data={"password": "wrong"})
    else:
        _fail(lc, 5)
        r = lc.get("/login")
    assert r.text.count(DISCLAIMER) == 1
    assert r.text.count('data-key="disclaimer"') == 1


def test_ac_06_02_logout_without_login_clears_cookie(lc):
    """001-AC-06-02: 未ログインでも Cookie の削除（Max-Age=0）を返す。"""
    r = lc.post("/logout")
    assert "Max-Age=0" in r.headers["set-cookie"]
