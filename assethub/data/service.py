"""命令の全体の流れ（取得、保存、結果ファイル、ログ）。"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from urllib.request import OpenerDirector

from assethub import config, db
from assethub.clock import Clock
from assethub.data import result, store
from assethub.data.raw_files import RawFiles
from assethub.integrations import jquants
from assethub.integrations.http import FetchError, HttpClient
from assethub.logs import DayLog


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
    p_settings = x_deps.settings
    p_startedAt = x_deps.clock.now()
    p_secrets = (p_settings.edinet_api_key, p_settings.jquants_api_key)
    p_dayLog = DayLog(p_settings.data_dir / "logs", x_deps.clock, p_secrets)
    p_rawFiles = RawFiles(p_settings.data_dir / "raw", x_deps.clock, p_dayLog)
    p_rawFiles.deleteOld()
    p_dayLog.deleteOld()
    p_dayLog.info("data list", "始め")

    p_missingSettings = []
    if p_settings.jquants_api_key is None:
        p_missingSettings.append(config.JQUANTS_KEY_NAME)
        p_reason = f"足りない設定：{config.JQUANTS_KEY_NAME}"
        p_failure = result.Failure(result.LIST_TARGET, p_reason, "J-Quants")
    else:
        p_failure = updateCompanies(x_deps, p_rawFiles, p_dayLog)

    p_failures = []
    if p_failure is not None:
        p_failures.append(p_failure)
        p_dayLog.error(p_failure.target, p_failure.reason)
    p_successCount = 0 if p_failures else 1
    p_dayLog.info(
        "data list", f"終わり: 成功{p_successCount}件、失敗{len(p_failures)}件"
    )
    p_run = result.RunResult(
        startedAt=p_startedAt,
        command="list",
        codes=[],
        companies=[],
        failures=p_failures,
        missingSettings=p_missingSettings,
    )
    try:
        p_path = result.writeResult(p_run, p_settings.data_dir, p_secrets)
    except OSError as p_err:
        # 保存済みのデータは残し、理由を返して画面に出させる（002-SPEC-31）。
        p_reason = f"結果ファイルを書けない: {type(p_err).__name__}"
        p_dayLog.error("結果ファイル", p_reason)
        return replace(p_run, resultError=p_reason)
    return replace(p_run, resultPath=p_path)


def updateCompanies(
    x_deps: Deps, x_rawFiles: RawFiles, x_dayLog: DayLog
) -> result.Failure | None:
    """一覧を取得して保存する。失敗のときは保存済みの一覧を変えずに返す。"""
    p_settings = x_deps.settings
    p_client = HttpClient(
        "J-Quants",
        p_settings.jquants_interval,
        p_settings.retry_waits,
        p_settings.rate_limit_wait,
        p_settings.timeout,
        x_deps.opener,
        x_deps.sleep,
        x_deps.monotonic,
    )
    try:
        p_companies, p_bodies = jquants.fetch_companies(
            p_client, p_settings.jquants_api_key
        )
    except FetchError as p_err:
        p_reason = f"J-Quants の取得に失敗: {p_err.reason}"
        return result.Failure(result.LIST_TARGET, p_reason, "J-Quants")

    try:
        for page, body in enumerate(p_bodies, start=1):
            x_rawFiles.saveResponse("master", "all", page, body)
        if not p_companies:
            p_reason = "J-Quants の取得に失敗: 一覧が0件"
            return result.Failure(result.LIST_TARGET, p_reason, "J-Quants")
        with closing(db.connect(p_settings.data_dir / "assethub.db")) as p_conn:
            store.save_companies(p_conn, p_companies, x_deps.clock.now())
    except (OSError, sqlite3.Error) as p_err:
        p_reason = f"保存に失敗: {type(p_err).__name__}"
        return result.Failure(result.LIST_TARGET, p_reason, "保存")

    x_dayLog.info(result.LIST_TARGET, f"成功 {len(p_companies)}社")
    return None
