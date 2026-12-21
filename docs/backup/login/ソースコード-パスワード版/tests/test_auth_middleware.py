"""認証ミドルウェアと Cookie（001-AC-04-02、001-SPEC-07、001-SPEC-11）。"""

import re

import pytest

from assethub.auth.middleware import SESSION_COOKIE
from assethub.auth.sessions import sign_token


@pytest.fixture(autouse=True)
def _probe_route(app):
    """認証つきで通ったかを見るための、テスト用のルート。"""

    @app.get("/_probe")
    def probe():
        return {"ok": True}

    @app.post("/_probe")
    def probe_post():
        return {"ok": True}


def _set_cookie(response):
    return response.headers.get("set-cookie", "")


# --- 001-SPEC-07 / 001-AC-04-02: 未ログインの移動 ---


def test_ac_04_02_unauthenticated_get_redirects_302(client):
    r = client.get("/")
    assert r.status_code == 302
    assert r.headers["location"] == "/login"


def test_ac_04_02_unauthenticated_head_redirects_302(client):
    r = client.head("/_probe")
    assert r.status_code == 302
    assert r.headers["location"] == "/login"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_spec_07_unauthenticated_other_methods_redirect_303(client, method):
    r = client.request(method, "/_probe")
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_ac_04_02_htmx_gets_200_with_hx_redirect(client, method):
    r = client.request(method, "/", headers={"HX-Request": "true"})
    assert r.status_code == 200
    assert r.headers["hx-redirect"] == "/login"
    assert "location" not in r.headers


def test_spec_07_non_htmx_has_no_hx_redirect(client):
    r = client.get("/")
    assert "hx-redirect" not in r.headers


def test_spec_07_unknown_path_when_unauthenticated_goes_to_login(client):
    r = client.get("/unknown")
    assert r.status_code == 302
    assert r.headers["location"] == "/login"


def test_spec_07_unauthenticated_gets_no_cookie(client):
    r = client.get("/")
    assert "set-cookie" not in r.headers


def test_spec_07_authenticated_request_passes(logged_in_client):
    r = logged_in_client.get("/_probe")
    assert r.status_code == 200


# 未ログインとして扱う Cookie（期限切れ・無効・改ざん）


def test_spec_07_tampered_cookie_is_unauthenticated(client, session_cookie):
    token, _ = session_cookie()
    bad = f"{SESSION_COOKIE}={token}.AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    r = client.get("/_probe", headers={"Cookie": bad})
    assert r.status_code == 302
    assert "set-cookie" not in r.headers


def test_spec_07_unsigned_cookie_is_unauthenticated(client, session_cookie):
    token, _ = session_cookie()
    r = client.get("/_probe", headers={"Cookie": f"{SESSION_COOKIE}={token}"})
    assert r.status_code == 302


def test_spec_07_wrong_secret_signature_is_unauthenticated(client, session_cookie):
    token, _ = session_cookie()
    forged = sign_token(token, "another-secret")
    r = client.get("/_probe", headers={"Cookie": f"{SESSION_COOKIE}={forged}"})
    assert r.status_code == 302


def test_spec_07_unknown_session_is_unauthenticated(client, settings):
    forged = sign_token("no-such-token", settings.session_secret)
    r = client.get("/_probe", headers={"Cookie": f"{SESSION_COOKIE}={forged}"})
    assert r.status_code == 302


def test_spec_11_expired_session_is_unauthenticated(client, session_cookie, fake_clock):
    _, cookie = session_cookie()
    fake_clock.advance(days=14)
    r = client.get("/_probe", headers={"Cookie": cookie})
    assert r.status_code == 302
    assert r.headers["location"] == "/login"


def test_spec_11_just_before_14_days_is_still_authenticated(
    client, session_cookie, fake_clock
):
    _, cookie = session_cookie()
    fake_clock.advance(days=13, hours=23, minutes=59)
    r = client.get("/_probe", headers={"Cookie": cookie})
    assert r.status_code == 200


def test_spec_11_each_request_extends_the_session(client, session_cookie, fake_clock):
    _, cookie = session_cookie()
    for _ in range(3):
        fake_clock.advance(days=10)
        assert client.get("/_probe", headers={"Cookie": cookie}).status_code == 200


# --- 公開パス ---


@pytest.mark.parametrize("path", ["/login", "/manifest.webmanifest"])
def test_spec_07_public_paths_are_not_redirected(client, path):
    r = client.get(path)
    assert r.status_code not in (302, 303)
    assert "hx-redirect" not in r.headers


def test_spec_07_public_paths_not_redirected_for_htmx(client):
    r = client.get("/login", headers={"HX-Request": "true"})
    assert "hx-redirect" not in r.headers


def test_spec_07_missing_static_file_is_404_when_unauthenticated(client):
    r = client.get("/static/does-not-exist.css")
    assert r.status_code == 404
    assert "location" not in r.headers


def test_spec_07_static_path_prefix_is_exact(client):
    r = client.get("/staticfoo")
    assert r.status_code == 302


# --- 001-SPEC-11: Cookie の属性 ---


def test_spec_11_cookie_attributes(client, session_cookie):
    _, cookie = session_cookie()
    r = client.get("/_probe", headers={"Cookie": cookie})
    header = _set_cookie(r)
    assert header.startswith(f"{SESSION_COOKIE}=")
    assert "httponly" in header.lower()
    assert "samesite=lax" in header.lower()
    assert "path=/" in header.lower()
    assert re.search(r"max-age=1209600\b", header, re.IGNORECASE)


def test_spec_11_cookie_is_reissued_with_same_token(client, session_cookie):
    _, cookie = session_cookie()
    r = client.get("/_probe", headers={"Cookie": cookie})
    assert _set_cookie(r).split(";")[0] == cookie


# --- 001-SPEC-11: Secure の判定 ---


def _has_secure(response):
    attrs = [a.strip().lower() for a in _set_cookie(response).split(";")]
    return "secure" in attrs


def test_spec_11_secure_when_loopback_and_forwarded_https(make_client, session_cookie):
    _, cookie = session_cookie()
    r = make_client("127.0.0.1").get(
        "/_probe", headers={"Cookie": cookie, "X-Forwarded-Proto": "https"}
    )
    assert _has_secure(r)


def test_spec_11_not_secure_without_forwarded_header(make_client, session_cookie):
    _, cookie = session_cookie()
    r = make_client("127.0.0.1").get("/_probe", headers={"Cookie": cookie})
    assert _set_cookie(r) != ""
    assert not _has_secure(r)


def test_spec_11_not_secure_when_forwarded_http(make_client, session_cookie):
    _, cookie = session_cookie()
    r = make_client("127.0.0.1").get(
        "/_probe", headers={"Cookie": cookie, "X-Forwarded-Proto": "http"}
    )
    assert _set_cookie(r) != ""
    assert not _has_secure(r)


@pytest.mark.parametrize("host", ["192.168.0.5", "100.64.0.1", "testclient"])
def test_spec_11_forwarded_proto_is_ignored_from_non_loopback(
    make_client, session_cookie, host
):
    _, cookie = session_cookie()
    r = make_client(host).get(
        "/_probe", headers={"Cookie": cookie, "X-Forwarded-Proto": "https"}
    )
    assert _set_cookie(r) != ""
    assert not _has_secure(r)
