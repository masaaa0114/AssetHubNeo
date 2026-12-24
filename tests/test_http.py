"""通信（間隔、再試行、タイムアウト、理由の文、転送）。"""

import inspect
import threading
import traceback
from http.client import InvalidURL
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError

import pytest

from assethub.logs import DayLog

# isort: off
from assethub.integrations import http

# isort: on

KEY = "test-key/+= 123"
URL = f"https://api.example.invalid/v2/documents.json?Subscription-Key={KEY}"


def acceptAll(x_response):
    return None


def makeClient(x_clock, x_opener, x_interval=3):
    return http.HttpClient(
        "EDINET",
        x_interval,
        (5, 15, 45),
        65,
        30,
        x_opener,
        x_clock.sleep,
        x_clock.monotonic,
    )


def fetchFailure(x_client, x_check=acceptAll):
    with pytest.raises(http.FetchError) as p_caught:
        x_client.get(URL, {}, x_check)
    return p_caught.value


def test_get_returns_response_and_passes_headers_and_timeout(fakeClock, fakeOpener):
    fakeOpener.reply(200, b'{"a": 1}', "application/json; charset=utf-8")
    p_client = makeClient(fakeClock, fakeOpener)

    p_response = p_client.get(URL, {"x-api-key": "abc"}, acceptAll)

    assert p_response == http.Response(
        200, "application/json; charset=utf-8", b'{"a": 1}'
    )
    p_request = fakeOpener.requests[0]
    assert p_request.full_url == URL
    assert p_request.get_method() == "GET"
    assert p_request.get_header("X-api-key") == "abc"
    assert fakeOpener.timeouts == [30]
    assert fakeClock.waits == []


def test_002_AC_13_01_interval_is_counted_from_end_of_previous_call(
    fakeClock, fakeOpener
):
    fakeOpener.duration = 10
    fakeOpener.reply()
    fakeOpener.reply()
    p_client = makeClient(fakeClock, fakeOpener, x_interval=3)

    p_client.get(URL, {}, acceptAll)
    p_client.get(URL, {}, acceptAll)

    # 1回目は0秒に始まり10秒に終わる。2回目は終了の3秒後。
    assert fakeOpener.startTimes == [0, 13]


def test_002_AC_13_01_waits_only_the_remaining_seconds(fakeClock, fakeOpener):
    fakeOpener.reply()
    fakeOpener.reply()
    fakeOpener.reply()
    p_client = makeClient(fakeClock, fakeOpener, x_interval=3)

    p_client.get(URL, {}, acceptAll)
    fakeClock.advance(2)
    p_client.get(URL, {}, acceptAll)
    fakeClock.advance(100)
    p_client.get(URL, {}, acceptAll)

    assert fakeClock.waits == [1]


def test_002_AC_13_01_interval_applies_after_a_failed_fetch(fakeClock, fakeOpener):
    for _ in range(4):
        fakeOpener.reply(500)
    fakeOpener.reply()
    p_client = makeClient(fakeClock, fakeOpener, x_interval=3)

    fetchFailure(p_client)
    p_client.get(URL, {}, acceptAll)

    assert fakeOpener.startTimes[4] - fakeOpener.startTimes[3] == 3


def test_002_AC_13_01_retry_keeps_interval_longer_than_retry_wait(
    fakeClock, fakeOpener
):
    fakeOpener.reply(500)
    fakeOpener.reply()
    p_client = makeClient(fakeClock, fakeOpener, x_interval=8)

    p_client.get(URL, {}, acceptAll)

    assert fakeOpener.startTimes == [0, 8]


def test_002_AC_13_01_rate_limit_argument_follows_naming_rule():
    p_names = list(inspect.signature(http.FetchError).parameters)

    assert p_names == ["x_reason", "x_rateLimited"]


def test_002_AC_13_02_gives_up_after_four_calls_with_reason(fakeClock, fakeOpener):
    for _ in range(4):
        fakeOpener.reply(500)
    p_client = makeClient(fakeClock, fakeOpener)

    p_error = fetchFailure(p_client)

    assert len(fakeOpener.requests) == 4
    assert fakeClock.waits == [5, 15, 45]
    assert p_error.reason == "HTTP 500"
    assert str(p_error) == p_error.reason
    assert p_error.rate_limited is False


def test_002_AC_13_02_waits_65_seconds_every_time_on_429(fakeClock, fakeOpener):
    for _ in range(4):
        fakeOpener.reply(429)
    p_client = makeClient(fakeClock, fakeOpener)

    p_error = fetchFailure(p_client)

    assert fakeClock.waits == [65, 65, 65]
    assert p_error.rate_limited is True
    assert p_error.reason == "HTTP 429"


def test_002_AC_13_02_error_from_check_is_retried(fakeClock, fakeOpener):
    def rejectBody(x_response):
        raise http.FetchError("metadata.status 500")

    for _ in range(4):
        fakeOpener.reply(200)
    p_client = makeClient(fakeClock, fakeOpener)

    p_error = fetchFailure(p_client, rejectBody)

    assert len(fakeOpener.requests) == 4
    assert p_error.reason == "metadata.status 500"


def test_rate_limit_reported_by_check_on_200_waits_65_seconds(fakeClock, fakeOpener):
    def checkRateLimit(x_response):
        if x_response.body == b"limit":
            raise http.FetchError("StatusCode 429", x_rateLimited=True)

    fakeOpener.reply(200, b"limit")
    fakeOpener.reply(200, b"ok")
    p_client = makeClient(fakeClock, fakeOpener)

    p_response = p_client.get(URL, {}, checkRateLimit)

    assert p_response.body == b"ok"
    assert fakeClock.waits == [65]


def test_check_sees_error_response_and_decides_reason(fakeClock, fakeOpener):
    p_seen = []

    def checkPlan(x_response):
        p_seen.append((x_response.status, x_response.body))
        raise http.FetchError("プランの範囲外")

    for _ in range(4):
        fakeOpener.reply(400, b"out of plan")
    p_client = makeClient(fakeClock, fakeOpener)

    p_error = fetchFailure(p_client, checkPlan)

    assert p_seen == [(400, b"out of plan")] * 4
    assert p_error.reason == "プランの範囲外"


def test_429_stays_rate_limited_when_check_raises_its_own_reason(fakeClock, fakeOpener):
    def rejectBody(x_response):
        raise http.FetchError("エラーの応答")

    for _ in range(4):
        fakeOpener.reply(429)
    p_client = makeClient(fakeClock, fakeOpener)

    p_error = fetchFailure(p_client, rejectBody)

    assert fakeClock.waits == [65, 65, 65]
    assert p_error.rate_limited is True


def test_002_AC_13_03_succeeds_on_fourth_call(fakeClock, fakeOpener):
    fakeOpener.reply(500)
    fakeOpener.fail(URLError("refused"))
    fakeOpener.fail(TimeoutError("timed out"))
    fakeOpener.reply(200, b"ok")
    p_client = makeClient(fakeClock, fakeOpener)

    p_response = p_client.get(URL, {}, acceptAll)

    assert p_response.body == b"ok"
    assert len(fakeOpener.requests) == 4


@pytest.mark.parametrize(
    "x_raised",
    [TimeoutError("timed out"), URLError(TimeoutError("timed out"))],
)
def test_timeout_is_reported_with_seconds(fakeClock, fakeOpener, x_raised):
    for _ in range(4):
        fakeOpener.fail(x_raised)
    p_client = makeClient(fakeClock, fakeOpener)

    p_error = fetchFailure(p_client)

    assert p_error.reason == "タイムアウト（30秒）"


@pytest.mark.parametrize(
    "x_raised",
    [
        URLError(f"cannot open {URL}"),
        InvalidURL(f"URL can't contain control characters. {URL!r}"),
        ValueError(f"unknown url type: {URL!r}"),
        OSError(f"connection reset: {URL}"),
        "http500",
    ],
)
def test_002_AC_14_02_error_text_and_log_have_no_key_or_url(
    fakeClock, fakeOpener, tmp_path, x_raised
):
    for _ in range(4):
        if x_raised == "http500":
            fakeOpener.reply(500, URL.encode())
        else:
            fakeOpener.fail(x_raised)
    p_client = makeClient(fakeClock, fakeOpener)

    p_error = fetchFailure(p_client)
    # 伏せる鍵を渡さないログに書き、理由の文そのものに鍵がないことを確かめる。
    DayLog(tmp_path, fakeClock, []).error("取得", p_error.reason)

    p_log = (tmp_path / "2026-12-22.log").read_text(encoding="utf-8")
    p_trace = "".join(traceback.format_exception(p_error))
    for text in (p_error.reason, str(p_error), repr(p_error), p_log, p_trace):
        assert KEY not in text
        assert "api.example.invalid" not in text
    assert p_error.__context__ is None
    assert p_error.__cause__ is None


class RedirectHandler(BaseHTTPRequestHandler):
    """/start は /next へ転送する。"""

    def do_GET(self):
        self.server.paths.append(self.path)
        self.send_response(302 if self.path == "/start" else 200)
        if self.path == "/start":
            self.send_header("Location", "/next")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *x_args):
        pass


@pytest.fixture
def redirectServer(monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    p_server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    p_server.paths = []
    p_thread = threading.Thread(target=p_server.serve_forever)
    p_thread.start()
    yield p_server
    p_server.shutdown()
    p_server.server_close()
    p_thread.join()


def test_redirect_is_not_followed(fakeClock, redirectServer):
    p_client = makeClient(fakeClock, http.buildOpener())

    with pytest.raises(http.FetchError) as p_caught:
        p_url = f"http://127.0.0.1:{redirectServer.server_port}/start"
        p_client.get(p_url, {}, acceptAll)

    assert p_caught.value.reason == "HTTP 302（転送は追いません）"
    assert redirectServer.paths == ["/start"] * 4
