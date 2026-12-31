"""自分の PC の中だけで開く、読むだけの Web サーバー（007-SPEC-01、09）。

127.0.0.1 だけで待ち、読み取りの要求だけに答える。何も保存せず、外へ通信しない。
"""

import os
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from assethub.judge.service import Deps
from assethub.screen import pages

HOST = "127.0.0.1"
LOCAL_NAMES = ("127.0.0.1", "localhost")
STATIC_DIR = Path(__file__).parent / "static"
STATIC_FILES = {
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/screen.js": ("screen.js", "text/javascript; charset=utf-8"),
}
PAGES: dict[str, Callable[[Deps, dict[str, list[str]]], str]] = {
    "/": pages.buildSectorPage,
    "/company": pages.buildCompanyPage,
}
HTML = "text/html; charset=utf-8"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; script-src 'self'; img-src data:;"
        " form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


class Handler(BaseHTTPRequestHandler):
    server: "ScreenServer"

    def do_GET(self) -> None:
        self.reply(True)

    def do_HEAD(self) -> None:
        self.reply(False)

    def reply(self, x_hasBody: bool) -> None:
        p_status, p_type, p_body = answer(
            self.server.deps, self.headers.get("Host", ""), self.path
        )
        self.send_response(p_status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Type", p_type)
        self.send_header("Content-Length", str(len(p_body)))
        self.end_headers()
        if x_hasBody:
            self.wfile.write(p_body)

    def log_message(self, *x_args) -> None:
        """URL に買値が入るので、要求は記録しない。"""


class ScreenServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows では、使用中のポートを横取りできてしまうので使わない。
    allow_reuse_address = os.name != "nt"

    def __init__(self, x_deps: Deps, x_port: int) -> None:
        super().__init__((HOST, x_port), Handler)
        self.deps = x_deps


def isLocalHost(x_host: str) -> bool:
    """外の名前で呼ばれたら断る（外のサイトから中を読ませないため）。"""
    p_name, p_mark, p_port = x_host.partition(":")
    return p_name.lower() in LOCAL_NAMES and (not p_mark or p_port.isdecimal())


def answer(x_deps: Deps, x_host: str, x_target: str) -> tuple[int, str, bytes]:
    """(状態, 種類, 本文)。"""
    if not isLocalHost(x_host):
        return toError(403, "この PC の中からだけ開ける")
    p_url = urlsplit(x_target)
    if p_url.path in STATIC_FILES:
        p_name, p_type = STATIC_FILES[p_url.path]
        return 200, p_type, (STATIC_DIR / p_name).read_bytes()
    p_build = PAGES.get(p_url.path)
    if p_build is None:
        return toError(404, "この画面はない")
    try:
        p_query = parse_qs(p_url.query, max_num_fields=5000)
        return 200, HTML, p_build(x_deps, p_query).encode()
    except pages.BadRequest as p_err:
        return toError(400, str(p_err))
    except Exception as p_err:  # noqa: BLE001 1つの頁の失敗で、サーバーを止めない
        return toError(500, f"予想外のエラー: {type(p_err).__name__}")


def toError(x_status: int, x_reason: str) -> tuple[int, str, bytes]:
    return x_status, HTML, pages.buildErrorPage(x_reason).encode()
