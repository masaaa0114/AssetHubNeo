"""「今が買い時か」の実行の流れ（006-SPEC-05〜18）。

会社の質と価格は judge と同じ計算を使い、分けて示す。保存データは読むだけで、
通信はしない。買値は、その回の結果にだけ残す。
"""

from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from assethub import db
from assethub.evaluate import evaluation, output, saved
from assethub.evaluate import service as evaluate_service
from assethub.judge import service as judge_service
from assethub.judge.service import Deps, JudgedCompany, JudgeRun
from assethub.timing import earnings as timing_earnings
from assethub.timing import entry as timing_entry
from assethub.timing import judging, report, rules, targets
from assethub.timing import saved as timing_saved

RUN_PLACE = "timing run"


@dataclass(frozen=True)
class TimedCompany:
    """1社の結果。失敗の会社は timing と entry と earnings がない。"""

    judged: JudgedCompany
    timing: judging.Timing | None = None
    earnings: timing_earnings.Earnings | None = None
    data: timing_saved.TimingData | None = None
    failureReasons: tuple[str, ...] = ()
    # 「今が買い時か」。
    entry: timing_entry.Entry | None = None

    @property
    def code(self) -> str:
        return self.judged.code

    @property
    def evaluation(self) -> evaluation.Evaluation | None:
        """会社の質と価格の計算。財務か株価がなければ None。"""
        return self.judged.evaluation


@dataclass(frozen=True)
class TimingRun:
    startedAt: datetime
    judgeRun: JudgeRun
    rules: rules.TimingRules
    # 指定の順。
    companies: tuple[TimedCompany, ...]
    targets: targets.Targets
    folder: Path | None = None
    writeError: str | None = None

    def listFailed(self) -> tuple[TimedCompany, ...]:
        return tuple(each for each in self.companies if each.failureReasons)


def runAndWrite(
    x_deps: Deps, x_codes: list[str], x_purchases: dict[str, judging.Purchase]
) -> TimingRun:
    """判定して結果のフォルダを書き、ログを残す。"""
    p_log = judge_service.buildLog(x_deps)
    p_log.deleteOld()
    p_log.info(RUN_PLACE, f"始め: 指定 {'、'.join(dict.fromkeys(x_codes))}")
    try:
        p_run = writeRun(x_deps, runTiming(x_deps, x_codes, x_purchases), p_log)
    except KeyboardInterrupt:
        p_log.warning(RUN_PLACE, evaluate_service.INTERRUPTED)
        raise
    except Exception as p_err:
        p_log.error(RUN_PLACE, evaluate_service.describeUnexpected(p_err))
        raise
    for company in p_run.listFailed():
        p_log.error(company.code, "、".join(company.failureReasons))
    if p_run.writeError is not None:
        p_log.error("結果の書き込み", p_run.writeError)
    p_failed = len(p_run.listFailed())
    p_succeeded = len(p_run.companies) - p_failed
    p_log.info(RUN_PLACE, f"終わり: 成功{p_succeeded}件、失敗{p_failed}件")
    return p_run


def writeRun(x_deps, x_run: TimingRun, x_log) -> TimingRun:
    """結果のフォルダを書く。保存データを開けないときは、何も書かない。"""
    p_runsDir = x_deps.dataDir / "timing" / "runs"
    evaluate_service.removeLeftovers(p_runsDir, x_log)
    if judge_service.isUnopened(x_run.judgeRun):
        return x_run
    p_files = {"summary.md": report.buildSummary(x_run)}
    for company in x_run.companies:
        if company.timing is not None:
            p_files[f"company-{company.code}.md"] = report.buildCompany(x_run, company)
    try:
        p_folder = output.writeRun(p_runsDir, x_run.startedAt, p_files)
    except OSError as p_err:
        return replace(x_run, writeError=evaluate_service.describeError(p_err))
    return replace(x_run, folder=p_folder)


def runTiming(
    x_deps: Deps, x_codes: list[str], x_purchases: dict[str, judging.Purchase]
) -> TimingRun:
    """指定の順に判定する。何も書かない。"""
    p_startedAt = x_deps.clock.now()
    p_judgeRun = judge_service.runJudge(x_deps, x_codes)
    p_rules = rules.readTimingRules(x_deps.contextDir)
    p_targets = targets.readTargets(x_deps.dataDir)
    p_companies = tuple(
        timeCompany(
            x_deps,
            each,
            p_rules,
            p_startedAt,
            x_purchases.get(each.code),
            p_targets.get(each.code),
        )
        for each in p_judgeRun.companies
    )
    return TimingRun(p_startedAt, p_judgeRun, p_rules, p_companies, p_targets)


def timeCompany(
    x_deps: Deps,
    x_judged: JudgedCompany,
    x_rules: rules.TimingRules,
    x_startedAt: datetime,
    x_purchase: judging.Purchase | None,
    x_target: targets.Target | str | None,
) -> TimedCompany:
    """思わぬ失敗は、この会社だけを失敗にする。"""
    # 財務がないだけなら、株価の判定は続ける。
    p_reasons = tuple(
        reason for reason in x_judged.failureReasons if reason != saved.NO_FINANCIALS
    )
    if p_reasons:
        return TimedCompany(x_judged, failureReasons=p_reasons)
    p_today = x_startedAt.date()
    try:
        with closing(db.connectReadOnly(x_deps.dataDir / "assethub.db")) as p_conn:
            p_data = timing_saved.loadData(p_conn, x_judged.code)
        return TimedCompany(
            x_judged,
            judging.judgeTiming(p_data, x_rules, p_today, x_purchase),
            timing_earnings.buildEarnings(p_data.statements, p_today),
            p_data,
            entry=timing_entry.judgeEntry(
                p_data, x_rules, x_target, x_judged.evaluation
            ),
        )
    except Exception as p_err:  # noqa: BLE001 ほかの会社は続ける
        p_reason = evaluate_service.describeUnexpected(p_err)
        return TimedCompany(x_judged, failureReasons=(p_reason,))
