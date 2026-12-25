"""評価の実行の流れ（plan §1.2）。004-SPEC-01、02、27、29、33、37、38。

保存データは読むだけで、通信はしない。鍵を持たないので、`.env` も読まない。
"""

import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from assethub import db
from assethub.clock import Clock
from assethub.data import store
from assethub.evaluate import (
    company_report,
    comparison,
    evaluation,
    figures,
    judging,
    output,
    overview_report,
    rules,
    run,
    saved,
)
from assethub.logs import DayLog

NOT_OPENED = "保存データを開けない"
UNEXPECTED = "予想外のエラー"
INTERRUPTED = "中断しました"


@dataclass(frozen=True)
class Deps:
    dataDir: Path
    contextDir: Path
    clock: Clock


class SafeLog:
    """書けないときは標準エラーに出して、評価を続ける日ごとのログ（004-SPEC-38）。"""

    def __init__(self, x_dayLog: DayLog) -> None:
        self.dayLog = x_dayLog

    def info(self, x_place: str, x_message: str) -> None:
        self.call(self.dayLog.info, x_place, x_message)

    def warning(self, x_place: str, x_message: str) -> None:
        self.call(self.dayLog.warning, x_place, x_message)

    def error(self, x_place: str, x_message: str) -> None:
        self.call(self.dayLog.error, x_place, x_message)

    def deleteOld(self) -> None:
        self.call(self.dayLog.deleteOld)

    def call(self, x_function: Callable[..., None], *x_args: str) -> None:
        try:
            x_function(*x_args)
        except OSError as p_err:
            print(f"ログを書けない: {describeError(p_err)}", file=sys.stderr)


def runEvaluate(x_deps: Deps, x_codes: list[str]) -> run.EvaluateRun:
    """指定の順に評価して、結果のフォルダを書く。同じコードは最初の1回だけ扱う。

    実行の始め、終わり、会社の失敗はログに残す（004-SPEC-38）。
    """
    p_codes = tuple(dict.fromkeys(x_codes))
    # 鍵を持たないので、伏せる値はない。
    p_log = SafeLog(DayLog(x_deps.dataDir / "logs", x_deps.clock, ()))
    p_log.deleteOld()
    p_log.info("評価の開始", f"指定: {'、'.join(p_codes)}")
    try:
        p_run = evaluateAndWrite(x_deps, p_codes, p_log)
    except KeyboardInterrupt:
        p_log.warning("評価の終了", INTERRUPTED)
        raise
    logResult(p_log, p_run)
    return p_run


def evaluateAndWrite(
    x_deps: Deps, x_codes: tuple[str, ...], x_log: SafeLog
) -> run.EvaluateRun:
    """読んで、計算して、書く。

    保存データを開けないときは、全社を失敗にして、何も書かない（004-SPEC-02）。
    結果を書けないときは、理由を writeError に入れて返す（004-SPEC-29）。
    """
    p_startedAt = x_deps.clock.now()
    p_evaluateDir = x_deps.dataDir / "evaluate"
    removeLeftovers(p_evaluateDir, x_log)
    p_empty = run.EvaluateRun(
        startedAt=p_startedAt,
        codes=x_codes,
        evaluations=(),
        comparisons=(),
        failures=(),
        rules=rules.readRules(x_deps.contextDir),
    )
    try:
        p_companies, p_failures = loadCompanies(x_deps.dataDir / "assethub.db", x_codes)
    except sqlite3.Error:
        p_failures = tuple(
            run.FailedCompany(code, None, None, (NOT_OPENED,)) for code in x_codes
        )
        return replace(p_empty, failures=p_failures)
    p_run, p_files = calculateRun(replace(p_empty, failures=p_failures), p_companies)
    try:
        p_folder = output.writeRun(p_evaluateDir, p_startedAt, p_files)
    except OSError as p_err:
        return replace(p_run, writeError=describeError(p_err))
    return replace(p_run, folder=p_folder)


def logResult(x_log: SafeLog, x_run: run.EvaluateRun) -> None:
    """会社の失敗、書けない理由、実行の終わり。"""
    for failure in x_run.failures:
        x_log.error(failure.code, "、".join(failure.reasons))
    if x_run.writeError is not None:
        x_log.error("結果の書き込み", x_run.writeError)
    p_message = f"成功{len(x_run.evaluations)}件、失敗{len(x_run.failures)}件"
    if x_run.folder is not None:
        p_message += f"、結果のフォルダ: {x_run.folder}"
    x_log.info("評価の終了", p_message)


def removeLeftovers(x_evaluateDir: Path, x_log: SafeLog) -> None:
    """前の実行が残した一時フォルダを消す。消せなくても評価は続ける。"""
    try:
        output.removeLeftovers(x_evaluateDir)
    except OSError as p_err:
        x_log.warning("一時フォルダの削除", f"削除できません: {describeError(p_err)}")


def describeError(x_error: Exception) -> str:
    return f"{type(x_error).__name__}: {x_error}"


def loadCompanies(
    x_dbPath: Path, x_codes: tuple[str, ...]
) -> tuple[tuple[saved.SavedCompany, ...], tuple[run.FailedCompany, ...]]:
    """(読めた会社, 失敗の会社)。全社の分を1つの取引で読み、途中で変わらない。

    保存データを開けなければ sqlite3.Error。1社を読む途中の失敗は、その会社だけ。
    """
    p_companies = []
    p_failures = []
    # 閉じると取引も終わる。
    with closing(db.connectReadOnly(x_dbPath)) as p_conn:
        p_conn.execute("BEGIN")
        p_list = store.load_companies(p_conn)
        for code in x_codes:
            try:
                p_companies.append(saved.loadCompany(p_conn, p_list, code))
            except saved.CompanyFailure as p_err:
                p_failures.append(buildFailure(code, p_list.get(code), p_err.reasons))
            except Exception as p_err:  # noqa: BLE001 ほかの会社は続ける
                p_reasons = (describeUnexpected(p_err),)
                p_failures.append(buildFailure(code, p_list.get(code), p_reasons))
    return tuple(p_companies), tuple(p_failures)


def buildFailure(
    x_code: str, x_company: store.Company | None, x_reasons: tuple[str, ...]
) -> run.FailedCompany:
    """一覧にない会社は、社名と業種を持たない。"""
    p_name = None if x_company is None else x_company.name
    p_sector = None if x_company is None else x_company.sector33
    return run.FailedCompany(x_code, p_name, p_sector, x_reasons)


def describeUnexpected(x_error: Exception) -> str:
    return f"{UNEXPECTED}: {type(x_error).__name__}"


def calculateRun(
    x_run: run.EvaluateRun, x_companies: tuple[saved.SavedCompany, ...]
) -> tuple[run.EvaluateRun, dict[str, str]]:
    """(実行の結果, {ファイル名: 文字})。

    予想外のエラーの会社は失敗にして外し、残りの会社で最初からやり直す。
    外した会社の数字は、中央値にも比較にも残らない。
    """
    p_run = x_run
    p_companies = x_companies
    while True:
        try:
            return buildResult(p_run, p_companies)
        except Exception:
            p_found = findFailingCompany(p_run, p_companies)
            if p_found is None:
                # どの会社のせいでもないので、命令全体の失敗にする。
                raise
            p_failed, p_error = p_found
            p_failure = buildFailure(
                p_failed.company.code,
                p_failed.company,
                (describeUnexpected(p_error),),
            )
            p_companies = tuple(each for each in p_companies if each is not p_failed)
            p_run = replace(p_run, failures=(*p_run.failures, p_failure))


def findFailingCompany(
    x_run: run.EvaluateRun, x_companies: tuple[saved.SavedCompany, ...]
) -> tuple[saved.SavedCompany, Exception] | None:
    """(その会社の数字だけで計算が失敗する会社, エラー)。なければ None。"""
    for company in x_companies:
        p_alone = replace(x_run, codes=(company.company.code,), failures=())
        try:
            # 同じ会社を2社分渡して、中央値と比較の段もこの会社の数字だけで通す。
            buildResult(p_alone, (company, company))
        except Exception as p_err:  # noqa: BLE001 どの会社のエラーかを調べる
            return company, p_err
    return None


def buildResult(
    x_run: run.EvaluateRun, x_companies: tuple[saved.SavedCompany, ...]
) -> tuple[run.EvaluateRun, dict[str, str]]:
    """計算から文書の文字まで。何も書かない。"""
    p_evaluations = evaluateCompanies(x_companies, x_run.failures, x_run.rules)
    p_comparisons = compareSectors(p_evaluations, x_run.failures, x_run.rules)
    p_run = replace(x_run, evaluations=p_evaluations, comparisons=p_comparisons)
    return p_run, buildFiles(p_run)


def evaluateCompanies(
    x_companies: tuple[saved.SavedCompany, ...],
    x_failures: tuple[run.FailedCompany, ...],
    x_rules: rules.Rules,
) -> tuple[evaluation.Evaluation, ...]:
    """指定の順に、1社分の結果を計算する。"""
    p_medians = calculatePeerMedians(x_companies, x_rules)
    p_sectors = [company.company.sector33 for company in x_companies]
    for sector in run.listSectorsLosingPeers(p_sectors, x_failures):
        p_medians[sector] = judging.PEERS_FAILED
    return tuple(
        evaluation.evaluateCompany(
            company, x_rules, p_medians.get(company.company.sector33)
        )
        for company in x_companies
    )


def calculatePeerMedians(
    x_companies: tuple[saved.SavedCompany, ...], x_rules: rules.Rules
) -> dict[str, dict[int, judging.PeerMedian] | str | None]:
    """{業種: BS-2 の年度ごとの中央値}。相手は、同じ業種で対象外でない会社。"""
    p_peers = {}
    for company in x_companies:
        p_stop = judging.findStop(company, x_rules)
        p_isExcluded = p_stop is not None and p_stop[0] == figures.EXCLUDED
        if company.company.sector33 and not p_isExcluded:
            p_peers.setdefault(company.company.sector33, []).append(company)
    with figures.exactContext():
        return {
            sector: judging.peerMedians(tuple(companies), x_rules)
            for sector, companies in p_peers.items()
        }


def compareSectors(
    x_evaluations: tuple[evaluation.Evaluation, ...],
    x_failures: tuple[run.FailedCompany, ...],
    x_rules: rules.Rules,
) -> tuple[comparison.SectorComparison, ...]:
    """対象外でない会社が2社以上ある業種の比較。業種は指定に出てきた順。

    同じ業種の失敗の会社は、外した会社として理由を渡す。
    """
    p_sectors = {}
    for each in x_evaluations:
        p_sector = each.saved.company.sector33
        if p_sector and not each.isExcluded:
            p_sectors.setdefault(p_sector, []).append(each)
    return tuple(
        comparison.compareSector(
            tuple(evaluations),
            {
                failure.code: "、".join(failure.reasons)
                for failure in x_failures
                if failure.sector == sector
            },
            x_rules,
        )
        for sector, evaluations in p_sectors.items()
        if len(evaluations) >= 2
    )


def buildFiles(x_run: run.EvaluateRun) -> dict[str, str]:
    """{ファイル名: 文字}。"""
    p_files = {
        "summary.md": overview_report.buildSummary(x_run),
        "comparison.md": overview_report.buildComparison(x_run),
    }
    for each in x_run.evaluations:
        p_name = f"company-{each.saved.company.code}.md"
        p_files[p_name] = company_report.buildCompanyReport(x_run, each)
    return p_files
