"""自分の PC の中だけで開く Web サーバー（007-SPEC-01、09）。

127.0.0.1 だけで待つ。書き込むのは、ルールの変更、価格の登録、操作ログと、ボタンで
頼まれたデータの取得だけ。外へ通信するのは、データの取得のときだけ。
"""

import json
import os
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from assethub.data import cli as data_cli
from assethub.data import service as data_service
from assethub.judge.service import Deps
from assethub.screen import fetcher, manage, oplog, pages, target_form

HOST = "127.0.0.1"
LOCAL_NAMES = ("127.0.0.1", "localhost")
STATIC_DIR = Path(__file__).parent / "static"
STATIC_FILES = {
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
    "/screen.js": ("screen.js", "text/javascript; charset=utf-8"),
}
PAGES: dict[str, Callable[[Deps, dict[str, list[str]]], str]] = {
    "/": pages.buildSectorPage,
    "/company": pages.buildCompanyPage,
    "/pick": pages.buildPickPage,
    "/rules": manage.buildRulesPage,
    "/logs": manage.buildLogsPage,
}
# ログに残す、画面の名前。
PAGE_NAMES = {
    "/": pages.SECTOR_TITLE,
    "/company": pages.COMPANY_TITLE,
    "/pick": pages.PICK_TITLE,
    "/rules": manage.RULES_TITLE,
    "/logs": manage.LOGS_TITLE,
}
SAVE_PATH = "/rules"
FETCH_PATH = "/fetch"
TARGET_PATH = "/targets"
MAX_BODY = 100_000
MAX_FIELDS = 5000
HTML = "text/html; charset=utf-8"
JSON = "application/json; charset=utf-8"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self';"
        " connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    # 保存の要求に、送り元（Origin）を付けさせるため。外へは送らない。
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


class Handler(BaseHTTPRequestHandler):
    server: "ScreenServer"

    def do_GET(self) -> None:
        self.reply(True)

    def do_HEAD(self) -> None:
        self.reply(False)

    def do_POST(self) -> None:
        p_length = self.headers.get("Content-Length", "")
        if not p_length.isdecimal() or int(p_length) > MAX_BODY:
            # 読まなかった本文が次の要求に見えないように、切る。
            self.close_connection = True
            self.send(toError(413, "送られた内容が大きすぎる"), True)
            return
        p_body = self.rfile.read(int(p_length))
        self.send(
            answerSave(
                self.server.deps,
                self.headers.get("Host", ""),
                self.headers.get("Origin", ""),
                self.path,
                p_body,
                self.server.job,
            ),
            True,
        )

    def reply(self, x_hasBody: bool) -> None:
        self.send(
            answer(
                self.server.deps,
                self.headers.get("Host", ""),
                self.path,
                self.server.job,
            ),
            x_hasBody,
        )

    def send(self, x_answer: tuple[int, str, bytes], x_hasBody: bool) -> None:
        p_status, p_type, p_body = x_answer
        self.send_response(p_status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Type", p_type)
        self.send_header("Content-Length", str(len(p_body)))
        self.end_headers()
        if x_hasBody:
            self.wfile.write(p_body)

    def log_message(self, *x_args) -> None:
        """URL に買値が入るので、要求そのものは記録しない。操作は oplog が残す。"""


class ScreenServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows では、使用中のポートを横取りできてしまうので使わない。
    allow_reuse_address = os.name != "nt"

    def __init__(
        self,
        x_deps: Deps,
        x_port: int,
        x_buildFetchDeps: Callable[[], data_service.Deps] = data_cli.buildDeps,
    ) -> None:
        super().__init__((HOST, x_port), Handler)
        self.deps = x_deps
        self.job = fetcher.FetchJob(x_deps, x_buildFetchDeps)


def isLocalHost(x_host: str) -> bool:
    """外の名前で呼ばれたら断る（外のサイトから中を読ませないため）。"""
    p_name, p_mark, p_port = x_host.partition(":")
    return p_name.lower() in LOCAL_NAMES and (not p_mark or p_port.isdecimal())


def answer(
    x_deps: Deps, x_host: str, x_target: str, x_job: fetcher.FetchJob | None = None
) -> tuple[int, str, bytes]:
    """(状態, 種類, 本文)。"""
    if not isLocalHost(x_host):
        return toError(403, "この PC の中からだけ開ける")
    p_url = urlsplit(x_target)
    if p_url.path in STATIC_FILES:
        p_name, p_type = STATIC_FILES[p_url.path]
        return 200, p_type, (STATIC_DIR / p_name).read_bytes()
    if p_url.path == FETCH_PATH and x_job is not None:
        return guard(x_deps, fetcher.TITLE, lambda: toState(x_job))
    p_build = PAGES.get(p_url.path)
    if p_build is None:
        return toError(404, "この画面はない")
    return guard(
        x_deps,
        PAGE_NAMES[p_url.path],
        lambda: (
            200,
            HTML,
            p_build(x_deps, parse_qs(p_url.query, max_num_fields=MAX_FIELDS)).encode(),
        ),
    )


def answerSave(
    x_deps: Deps,
    x_host: str,
    x_origin: str,
    x_target: str,
    x_body: bytes,
    x_job: fetcher.FetchJob | None = None,
) -> tuple[int, str, bytes]:
    """ルールと価格の保存と、データの取得の始め。ほかのサイトの頁から送られた要求は断る。"""
    if not isLocalHost(x_host):
        return toError(403, "この PC の中からだけ開ける")
    if x_origin.lower() != f"http://{x_host}".lower():
        return toError(403, "この画面からだけ保存できる")
    p_path = urlsplit(x_target).path
    p_isFetch = p_path == FETCH_PATH and x_job is not None
    if p_path not in (SAVE_PATH, TARGET_PATH) and not p_isFetch:
        return toError(405, "この画面には保存できない")

    def readForm():
        return parse_qs(
            x_body.decode(), keep_blank_values=True, max_num_fields=MAX_FIELDS
        )

    def fetch():
        p_codes = pages.readCodes(readForm().get("code", []))
        if not p_codes:
            raise pages.BadRequest("証券コードを指定する")
        x_job.request(p_codes)
        return toState(x_job)

    def save():
        p_form = readForm()
        p_isSaved, p_page = manage.saveRules(x_deps, p_form)
        return 200 if p_isSaved else 400, HTML, p_page.encode()

    def saveTarget():
        p_result = manage.saveTarget(x_deps, readForm())
        p_state = {
            "isSaved": p_result.isSaved,
            "changes": p_result.changes,
            "errors": p_result.errors,
            "problem": p_result.problem,
        }
        p_body = json.dumps(p_state, ensure_ascii=False).encode()
        return 200 if p_result.isSaved else 400, JSON, p_body

    if p_path == TARGET_PATH:
        return guard(x_deps, target_form.TITLE, saveTarget)
    if p_isFetch:
        return guard(x_deps, fetcher.TITLE, fetch)
    return guard(x_deps, manage.RULES_TITLE, save)


def toState(x_job: fetcher.FetchJob) -> tuple[int, str, bytes]:
    return 200, JSON, json.dumps(x_job.describe(), ensure_ascii=False).encode()


def guard(x_deps: Deps, x_name: str, x_build) -> tuple[int, str, bytes]:
    """1つの頁の失敗で、サーバーを止めない。失敗は操作ログに残す。"""
    try:
        return x_build()
    except pages.BadRequest as p_err:
        p_status, p_reason, p_logged = 400, str(p_err), str(p_err)
    except Exception as p_err:  # noqa: BLE001
        p_status = 500
        p_reason = f"予想外のエラー: {type(p_err).__name__}"
        p_logged = oplog.describeError(p_err)
    oplog.record(
        x_deps, x_name, "", [(oplog.ERROR, x_name, p_logged)], "表示できなかった"
    )
    return toError(p_status, p_reason, True)


def toError(
    x_status: int, x_reason: str, x_isLogged: bool = False
) -> tuple[int, str, bytes]:
    return x_status, HTML, pages.buildErrorPage(x_reason, x_isLogged).encode()
