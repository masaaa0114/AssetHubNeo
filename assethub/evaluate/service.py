"""評価の実行の流れ（plan §1.2）。004-SPEC-01、27、29、33、37。

保存データは読むだけで、通信はしない。鍵を持たないので、`.env` も読まない。
"""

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


@dataclass(frozen=True)
class Deps:
    dataDir: Path
    contextDir: Path
    clock: Clock


def runEvaluate(x_deps: Deps, x_codes: list[str]) -> run.EvaluateRun:
    """指定の順に評価して、結果のフォルダを書く。同じコードは最初の1回だけ扱う。"""
    p_codes = tuple(dict.fromkeys(x_codes))
    p_startedAt = x_deps.clock.now()
    p_evaluateDir = x_deps.dataDir / "evaluate"
    removeLeftovers(x_deps, p_evaluateDir)
    p_rules = rules.readRules(x_deps.contextDir)
    p_companies = loadCompanies(x_deps.dataDir / "assethub.db", p_codes)
    p_evaluations = evaluateCompanies(p_companies, p_rules)
    p_run = run.EvaluateRun(
        startedAt=p_startedAt,
        codes=p_codes,
        evaluations=p_evaluations,
        comparisons=compareSectors(p_evaluations, p_rules),
        failures=(),
        rules=p_rules,
    )
    p_folder = output.writeRun(p_evaluateDir, p_startedAt, buildFiles(p_run))
    return replace(p_run, folder=p_folder)


def removeLeftovers(x_deps: Deps, x_evaluateDir: Path) -> None:
    """前の実行が残した一時フォルダを消す。消せなくても評価は続ける。"""
    try:
        output.removeLeftovers(x_evaluateDir)
    except OSError as p_err:
        p_dayLog = DayLog(x_deps.dataDir / "logs", x_deps.clock, ())
        p_dayLog.warning(
            "一時フォルダの削除", f"削除できません: {type(p_err).__name__}: {p_err}"
        )


def loadCompanies(
    x_dbPath: Path, x_codes: tuple[str, ...]
) -> tuple[saved.SavedCompany, ...]:
    """全社の分を1つの取引で読む。読む途中で保存データが変わらない。"""
    # 閉じると取引も終わる。
    with closing(db.connectReadOnly(x_dbPath)) as p_conn:
        p_conn.execute("BEGIN")
        p_list = store.load_companies(p_conn)
        return tuple(saved.loadCompany(p_conn, p_list, code) for code in x_codes)


def evaluateCompanies(
    x_companies: tuple[saved.SavedCompany, ...], x_rules: rules.Rules
) -> tuple[evaluation.Evaluation, ...]:
    """指定の順に、1社分の結果を計算する。"""
    p_medians = calculatePeerMedians(x_companies, x_rules)
    return tuple(
        evaluation.evaluateCompany(
            company, x_rules, p_medians.get(company.company.sector33)
        )
        for company in x_companies
    )


def calculatePeerMedians(
    x_companies: tuple[saved.SavedCompany, ...], x_rules: rules.Rules
) -> dict[str, dict[int, judging.PeerMedian] | None]:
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
    x_evaluations: tuple[evaluation.Evaluation, ...], x_rules: rules.Rules
) -> tuple[comparison.SectorComparison, ...]:
    """対象外でない会社が2社以上ある業種の比較。業種は指定に出てきた順。"""
    p_sectors = {}
    for each in x_evaluations:
        p_sector = each.saved.company.sector33
        if p_sector and not each.isExcluded:
            p_sectors.setdefault(p_sector, []).append(each)
    return tuple(
        comparison.compareSector(tuple(evaluations), {}, x_rules)
        for evaluations in p_sectors.values()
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
