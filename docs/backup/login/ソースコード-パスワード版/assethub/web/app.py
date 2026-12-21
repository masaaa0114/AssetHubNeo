"""アプリの工場関数（001-SPEC-07・11）。"""

import asyncio
import contextlib
import logging
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from assethub.analysis.importer import EdinetImporter
from assethub.auth.middleware import AuthMiddleware
from assethub.auth.sessions import SessionStore
from assethub.clock import Clock, SystemClock
from assethub.config import Settings
from assethub.db import connect
from assethub.fx.scheduler import run_periodic
from assethub.fx.service import update_rate
from assethub.integrations import stock_yfinance_fin, stock_yfinance_price
from assethub.integrations.fx_frankfurter import FxFetcher, fetch_usd_jpy
from assethub.watchlist import repository as stock_repo
from assethub.watchlist.jobs import JobGate
from assethub.watchlist.logmask import KeyMaskFilter
from assethub.watchlist.margin_import import MarginImporter
from assethub.watchlist.pacing import RequestPacer
from assethub.watchlist.runner import RefreshRunner
from assethub.watchlist.schedule import schedule_loop, startup_markets
from assethub.watchlist.sources import HttpResponse, SourceDeps, SourceNetworkError
from assethub.web.rendering import render_page
from assethub.web.routes_assets import router as assets_router
from assethub.web.routes_auth import router as auth_router
from assethub.web.routes_judgement import router as judgement_router
from assethub.web.routes_margin_import import router as margin_import_router
from assethub.web.routes_pages import router as pages_router
from assethub.web.routes_portfolio import router as portfolio_router
from assethub.web.routes_pwa import router as pwa_router
from assethub.web.routes_watchlist import router as watchlist_router

logger = logging.getLogger(__name__)

# 固定の本文。例外の内容・スタックトレース・設定値は含めない（001-SPEC-02）
ERROR_PAGE = (
    '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
    "<title>エラー</title></head><body><p>サーバーでエラーが起きました</p></body></html>"
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _http_get(url, *, params, headers, timeout) -> HttpResponse:
    """本番の HTTP 取得。例外の文言（URL・ヘッダー）は残さず、通信の失敗にまとめる。"""
    try:
        response = httpx.get(url, params=params, headers=headers, timeout=timeout)
    except httpx.TimeoutException:
        raise SourceNetworkError("timeout") from None
    except httpx.TransportError:
        raise SourceNetworkError("transport") from None
    return HttpResponse(response.status_code, response.content)


def _yf_price_loader(ticker: str, *, timeout: float) -> dict:
    return stock_yfinance_price.load_raw(ticker, timeout=timeout)


def _yf_fin_loader(ticker: str, *, timeout: float) -> dict:
    return stock_yfinance_fin.load_raw(ticker, timeout=timeout)


def production_stock_deps(settings: Settings) -> SourceDeps:
    return SourceDeps(
        _http_get, _yf_price_loader, settings.jquants_api_key, _yf_fin_loader
    )


class _AppLogHandler(logging.StreamHandler):
    """アプリのログの出力先（標準エラー）。作り直すときに見分けるための型。"""


def _set_up_logging(settings: Settings) -> None:
    """取得のログを標準エラーに出し、J-Quants の鍵の値を `***` にする。

    006-SPEC-09・17。ロガーの伏せ字は子ロガーの記録に効かないので、
    出力先（ハンドラー）にも付ける。
    """
    app_logger = logging.getLogger("assethub")
    for old in [h for h in app_logger.handlers if isinstance(h, _AppLogHandler)]:
        app_logger.removeHandler(old)
    handler = _AppLogHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)

    flt = KeyMaskFilter(
        lambda: settings.jquants_api_key, lambda: settings.edinet_api_key
    )
    targets = [app_logger, handler, *logging.getLogger().handlers]
    for target in [*targets, logging.getLogger("httpx")]:
        for old in [f for f in target.filters if isinstance(f, KeyMaskFilter)]:
            target.removeFilter(old)
        target.addFilter(flt)


def create_app(
    settings: Settings,
    *,
    clock: Clock | None = None,
    fx_fetcher: FxFetcher = fetch_usd_jpy,
    sleep=asyncio.sleep,
    start_scheduler: bool = True,
    stock_deps: SourceDeps | None = None,
    edinet_http_get=_http_get,
) -> FastAPI:
    the_clock = clock if clock is not None else SystemClock()
    the_stock_deps = (
        stock_deps if stock_deps is not None else production_stock_deps(settings)
    )
    gate = JobGate()
    pacer = RequestPacer(settings, the_clock, gate.sleep)
    runner = RefreshRunner(
        settings, the_stock_deps, the_clock, time.sleep, gate=gate, pacer=pacer
    )
    importer = MarginImporter(
        settings, the_stock_deps, the_clock, gate=gate, pacer=pacer
    )
    edinet_importer = EdinetImporter(settings, edinet_http_get, the_clock)
    _set_up_logging(settings)

    def _prepare_startup() -> tuple[str, ...]:
        conn = connect(settings.db_path)
        try:
            now = the_clock.now().isoformat()
            stock_repo.close_unfinished_runs(conn, now)
            stock_repo.interrupt_running_import(conn, now)
            return startup_markets(conn, the_clock.now())
        finally:
            conn.close()

    def _has_stocks(market: str) -> bool:
        conn = connect(settings.db_path)
        try:
            return bool(stock_repo.list_codes(conn, market))
        finally:
            conn.close()

    async def _startup_fetch(markets: tuple[str, ...]) -> None:
        try:
            await asyncio.to_thread(runner.run_blocking, "startup", markets)
        except Exception:
            logger.exception("起動時の取得に失敗しました")

    def _update_once() -> None:
        # スレッドで動かすので、接続はここで開いて閉じる。
        # 期限切れセッションの掃除は、レート取得の定期実行に相乗りする（001-R-05）
        conn = connect(settings.db_path)
        try:
            SessionStore(conn, the_clock).purge_expired()
            update_rate(conn, fx_fetcher, the_clock)
        finally:
            conn.close()

    async def _job() -> None:
        await asyncio.to_thread(_update_once)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        tasks: list[asyncio.Task] = []
        markets = await asyncio.to_thread(_prepare_startup)
        if start_scheduler:
            tasks.append(
                asyncio.create_task(
                    run_periodic(_job, settings.fx_interval_seconds, sleep)
                )
            )
            if markets:
                tasks.append(asyncio.create_task(_startup_fetch(markets)))
            tasks.append(
                asyncio.create_task(
                    schedule_loop(runner, the_clock, has_stocks=_has_stocks)
                )
            )
        try:
            yield
        finally:
            # 取り込みの終了を待つスレッドは cancel で止まらないので、先に起こす
            gate.close()
            edinet_importer.close()
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.clock = the_clock
    app.state.stock_deps = the_stock_deps
    app.state.stock_runner = runner
    app.state.job_gate = gate
    app.state.request_pacer = pacer
    app.state.margin_importer = importer
    app.state.edinet_importer = edinet_importer
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(auth_router)
    app.include_router(pages_router)
    app.include_router(assets_router)
    app.include_router(portfolio_router)
    app.include_router(pwa_router)
    app.include_router(watchlist_router)
    app.include_router(margin_import_router)
    app.include_router(judgement_router)

    @app.exception_handler(StarletteHTTPException)
    async def not_found(request: Request, exc: StarletteHTTPException):
        if exc.status_code != 404 or request.url.path.startswith("/static/"):
            return await http_exception_handler(request, exc)
        return render_page(
            request,
            "not_found.html",
            title="ページが見つかりません",
            nav_key=None,
            status_code=404,
        )

    app.add_middleware(AuthMiddleware)

    @app.middleware("http")
    async def hide_unhandled_errors(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:
            # 例外の文言に設定値が入りうるので、ログには型名だけを残す
            logger.error("未処理の例外: %s", type(exc).__name__)
            return HTMLResponse(ERROR_PAGE, status_code=500)

    return app
