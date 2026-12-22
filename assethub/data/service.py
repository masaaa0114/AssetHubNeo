"""命令の全体の流れ（取得、保存、結果ファイル、ログ）。"""

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from urllib.request import OpenerDirector

from assethub import config, db
from assethub.clock import Clock
from assethub.data import documents, result, store
from assethub.data.raw_files import RawFiles
from assethub.integrations import jquants
from assethub.integrations.http import FetchError, HttpClient
from assethub.logs import DayLog

MISSING_KEY_REASON = f"足りない設定：{config.JQUANTS_KEY_NAME}"


@dataclass(frozen=True)
class Deps:
    """命令の部品。テストでは時計、通信、待つ関数を差し替える。"""

    settings: config.Settings
    clock: Clock
    opener: OpenerDirector
    sleep: Callable[[float], None]
    monotonic: Callable[[], float]


def run_list(x_deps: Deps) -> result.RunResult:
    """上場企業の一覧を取り直して保存し、結果ファイルを作る（002-SPEC-01）。"""
    p_startedAt = x_deps.clock.now()
    p_dayLog, p_rawFiles = startRun(x_deps, "list")

    p_client = createClient(x_deps)
    p_failures = []
    p_failure = updateCompanies(x_deps, p_client, p_rawFiles, p_dayLog)
    if p_failure is not None:
        addFailure(p_failures, p_dayLog, p_failure)
    p_run = result.RunResult(
        startedAt=p_startedAt,
        command="list",
        codes=[],
        companies=[],
        failures=p_failures,
        missingSettings=findMissingSettings(x_deps.settings),
    )
    return finishRun(x_deps, p_run, p_dayLog)


def run_fetch(
    x_deps: Deps, x_codes: Sequence[str], x_refetch: bool
) -> result.RunResult:
    """一覧を取り直してから、指定の順に各社の株価を保存する（002-SPEC-03）。

    x_refetch は書類の取り直しの指定。株価はいつも取り直すので、ここでは使わない。
    """
    p_startedAt = x_deps.clock.now()
    p_dayLog, p_rawFiles = startRun(x_deps, "fetch")

    p_client = createClient(x_deps)
    p_failures = []
    p_listFailure = updateCompanies(x_deps, p_client, p_rawFiles, p_dayLog)
    if p_listFailure is not None:
        addFailure(p_failures, p_dayLog, p_listFailure)

    p_codes = list(dict.fromkeys(x_codes))
    p_companies = []
    with closing(db.connect(x_deps.settings.data_dir / "assethub.db")) as p_conn:
        p_listed = store.load_companies(p_conn)
        for code in p_codes:
            # 一覧が空なのは、今回の取得に失敗し、保存済みもないとき（002-SPEC-02）。
            if not p_listed:
                p_failure = result.Failure(code, "企業の一覧がない")
            elif code not in p_listed:
                p_failure = result.Failure(code, "一覧にない")
            else:
                p_failure = updatePrices(
                    x_deps, p_client, p_rawFiles, p_dayLog, p_conn, code
                )
            if p_failure is not None:
                addFailure(p_failures, p_dayLog, p_failure)
            p_succeeded = p_failure is None
            p_companies.append(loadCompanyResult(p_conn, code, p_succeeded))
    p_run = result.RunResult(
        startedAt=p_startedAt,
        command="fetch",
        codes=p_codes,
        companies=p_companies,
        failures=p_failures,
        missingSettings=findMissingSettings(x_deps.settings),
    )
    return finishRun(x_deps, p_run, p_dayLog)


def loadCompanyResult(
    x_conn: sqlite3.Connection, x_code: str, x_succeeded: bool
) -> result.CompanyResult:
    """結果ファイルに出す、1社の保存されている内容と書類の注意。"""
    return result.CompanyResult(
        x_code,
        x_succeeded,
        store.load_prices(x_conn, x_code),
        store.load_years(x_conn, x_code),
        documents.find_notices(x_conn, x_code),
    )


def startRun(x_deps: Deps, x_command: str) -> tuple[DayLog, RawFiles]:
    """古い生ファイルとログを消し、始めのログを残す。"""
    p_settings = x_deps.settings
    p_dayLog = DayLog(p_settings.data_dir / "logs", x_deps.clock, p_settings.secrets())
    p_rawFiles = RawFiles(p_settings.data_dir / "raw", x_deps.clock, p_dayLog)
    p_rawFiles.deleteOld()
    p_dayLog.deleteOld()
    p_dayLog.info(f"data {x_command}", "始め")
    return p_dayLog, p_rawFiles


def addFailure(
    x_failures: list[result.Failure], x_dayLog: DayLog, x_failure: result.Failure
) -> None:
    """失敗を集め、ログにも残す。"""
    x_failures.append(x_failure)
    x_dayLog.error(x_failure.target, x_failure.reason)


def finishRun(
    x_deps: Deps, x_run: result.RunResult, x_dayLog: DayLog
) -> result.RunResult:
    """終わりのログを残し、結果ファイルを作る。"""
    p_settings = x_deps.settings
    x_dayLog.info(
        f"data {x_run.command}",
        f"終わり: 成功{x_run.successCount}件、失敗{len(x_run.failures)}件",
    )
    try:
        p_path = result.writeResult(x_run, p_settings.data_dir, p_settings.secrets())
    except OSError as p_err:
        # 保存済みのデータは残し、理由を返して画面に出させる（002-SPEC-31）。
        p_reason = f"結果ファイルを書けない: {type(p_err).__name__}"
        x_dayLog.error("結果ファイル", p_reason)
        return replace(x_run, resultError=p_reason)
    return replace(x_run, resultPath=p_path)


def createClient(x_deps: Deps) -> HttpClient:
    """J-Quants の呼び出し。間隔を空けるため、1回の実行で1つを使い回す。"""
    p_settings = x_deps.settings
    return HttpClient(
        "J-Quants",
        p_settings.jquants_interval,
        p_settings.retry_waits,
        p_settings.rate_limit_wait,
        p_settings.timeout,
        x_deps.opener,
        x_deps.sleep,
        x_deps.monotonic,
    )


def updatePrices(
    x_deps: Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_dayLog: DayLog,
    x_conn: sqlite3.Connection,
    x_code: str,
) -> result.Failure | None:
    """1社の株価を取り直して保存する（002-SPEC-22）。

    失敗のときは保存済みの株価を変えずに返す。
    """
    p_key = x_deps.settings.jquants_api_key
    if p_key is None:
        return result.Failure(x_code, MISSING_KEY_REASON, "J-Quants")
    try:
        p_prices, p_bodies = jquants.fetch_prices(x_client, p_key, x_code)
    except FetchError as p_err:
        return fetchFailure(x_code, p_err.reason)

    try:
        for page, body in enumerate(p_bodies, start=1):
            x_rawFiles.saveResponse("prices", x_code, page, body)
        store.save_prices(x_conn, x_code, p_prices, x_deps.clock.now())
    except (OSError, sqlite3.Error) as p_err:
        return saveFailure(x_code, p_err)

    x_dayLog.info(x_code, f"株価 成功 {len(p_prices)}日")
    return None


def fetchFailure(x_target: str, x_detail: str) -> result.Failure:
    """J-Quants の取得の失敗。"""
    return result.Failure(x_target, f"J-Quants の取得に失敗: {x_detail}", "J-Quants")


def saveFailure(x_target: str, x_error: Exception) -> result.Failure:
    """生ファイルか保存データに書けない失敗。例外の文は出さず、種類だけを出す。"""
    p_reason = f"保存に失敗: {type(x_error).__name__}"
    return result.Failure(x_target, p_reason, "保存")


def findMissingSettings(x_settings: config.Settings) -> list[str]:
    """呼び出す連携先のうち、`.env` に鍵がないものの項目名。"""
    return [config.JQUANTS_KEY_NAME] if x_settings.jquants_api_key is None else []


def updateCompanies(
    x_deps: Deps, x_client: HttpClient, x_rawFiles: RawFiles, x_dayLog: DayLog
) -> result.Failure | None:
    """一覧を取得して保存する。失敗のときは保存済みの一覧を変えずに返す。"""
    p_settings = x_deps.settings
    if p_settings.jquants_api_key is None:
        return result.Failure(result.LIST_TARGET, MISSING_KEY_REASON, "J-Quants")
    try:
        p_companies, p_bodies = jquants.fetch_companies(
            x_client, p_settings.jquants_api_key
        )
    except FetchError as p_err:
        return fetchFailure(result.LIST_TARGET, p_err.reason)

    try:
        for page, body in enumerate(p_bodies, start=1):
            x_rawFiles.saveResponse("master", "all", page, body)
        if not p_companies:
            return fetchFailure(result.LIST_TARGET, "一覧が0件")
        with closing(db.connect(p_settings.data_dir / "assethub.db")) as p_conn:
            store.save_companies(p_conn, p_companies, x_deps.clock.now())
    except (OSError, sqlite3.Error) as p_err:
        return saveFailure(result.LIST_TARGET, p_err)

    x_dayLog.info(result.LIST_TARGET, f"成功 {len(p_companies)}社")
    return None
