"""外部サービスの GET（間隔、再試行、タイムアウト、理由の文への変換）。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, OpenerDirector, Request, build_opener

RATE_LIMIT_STATUS = 429


@dataclass(frozen=True)
class Response:
    status: int
    content_type: str
    body: bytes


class FetchError(Exception):
    """取得の失敗。reason には鍵と URL を入れない（002-SPEC-27）。"""

    def __init__(self, x_reason: str, x_rateLimited: bool = False) -> None:
        super().__init__(x_reason)
        self.reason = x_reason
        self.rate_limited = x_rateLimited


class NoRedirectHandler(HTTPRedirectHandler):
    """転送先を作らないことで、3xx を HTTPError のまま返させる。"""

    def redirect_request(self, *x_args):
        return None


def buildOpener() -> OpenerDirector:
    """HttpClient に渡す本物の通信。転送は追わない。"""
    return build_opener(NoRedirectHandler)


class HttpClient:
    """1つの連携先への呼び出し。間隔はこのインスタンスの中で空ける。"""

    def __init__(
        self,
        x_name: str,
        x_interval: int,
        x_retryWaits: tuple[int, int, int],
        x_rateLimitWait: int,
        x_timeout: int,
        x_opener: OpenerDirector,
        x_sleep: Callable[[float], None],
        x_monotonic: Callable[[], float],
    ) -> None:
        self.name = x_name
        self.interval = x_interval
        self.retryWaits = x_retryWaits
        self.rateLimitWait = x_rateLimitWait
        self.timeout = x_timeout
        self.opener = x_opener
        self.sleep = x_sleep
        self.monotonic = x_monotonic
        self.lastEnd: float | None = None

    def get(
        self,
        x_url: str,
        x_headers: Mapping[str, str],
        x_check: Callable[[Response], None],
    ) -> Response:
        """失敗は再試行し、すべて失敗したら最後の FetchError を出す。

        x_check は 2xx 以外の応答にも呼ぶ。FetchError を出すと失敗にする。
        """
        p_response, p_error = self.attempt(x_url, x_headers, x_check)
        for retryWait in self.retryWaits:
            if p_error is None:
                break
            self.sleep(self.rateLimitWait if p_error.rate_limited else retryWait)
            p_response, p_error = self.attempt(x_url, x_headers, x_check)
        if p_error is not None:
            raise p_error
        return p_response

    def attempt(
        self,
        x_url: str,
        x_headers: Mapping[str, str],
        x_check: Callable[[Response], None],
    ) -> tuple[Response | None, FetchError | None]:
        """1回だけ呼び、応答か失敗のどちらかを返す。"""
        self.waitInterval()
        try:
            p_response = self.send(x_url, x_headers)
        except (OSError, HTTPException, ValueError) as p_err:
            # 例外の文には URL（鍵を含む）が入ることがあるので、引き継がない。
            return None, FetchError(describeFailure(p_err, self.timeout))
        finally:
            self.lastEnd = self.monotonic()
        p_isRateLimited = p_response.status == RATE_LIMIT_STATUS
        try:
            x_check(p_response)
        except FetchError as p_err:
            p_err.rate_limited = p_err.rate_limited or p_isRateLimited
            return None, p_err
        if not 200 <= p_response.status < 300:
            p_reason = describeStatus(p_response.status)
            return None, FetchError(p_reason, x_rateLimited=p_isRateLimited)
        return p_response, None

    def waitInterval(self) -> None:
        """前の呼び出しの終了から、設定の秒数を空ける。"""
        if self.lastEnd is None:
            return
        p_remaining = self.interval - (self.monotonic() - self.lastEnd)
        if p_remaining > 0:
            self.sleep(p_remaining)

    def send(self, x_url: str, x_headers: Mapping[str, str]) -> Response:
        p_request = Request(x_url, headers=dict(x_headers))
        try:
            p_raw = self.opener.open(p_request, timeout=self.timeout)
        except HTTPError as p_err:
            p_raw = p_err
        with p_raw:
            p_contentType = p_raw.headers.get("Content-Type", "")
            return Response(p_raw.status, p_contentType, p_raw.read())


def describeStatus(x_status: int) -> str:
    if 300 <= x_status < 400:
        return f"HTTP {x_status}（転送は追いません）"
    return f"HTTP {x_status}"


def describeFailure(x_error: Exception, x_timeout: int) -> str:
    """応答がないときの理由。例外の文は使わず、種類の名前だけを使う。"""
    p_cause = x_error
    if isinstance(x_error, URLError) and isinstance(x_error.reason, Exception):
        p_cause = x_error.reason
    if isinstance(p_cause, TimeoutError):
        return f"タイムアウト（{x_timeout}秒）"
    return f"通信に失敗しました（{type(p_cause).__name__}）"
