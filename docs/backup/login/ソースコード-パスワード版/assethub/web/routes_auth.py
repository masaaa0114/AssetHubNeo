"""ログイン・ログアウトのルート（001-SPEC-08・09・10・11）。

失敗の記録を読み書きできないとき（sqlite3.Error）は握りつぶさず 500 にする。
"""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from assethub.auth.lockout import LoginThrottle
from assethub.auth.middleware import LOGIN_PATH, SESSION_COOKIE, is_https
from assethub.auth.passwords import verify_password
from assethub.auth.sessions import (
    SESSION_LIFETIME,
    SessionStore,
    sign_token,
    unsign_token,
)
from assethub.db import connect
from assethub.web.rendering import templates

router = APIRouter()


def _login_page(
    request: Request, *, locked: bool = False, error: bool = False, status: int = 200
) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "login.html", {"locked": locked, "error": error}, status_code=status
    )


@router.get("/login")
def login_form(request: Request) -> HTMLResponse:
    settings = request.app.state.settings
    conn = connect(settings.db_path)
    try:
        locked = LoginThrottle(conn, request.app.state.clock).is_locked()
    finally:
        conn.close()
    return _login_page(request, locked=locked)


@router.post("/login")
def login_submit(
    request: Request, password: Annotated[str | None, Form()] = None
) -> Response:
    settings = request.app.state.settings
    clock = request.app.state.clock
    conn = connect(settings.db_path)
    try:
        throttle = LoginThrottle(conn, clock)
        if throttle.is_locked():
            return _login_page(request, locked=True, status=429)
        if not password or not verify_password(password, settings.password_hash):
            throttle.record_failure()
            return _login_page(request, error=True)
        token = SessionStore(conn, clock).create()
        throttle.reset()
    finally:
        conn.close()
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        sign_token(token, settings.session_secret),
        max_age=int(SESSION_LIFETIME.total_seconds()),
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https(request),
    )
    return response


@router.post("/logout")
def logout(request: Request) -> Response:
    settings = request.app.state.settings
    value = request.cookies.get(SESSION_COOKIE)
    token = unsign_token(value, settings.session_secret) if value else None
    if token is not None:
        conn = connect(settings.db_path)
        try:
            SessionStore(conn, request.app.state.clock).delete(token)
        finally:
            conn.close()
    response = RedirectResponse(LOGIN_PATH, status_code=303)
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https(request),
    )
    return response
