"""ログインを省く設定（ASSETHUB_AUTH_DISABLED）。"""

import dataclasses

import pytest

from assethub.config import StartupError, load_settings

BASE_ENV = {
    "ASSETHUB_PASSWORD_HASH": "dummy-not-real",
    "ASSETHUB_SESSION_SECRET": "dummy-not-real",
}


@pytest.mark.parametrize("raw", [None, "", "false", "1"])
def test_auth_is_required_unless_true(raw):
    env = dict(BASE_ENV)
    if raw is not None:
        env["ASSETHUB_AUTH_DISABLED"] = raw
    assert load_settings(env).auth_disabled is False


@pytest.mark.parametrize("host", ["", "127.0.0.1", "localhost"])
def test_auth_can_be_disabled_on_loopback(host):
    env = {**BASE_ENV, "ASSETHUB_AUTH_DISABLED": "true", "ASSETHUB_HOST": host}
    assert load_settings(env).auth_disabled is True


def test_auth_cannot_be_disabled_on_public_host():
    env = {**BASE_ENV, "ASSETHUB_AUTH_DISABLED": "true", "ASSETHUB_HOST": "0.0.0.0"}
    with pytest.raises(StartupError):
        load_settings(env)


class TestDisabled:
    @pytest.fixture
    def settings(self, settings):
        return dataclasses.replace(settings, auth_disabled=True)

    @pytest.fixture
    def client(self, make_client):
        """この PC のアドレスで開く（006-SPEC-04：ほかのアドレスは拒否される）。"""
        client = make_client()
        client.base_url = "http://127.0.0.1:8000"
        return client

    def test_pages_open_without_login(self, client):
        assert client.get("/").status_code == 200

    @pytest.mark.parametrize("method,status", [("get", 302), ("post", 303)])
    def test_login_redirects_to_top(self, client, method, status):
        response = getattr(client, method)("/login")
        assert response.status_code == status
        assert response.headers["location"] == "/"
