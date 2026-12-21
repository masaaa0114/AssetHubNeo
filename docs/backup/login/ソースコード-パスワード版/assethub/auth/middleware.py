"""認証ミドルウェア（001-SPEC-07・11）。

未ログインの移動と、セッション Cookie の再発行（Secure の判定を含む）。
"""

from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response

from assethub.auth.sessions import (
    SESSION_LIFETIME,
    SessionStore,
    sign_token,
    unsign_token,
)
from assethub.db import connect

SESSION_COOKIE = "assethub_session"
LOGIN_PATH = "/login"
PUBLIC_EXACT_PATHS = frozenset({LOGIN_PATH, "/manifest.webmanifest"})
PUBLIC_PREFIX = "/static/"
LOOPBACK = "127.0.0.1"
# ログインを省くときに開けるアドレス（この PC と Tailscale の MagicDNS 名）
LOCAL_HOSTS = frozenset({LOOPBACK, "localhost"})
TAILNET_SUFFIX = ".ts.net"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def is_public(method: str, path: str) -> bool:
    if path in PUBLIC_EXACT_PATHS or path.startswith(PUBLIC_PREFIX):
        return True
    return method == "POST" and path == "/logout"


def is_https(request: Request) -> bool:
    """接続元が 127.0.0.1 のときだけ X-Forwarded-Proto を信用する。"""
    client = request.client
    if client is None or client.host != LOOPBACK:
        return False
    return request.headers.get("x-forwarded-proto") == "https"


# ログイン済みでも、別のサイトからの POST を断る操作（006-SPEC-31）
CROSS_SITE_GUARDED = frozenset({"/watchlist/margin-import", "/judgement/import"})


def _is_expected_host(request: Request) -> bool:
    """別の名前を 127.0.0.1 に向ける手口（DNS リバインディング）を防ぐ。"""
    host = request.url.hostname or ""
    return host in LOCAL_HOSTS or host.endswith(TAILNET_SUFFIX)


def _is_from_other_site(request: Request) -> bool:
    """ブラウザが別のサイトから送った要求か。

    Sec-Fetch-Site があればそれを使う（中継が Host を書き換えても判定が変わらない）。
    なければ Origin と Host を比べる。どちらもない要求はブラウザの外からとみなす。
    """
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site not in ("same-origin", "none")
    origin = request.headers.get("origin")
    if origin is None:
        return False
    return urlsplit(origin).netloc != request.headers.get("host")


def _is_refused_without_login(request: Request) -> bool:
    """ログインを省くときは Cookie に頼れないので、要求の出どころで拒否する。"""
    if not _is_expected_host(request):
        return True
    return request.method not in SAFE_METHODS and _is_from_other_site(request)


def _redirect_to_login(request: Request) -> Response:
    if request.headers.get("hx-request") == "true":
        return Response(status_code=200, headers={"HX-Redirect": LOGIN_PATH})
    status = 302 if request.method in ("GET", "HEAD") else 303
    return RedirectResponse(LOGIN_PATH, status_code=status)


def _valid_token(request: Request) -> str | None:
    settings = request.app.state.settings
    value = request.cookies.get(SESSION_COOKIE)
    if not value:
        return None
    token = unsign_token(value, settings.session_secret)
    if token is None:
        return None
    conn = connect(settings.db_path)
    try:
        ok = SessionStore(conn, request.app.state.clock).touch(token)
    finally:
        conn.close()
    return token if ok else None


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # ログインの確認より前に、別のサイトからの取り込みの開始を断る（006-SPEC-31）
        if (
            request.method not in SAFE_METHODS
            and request.url.path in CROSS_SITE_GUARDED
            and _is_from_other_site(request)
        ):
            return PlainTextResponse("この要求は受け付けられません", 403)

        if request.app.state.settings.auth_disabled:
            if _is_refused_without_login(request):
                return PlainTextResponse("この要求は受け付けられません", 403)
            if request.url.path == LOGIN_PATH:
                status = 302 if request.method in ("GET", "HEAD") else 303
                return RedirectResponse("/", status_code=status)
            return await call_next(request)

        if is_public(request.method, request.url.path):
            return await call_next(request)

        token = _valid_token(request)
        if token is None:
            return _redirect_to_login(request)

        response = await call_next(request)
        response.set_cookie(
            SESSION_COOKIE,
            sign_token(token, request.app.state.settings.session_secret),
            max_age=int(SESSION_LIFETIME.total_seconds()),
            path="/",
            httponly=True,
            samesite="lax",
            secure=is_https(request),
        )
        return response
