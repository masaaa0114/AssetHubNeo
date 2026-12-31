"""株価、決算の要約、信用残高の取得（006-SPEC-01〜04）。

信用残高がプランの範囲外なら、失敗にせず「データ不足（契約外）」として残す。
"""

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from assethub import db
from assethub.data import service as data_service
from assethub.data import store
from assethub.data.raw_files import RawFiles
from assethub.evaluate import markdown
from assethub.evaluate import service as evaluate_service
from assethub.integrations import jquants
from assethub.integrations.http import FetchError, HttpClient
from assethub.judge import service as judge_service
from assethub.logs import DayLog
from assethub.masking import mask
from assethub.timing import judging, saved

LOG_PLACE = "timing fetch"
NOT_LISTED = "一覧にない（先に python -m assethub data list を実行する）"


@dataclass(frozen=True)
class CompanyFetch:
    code: str
    # (種類, 結果) の並び。
    results: tuple[tuple[str, str], ...]
    # 空なら成功。
    failures: tuple[str, ...]


@dataclass(frozen=True)
class FetchRun:
    companies: tuple[CompanyFetch, ...]
    path: Path | None
    writeError: str | None = None

    def countFailed(self) -> int:
        return sum(bool(each.failures) for each in self.companies)


class Fetcher:
    """1回の実行の部品。間隔を空けるため、1つの通信を使い回す。"""

    def __init__(self, x_deps: data_service.Deps, x_log, x_conn) -> None:
        self.deps = x_deps
        self.log = x_log
        self.conn = x_conn
        p_settings = x_deps.settings
        self.rawFiles = RawFiles(p_settings.data_dir / "raw", x_deps.clock, x_log)
        self.client = data_service.createClient(
            x_deps, "J-Quants", p_settings.jquants_interval
        )
        # 契約外と分かったら、残りの会社では呼ばない。
        self.isMarginOutOfPlan = False

    def fetchCompany(self, x_code: str) -> CompanyFetch:
        p_results = []
        p_failures = []
        for label, function in (
            ("株価", self.fetchPrices),
            ("決算の要約", self.fetchStatements),
            ("信用残高", self.fetchMargins),
        ):
            try:
                p_isFailed, p_text = function(x_code)
            except (OSError, sqlite3.Error) as p_err:
                p_isFailed, p_text = True, f"保存に失敗: {type(p_err).__name__}"
            except Exception as p_err:  # noqa: BLE001 ほかの種類と会社は続ける
                p_text = evaluate_service.describeUnexpected(p_err)
                p_isFailed = True
            p_results.append((label, p_text))
            if p_isFailed:
                p_failures.append(f"{label}：{p_text}")
        return CompanyFetch(x_code, tuple(p_results), tuple(p_failures))

    def fetchPrices(self, x_code: str) -> tuple[bool, str]:
        p_failure = data_service.updatePrices(
            self.deps, self.client, self.rawFiles, self.log, self.conn, x_code
        )
        if p_failure is not None:
            return True, p_failure.reason
        return False, f"成功 {len(store.load_prices(self.conn, x_code))}日分を保存"

    def fetchStatements(self, x_code: str) -> tuple[bool, str]:
        try:
            p_rows = self.request(jquants.fetch_statements, saved.STATEMENTS, x_code)
        except FetchError as p_err:
            return True, self.saveFailure(x_code, saved.STATEMENTS, p_err.reason)
        saved.saveStatements(self.conn, x_code, p_rows, self.deps.clock.now())
        return False, f"成功 {len(p_rows)}件"

    def fetchMargins(self, x_code: str) -> tuple[bool, str]:
        try:
            if self.isMarginOutOfPlan:
                raise FetchError(jquants.OUT_OF_PLAN_REASON)
            p_rows = self.request(jquants.fetch_margins, saved.MARGINS, x_code)
        except FetchError as p_err:
            p_text = self.saveFailure(x_code, saved.MARGINS, p_err.reason)
            self.isMarginOutOfPlan = p_err.reason == jquants.OUT_OF_PLAN_REASON
            if self.isMarginOutOfPlan:
                return False, judging.OUT_OF_PLAN
            return True, p_text
        saved.saveMargins(self.conn, x_code, p_rows, self.deps.clock.now())
        return False, f"成功 {len(p_rows)}件"

    def request(
        self,
        x_function: Callable[[HttpClient, str, str], tuple[list, list[bytes]]],
        x_kind: str,
        x_code: str,
    ) -> list:
        """取得して、生の応答を残す。"""
        p_rows, p_bodies = x_function(
            self.client, self.deps.settings.jquants_api_key, x_code
        )
        for page, body in enumerate(p_bodies, start=1):
            self.rawFiles.saveResponse(x_kind, x_code, page, body)
        return p_rows

    def saveFailure(self, x_code: str, x_kind: str, x_reason: str) -> str:
        """取れなかった理由を保存データに残す。保存済みの値は変えない。"""
        saved.saveFailure(self.conn, x_code, x_kind, x_reason, self.deps.clock.now())
        return f"J-Quants の取得に失敗: {x_reason}"


def runFetch(x_deps: data_service.Deps, x_codes: Sequence[str]) -> FetchRun:
    """指定の順に取得する。1社の失敗で止めない。"""
    p_settings = x_deps.settings
    p_startedAt = x_deps.clock.now()
    p_log = evaluate_service.SafeLog(
        DayLog(p_settings.data_dir / "logs", x_deps.clock, p_settings.secrets())
    )
    p_codes = list(dict.fromkeys(x_codes))
    p_log.deleteOld()
    p_log.info(LOG_PLACE, f"始め: 指定 {'、'.join(p_codes)}")
    try:
        p_companies = fetchCompanies(x_deps, p_log, p_codes)
        p_run = writeResult(x_deps, p_startedAt, p_companies)
    except KeyboardInterrupt:
        p_log.warning(LOG_PLACE, evaluate_service.INTERRUPTED)
        raise
    for company in p_companies:
        for failure in company.failures:
            p_log.error(company.code, failure)
    if p_run.writeError is not None:
        p_log.error("結果ファイル", f"書けない: {p_run.writeError}")
    p_log.info(LOG_PLACE, f"終わり: {describeCounts(p_run)}")
    return p_run


def fetchCompanies(x_deps, x_log, x_codes) -> tuple[CompanyFetch, ...]:
    if x_deps.settings.jquants_api_key is None:
        p_reason = data_service.MISSING_JQUANTS_KEY_REASON
        return tuple(CompanyFetch(code, (), (p_reason,)) for code in x_codes)
    p_path = x_deps.settings.data_dir / "assethub.db"
    try:
        with closing(db.connect(p_path)) as p_conn:
            p_fetcher = Fetcher(x_deps, x_log, p_conn)
            p_fetcher.rawFiles.deleteOld()
            p_listed = store.load_companies(p_conn)
            return tuple(
                p_fetcher.fetchCompany(code)
                if code in p_listed
                else CompanyFetch(code, (), (NOT_LISTED,))
                for code in x_codes
            )
    except sqlite3.Error as p_err:
        p_reason = f"{evaluate_service.NOT_OPENED}: {type(p_err).__name__}"
        return tuple(CompanyFetch(code, (), (p_reason,)) for code in x_codes)


def describeCounts(x_run: FetchRun) -> str:
    p_failed = x_run.countFailed()
    return f"成功{len(x_run.companies) - p_failed}件、失敗{p_failed}件"


def writeResult(x_deps, x_startedAt, x_companies) -> FetchRun:
    p_rows = [
        (company.code, label, text)
        for company in x_companies
        for label, text in company.results or [("全部", company.failures[0])]
    ]
    p_text = markdown.joinBlocks(
        [
            ["# 買い時の判定に使うデータの取得"],
            [f"- 実行日時：{x_startedAt.isoformat(timespec='seconds')}"],
            markdown.buildTable(("証券コード", "種類", "結果"), p_rows),
        ]
    )
    p_settings = x_deps.settings
    try:
        p_path = judge_service.writeNewFile(
            p_settings.data_dir / "timing" / "fetch",
            x_startedAt,
            "fetch",
            mask(p_text, p_settings.secrets()),
        )
    except OSError as p_err:
        return FetchRun(x_companies, None, evaluate_service.describeError(p_err))
    return FetchRun(x_companies, p_path)
