"""別のサイトからの取り込みの開始の拒否（006-SPEC-31、006-AC-27-02）。

判定はログインの確認より前に行い、取り込みの開始（POST /watchlist/margin-import）だけに効く。
"""

import dataclasses

import pytest
from starlette.testclient import TestClient

from assethub.db import connect
from assethub.watchlist import repository as repo
from assethub.web.app import create_app
from tests.test_watchlist_refresh_routes import Env
from tests.test_watchlist_runner import World

PATH = "/watchlist/margin-import"
REFUSED = "この要求は受け付けられません"
LOCAL = "http://127.0.0.1:8000"
CROSS = [
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
    {"Origin": "https://evil.example"},
]
SAME = [{"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}, {}]


@pytest.fixture
def env(settings):
    conn = connect(settings.db_path)
    repo.add_stock(conn, "7203", "JP", "2026-11-16T09:00:00+09:00")
    conn.close()
    return Env(settings, World())


def started(env):
    conn = connect(env.settings.db_path)
    try:
        return repo.get_import_run(conn) is not None
    finally:
        conn.close()


@pytest.mark.parametrize("headers", CROSS)
def test_006_AC_27_02_logged_in_cross_site_post_is_refused(env, headers):
    r = env.client.post(PATH, headers=headers)
    assert r.status_code == 403 and REFUSED in r.text
    assert not started(env) and env.world.calls == []


@pytest.mark.parametrize("headers", CROSS)
def test_006_AC_27_02_cross_site_is_refused_before_the_login_check(env, headers):
    env.client.headers.pop("Cookie")
    r = env.client.post(PATH, headers=headers)
    assert r.status_code == 403 and REFUSED in r.text
    assert not started(env)


@pytest.mark.parametrize("headers", SAME)
def test_006_AC_27_02_logged_out_same_site_post_goes_to_login(env, headers):
    env.client.headers.pop("Cookie")
    r = env.client.post(PATH, headers=headers)
    assert r.status_code == 303 and "/login" in r.headers["location"]
    assert not started(env)


@pytest.mark.parametrize("headers", SAME)
def test_006_AC_27_02_same_origin_or_headerless_post_passes_the_guard(env, headers):
    r = env.client.post(PATH, headers=headers)
    assert r.status_code in (200, 303)  # 鍵がなければ 200（開始しない）
    assert r.status_code != 403


@pytest.mark.parametrize("headers", CROSS)
def test_006_AC_27_02_other_posts_are_unchanged(env, headers):
    r = env.client.post("/watchlist/refresh", headers=headers)
    assert r.status_code != 403


def test_006_AC_27_02_get_is_never_refused_and_never_starts(env):
    r = env.client.get(PATH, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 200 and not started(env)


@pytest.mark.parametrize("headers", CROSS)
def test_006_AC_27_02_cross_site_is_refused_when_login_is_skipped(
    settings, fake_clock, headers
):
    conn = connect(settings.db_path)
    repo.add_stock(conn, "7203", "JP", "2026-11-16T09:00:00+09:00")
    conn.close()
    app = create_app(
        dataclasses.replace(settings, auth_disabled=True, jquants_api_key="K"),
        clock=fake_clock,
        start_scheduler=False,
    )
    client = TestClient(app, base_url=LOCAL, follow_redirects=False)
    r = client.post(PATH, headers=headers)
    assert r.status_code == 403
    conn = connect(settings.db_path)
    assert repo.get_import_run(conn) is None
    conn.close()
