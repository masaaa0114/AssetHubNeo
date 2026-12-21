# 対象: 006-SPEC-04（削除などの操作を、別のサイトから実行させない）
#       ログインを省く設定では Cookie に頼れないので、要求の出どころと開いたアドレスを確かめる
import dataclasses

import pytest
from starlette.testclient import TestClient

from assethub.db import connect
from assethub.watchlist import repository as repo
from assethub.web.app import create_app

LOCAL = "http://127.0.0.1:8000"
TAILNET = "https://my-pc.tail1234.ts.net"
DELETE = "/watchlist/7203/delete"


@pytest.fixture
def settings(settings):
    conn = connect(settings.db_path)
    repo.add_stock(conn, "7203", "JP", "2026-11-16T09:00:00+09:00")
    conn.close()
    return dataclasses.replace(settings, auth_disabled=True)


@pytest.fixture
def app(settings, fake_clock):
    return create_app(settings, clock=fake_clock, start_scheduler=False)


def browser(app, base=LOCAL):
    return TestClient(app, base_url=base, follow_redirects=False)


def registered(settings):
    conn = connect(settings.db_path)
    try:
        return repo.stock_exists(conn, "7203")
    finally:
        conn.close()


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "same-site", "Origin": "http://127.0.0.1:3000"},
        {"Origin": "https://evil.example"},
        {"Origin": "http://127.0.0.1:3000"},
        {"Origin": "null"},
    ],
)
def test_006_SPEC_04_post_from_another_site_is_refused(app, settings, headers):
    response = browser(app).post(DELETE, headers=headers)

    assert response.status_code == 403
    assert registered(settings)


@pytest.mark.parametrize(
    ("base", "headers"),
    [
        (LOCAL, {"Sec-Fetch-Site": "same-origin", "Origin": LOCAL}),
        (LOCAL, {"Origin": LOCAL}),
        (LOCAL, {}),
        ("http://localhost:8000", {"Origin": "http://localhost:8000"}),
        (TAILNET, {"Sec-Fetch-Site": "same-origin", "Origin": TAILNET}),
        # 中継が Host を書き換えても、ブラウザの申告が同じサイトなら通す
        (LOCAL, {"Sec-Fetch-Site": "same-origin", "Origin": TAILNET}),
    ],
)
def test_006_SPEC_04_own_post_is_accepted(app, settings, base, headers):
    response = browser(app, base).post(DELETE, headers=headers)

    assert response.status_code == 303
    assert not registered(settings)


@pytest.mark.parametrize(
    "base",
    [
        "http://evil.example",
        "http://127.0.0.1.evil.example",
        "http://evilts.net",
        "http://my-pc.ts.net.evil.example",
    ],
)
def test_006_SPEC_04_unexpected_address_is_refused(app, settings, base):
    client = browser(app, base)

    assert client.get("/watchlist").status_code == 403
    assert client.post(DELETE, headers={"Origin": base}).status_code == 403
    assert registered(settings)


@pytest.mark.parametrize("base", [LOCAL, "http://localhost:8000", TAILNET])
def test_006_SPEC_04_allowed_addresses_open(app, base):
    assert browser(app, base).get("/watchlist").status_code == 200


def test_006_SPEC_04_link_from_another_site_can_still_open_pages(app):
    headers = {"Sec-Fetch-Site": "cross-site"}

    assert browser(app).get("/watchlist", headers=headers).status_code == 200


def test_006_SPEC_04_login_required_mode_is_unchanged(settings, fake_clock):
    required = dataclasses.replace(settings, auth_disabled=False)
    app = create_app(required, clock=fake_clock, start_scheduler=False)

    response = browser(app, "http://other.example").get("/watchlist")

    assert response.status_code == 302
