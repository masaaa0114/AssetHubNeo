"""全テスト共通の土台（外部への接続の禁止、偽の時計と待つ関数と通信、一時フォルダ）。"""

import io
import socket
from datetime import datetime, timedelta, timezone
from email.message import Message
from urllib.error import HTTPError

import pytest

JST = timezone(timedelta(hours=9))
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


class ExternalConnectionBlocked(RuntimeError):
    """テスト中に外部へ接続しようとしたときの例外。"""


def checkHost(x_host):
    p_host = x_host.decode() if isinstance(x_host, bytes) else x_host
    if p_host is not None and p_host not in LOCAL_HOSTS:
        raise ExternalConnectionBlocked(f"外部への接続は禁止です: {p_host}")


@pytest.fixture(autouse=True)
def blockExternalConnections(monkeypatch):
    p_realGetaddrinfo = socket.getaddrinfo
    p_realConnect = socket.socket.connect
    p_realConnectEx = socket.socket.connect_ex

    def guardedGetaddrinfo(x_host, *x_args, **x_kwargs):
        checkHost(x_host)
        return p_realGetaddrinfo(x_host, *x_args, **x_kwargs)

    def guardedConnect(self, x_address):
        if isinstance(x_address, tuple):
            checkHost(x_address[0])
        return p_realConnect(self, x_address)

    def guardedConnectEx(self, x_address):
        if isinstance(x_address, tuple):
            checkHost(x_address[0])
        return p_realConnectEx(self, x_address)

    monkeypatch.setattr(socket, "getaddrinfo", guardedGetaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guardedConnect)
    monkeypatch.setattr(socket.socket, "connect_ex", guardedConnectEx)


class FakeClock:
    """時計と待つ関数の偽物。sleep は実際には待たず、時刻だけを進める。"""

    def __init__(self, x_start):
        self.current = x_start
        self.elapsed = 0.0
        self.waits = []

    def now(self):
        return self.current

    def monotonic(self):
        return self.elapsed

    def sleep(self, x_seconds):
        self.waits.append(x_seconds)
        self.advance(x_seconds)

    def advance(self, x_seconds):
        self.current += timedelta(seconds=x_seconds)
        self.elapsed += x_seconds


@pytest.fixture
def fakeClock():
    return FakeClock(datetime(2026, 12, 22, 10, 0, 0, tzinfo=JST))


class FakeResponse(io.BytesIO):
    """urllib の応答の偽物。"""

    def __init__(self, x_status, x_body, x_contentType):
        super().__init__(x_body)
        self.status = x_status
        self.headers = Message()
        self.headers["Content-Type"] = x_contentType


class FakeOpener:
    """通信の偽物。reply で登録した順に応答か例外を返し、呼び出しを記録する。"""

    def __init__(self, x_clock):
        self.clock = x_clock
        self.replies = []
        self.requests = []
        self.timeouts = []
        self.startTimes = []
        self.duration = 0

    def reply(self, x_status=200, x_body=b"{}", x_contentType="application/json"):
        self.replies.append((x_status, x_body, x_contentType))

    def fail(self, x_error):
        self.replies.append(x_error)

    def open(self, x_request, timeout=None):
        self.requests.append(x_request)
        self.timeouts.append(timeout)
        self.startTimes.append(self.clock.monotonic())
        self.clock.advance(self.duration)
        p_reply = self.replies.pop(0)
        if isinstance(p_reply, BaseException):
            raise p_reply
        p_response = FakeResponse(*p_reply)
        # 本物の urllib と同じく、2xx 以外は HTTPError にする。
        if 200 <= p_response.status < 300:
            return p_response
        raise HTTPError(
            x_request.full_url,
            p_response.status,
            "error",
            p_response.headers,
            p_response,
        )


@pytest.fixture
def fakeOpener(fakeClock):
    return FakeOpener(fakeClock)


@pytest.fixture
def dataDir(tmp_path):
    return tmp_path / "data"
