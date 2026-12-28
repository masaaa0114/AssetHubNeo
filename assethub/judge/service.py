"""`judge` の命令が使う場所と時計、分析の流れ、結果のファイルの書き方、
保存と確定のログ。

鍵も通信も持たないので、`.env` も設定も読まない。
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path

from assethub import db
from assethub.clock import Clock
from assethub.evaluate import output, overview_report, run, saved
from assethub.evaluate import rules as evaluate_rules
from assethub.evaluate import service as evaluate_service
from assethub.evaluate.evaluation import Evaluation
from assethub.judge import (
    company_report,
    criteria,
    history,
    material_store,
    qualitative,
    signals,
    summary_report,
    verdict,
)
from assethub.judge import rules as judge_rules

# 型の名前は、同じ名前の欄（evaluation など）に隠れないように直接読み込む。
from assethub.judge.criteria import Finding
from assethub.judge.material_store import YearMaterial
from assethub.judge.qualitative import Assessment
from assethub.judge.verdict import Verdict
from assethub.logs import DayLog

FILE_TIME_FORMAT = "%Y-%m-%d_%H%M%S"
RUN_PLACE = "judge run"


@dataclass(frozen=True)
class Deps:
    dataDir: Path
    contextDir: Path
    clock: Clock


@dataclass(frozen=True)
class QualitativeCommand:
    """定性評価ファイルを書く命令の、名前と言葉。"""

    name: str
    done: str
    # 検査するファイルの名前の、証券コードより後ろ。
    fileSuffix: str


SAVE_DRAFT = QualitativeCommand("save-draft", "下書きの保存", qualitative.DRAFT_SUFFIX)
CONFIRM = QualitativeCommand("confirm", "確定", ".yaml")


@dataclass(frozen=True)
class NewPeriodMark:
    """確定の後に新しい決算がある印の、2つの決算期。"""

    confirmedPeriodEnd: date
    latestPeriodEnd: date


@dataclass(frozen=True)
class JudgedCompany:
    """分析した1社。失敗の会社は、評価より後ろの欄が空（plan §1.8 の表）。"""

    code: str
    # 一覧になければ None。
    name: str | None
    sector: str | None
    evaluation: Evaluation | None = None
    assessment: Assessment | None = None
    materials: tuple[YearMaterial, ...] = ()
    criteria: tuple[Finding, ...] = ()
    signals: tuple[Finding, ...] = ()
    # 区分を付けない失敗の会社は None。
    verdict: Verdict | None = None
    failureReasons: tuple[str, ...] = ()
    newPeriodMark: NewPeriodMark | None = None
    # 確定と違う下書きがあるか。
    hasNewDraft: bool = False
    # 定性評価ファイルを読めないときの、ファイル名と理由。assessment は None。
    assessmentProblem: str | None = None

    def fetchCommand(self) -> str | None:
        """保存した財務か株価がない会社に案内する命令。ほかの会社は None。"""
        if self.evaluation is None and lacksSavedData(self.failureReasons):
            return f"python -m assethub data fetch {self.code}"
        return None


@dataclass(frozen=True)
class JudgeRun:
    """1回の分析の結果。"""

    evaluateRun: run.EvaluateRun
    # 指定の順。
    companies: tuple[JudgedCompany, ...]
    sectors: tuple[verdict.SectorOutcome, ...]
    history: history.HistoryResult
    judgeRules: judge_rules.JudgeRules
    # {証券コード: 読んだ時点の定性評価ファイルの中身}。ファイルがある会社だけ。
    qualitativeCopies: dict[str, bytes]
    # 結果を書いたフォルダ。書いていなければ None。
    folder: Path | None = None
    writeError: str | None = None

    def listFailed(self) -> tuple[JudgedCompany, ...]:
        """失敗の会社。指定の順。"""
        return tuple(each for each in self.companies if each.failureReasons)


def analyzeAndWrite(x_deps: Deps, x_codes: list[str]) -> JudgeRun:
    """古いログを消し、分析して結果のフォルダを書き、ログを残す。

    ログには、始め、終わり、会社の成功と失敗、中断を残す（005-SPEC-31）。
    """
    p_log = buildLog(x_deps)
    p_log.deleteOld()
    p_log.info(RUN_PLACE, f"始め: 指定 {'、'.join(dict.fromkeys(x_codes))}")
    try:
        p_run = writeAnalysis(x_deps, x_codes, p_log)
    except KeyboardInterrupt:
        p_log.warning(RUN_PLACE, evaluate_service.INTERRUPTED)
        raise
    except Exception as p_err:
        p_log.error(RUN_PLACE, evaluate_service.describeUnexpected(p_err))
        raise
    logRun(p_log, p_run)
    return p_run


def logRun(x_log: evaluate_service.SafeLog, x_run: JudgeRun) -> None:
    """会社の成功と失敗、書けない理由、実行の終わり。"""
    for company in x_run.companies:
        if company.failureReasons:
            x_log.error(company.code, "、".join(company.failureReasons))
        else:
            x_log.info(company.code, "分析 成功")
    if x_run.writeError is not None:
        x_log.error("結果の書き込み", x_run.writeError)
    p_failedCount = len(x_run.listFailed())
    p_successCount = len(x_run.companies) - p_failedCount
    x_log.info(RUN_PLACE, f"終わり: 成功{p_successCount}件、失敗{p_failedCount}件")


def writeAnalysis(
    x_deps: Deps, x_codes: list[str], x_log: evaluate_service.SafeLog
) -> JudgeRun:
    """分析して、結果のフォルダを書く（005-SPEC-29）。

    保存データを開けないときは、何も書かない（005-SPEC-03）。
    結果を書けないときは、理由を writeError に入れて返す。
    """
    p_runsDir = getRunsDir(x_deps.dataDir)
    evaluate_service.removeLeftovers(p_runsDir, x_log)
    p_run = runJudge(x_deps, x_codes)
    if isUnopened(p_run):
        return p_run
    p_reports, p_errors = buildReports(p_run)
    if p_errors:
        p_run = failCompanies(x_deps, p_run, p_errors)
    p_files = buildRunFiles(p_run, p_reports)
    try:
        p_folder = output.writeRun(p_runsDir, p_run.evaluateRun.startedAt, p_files)
    except OSError as p_err:
        return replace(p_run, writeError=evaluate_service.describeError(p_err))
    return replace(p_run, folder=p_folder)


def getRunsDir(x_dataDir: Path) -> Path:
    """実行の結果のフォルダを並べる場所。"""
    return x_dataDir / "judge" / "runs"


def isUnopened(x_run: JudgeRun) -> bool:
    """保存データを開けなかったか。"""
    return any(
        evaluate_service.NOT_OPENED in each.failureReasons for each in x_run.companies
    )


def buildLog(x_deps: Deps) -> evaluate_service.SafeLog:
    """日ごとのログ。鍵を持たないので、伏せる値はない。"""
    return evaluate_service.SafeLog(DayLog(x_deps.dataDir / "logs", x_deps.clock, ()))


def buildReports(x_run: JudgeRun) -> tuple[dict[str, str], dict[str, str]]:
    """({ファイル名: 会社のレポート}, {作れなかった会社の証券コード: 理由})。"""
    p_reports = {}
    p_errors = {}
    for each in x_run.companies:
        if each.evaluation is None:
            continue
        try:
            p_text = company_report.buildCompanyReport(x_run, each)
        except Exception as p_err:  # noqa: BLE001 ほかの会社は続ける
            p_errors[each.code] = evaluate_service.describeUnexpected(p_err)
            continue
        p_reports[f"company-{each.code}.md"] = p_text
    return p_reports, p_errors


def failCompanies(x_deps: Deps, x_run: JudgeRun, x_errors: dict[str, str]) -> JudgeRun:
    """x_errors の会社を失敗にして、業種の結論と区分の変化を出し直す。"""
    p_companies = tuple(
        buildUnexpectedFailure(each.code, each.name, each.sector, x_errors[each.code])
        if each.code in x_errors
        else each
        for each in x_run.companies
    )
    return replace(
        x_run,
        companies=p_companies,
        sectors=verdict.concludeSectors(p_companies),
        history=compareCompanies(x_deps, x_run.evaluateRun, p_companies),
    )


def compareCompanies(
    x_deps: Deps,
    x_evaluateRun: run.EvaluateRun,
    x_companies: tuple[JudgedCompany, ...],
) -> history.HistoryResult:
    """前の実行と区分を比べる。"""
    return history.compareWithPrevious(
        getRunsDir(x_deps.dataDir),
        x_evaluateRun.startedAt,
        x_evaluateRun.rules.versions,
        x_companies,
    )


def buildUnexpectedFailure(
    x_code: str, x_name: str, x_sector: str, x_reason: str
) -> JudgedCompany:
    """思わぬ失敗の会社。区分を付けず、理由だけを持つ（plan §1.8 の表）。"""
    return JudgedCompany(x_code, x_name, x_sector, failureReasons=(x_reason,))


def buildRunFiles(x_run: JudgeRun, x_reports: dict[str, str]) -> dict[str, str | bytes]:
    """spec §3 の実行の結果のフォルダの {ファイル名: 中身}。"""
    p_evaluateRun = x_run.evaluateRun
    p_files = {
        "summary.md": summary_report.buildSummary(x_run),
        "comparison.md": overview_report.buildComparison(p_evaluateRun),
        history.VERDICTS_FILE: history.buildVerdictsFile(
            p_evaluateRun.startedAt, p_evaluateRun.rules.versions, x_run.companies
        ),
    }
    p_files.update(x_reports)
    for code, content in x_run.qualitativeCopies.items():
        p_files[f"qualitative/{code}.yaml"] = content
    return p_files


def readQualitativeCopies(
    x_dataDir: Path, x_codes: tuple[str, ...]
) -> dict[str, bytes]:
    """指定した会社の、定性評価ファイルの中身。ないファイルは含めない。"""
    p_copies = {}
    for code in x_codes:
        # 英数字でないコードは、パスに使わない。
        if qualitative.checkCode(code):
            continue
        try:
            p_path = qualitative.getQualitativePath(x_dataDir, code)
            p_copies[code] = p_path.read_bytes()
        except OSError:
            # 読めないファイルは写せない。理由は分析の側が出す。
            continue
    return p_copies


def runJudge(x_deps: Deps, x_codes: list[str]) -> JudgeRun:
    """指定の順に分析する。同じコードは最初の1回だけ扱う。何も書かない。"""
    p_codes = tuple(dict.fromkeys(x_codes))
    try:
        p_evaluateRun = calculateEvaluation(x_deps, p_codes)
    except sqlite3.Error:
        p_failures = tuple(
            run.FailedCompany(code, None, None, (evaluate_service.NOT_OPENED,))
            for code in p_codes
        )
        p_evaluateRun = replace(buildEmptyRun(x_deps, p_codes), failures=p_failures)
    p_judgeRules = judge_rules.readJudgeRules(x_deps.contextDir)
    p_evaluations = {
        each.saved.company.code: each for each in p_evaluateRun.evaluations
    }
    p_failed = {each.code: each for each in p_evaluateRun.failures}
    p_copies = readQualitativeCopies(x_deps.dataDir, p_codes)
    p_companies = tuple(
        judgeCompany(x_deps, p_evaluations[code], p_evaluateRun.rules, p_judgeRules)
        if code in p_evaluations
        else buildFailedCompany(p_failed[code], p_judgeRules)
        for code in p_codes
    )
    return JudgeRun(
        p_evaluateRun,
        p_companies,
        verdict.concludeSectors(p_companies),
        compareCompanies(x_deps, p_evaluateRun, p_companies),
        p_judgeRules,
        p_copies,
    )


def buildEmptyRun(x_deps: Deps, x_codes: tuple[str, ...]) -> run.EvaluateRun:
    """ルールを読んだだけの、`evaluate` の実行の結果。"""
    return run.EvaluateRun(
        startedAt=x_deps.clock.now(),
        codes=x_codes,
        evaluations=(),
        comparisons=(),
        failures=(),
        rules=evaluate_rules.readRules(x_deps.contextDir),
    )


def calculateEvaluation(x_deps: Deps, x_codes: tuple[str, ...]) -> run.EvaluateRun:
    """指定した会社をまとめて、`evaluate` と同じ計算をする。何も書かない。

    保存データを開けなければ sqlite3.Error。
    """
    p_companies, p_failures = evaluate_service.loadCompanies(
        x_deps.dataDir / "assethub.db", x_codes
    )
    p_run = replace(buildEmptyRun(x_deps, x_codes), failures=p_failures)
    return evaluate_service.calculateRun(p_run, p_companies)[0]


def judgeCompany(
    x_deps: Deps,
    x_evaluation: Evaluation,
    x_rules: evaluate_rules.Rules,
    x_judgeRules: judge_rules.JudgeRules,
) -> JudgedCompany:
    """評価できた1社の定性評価と材料を読み、基準、合図、区分を出す。

    思わぬ失敗は、この会社だけを失敗にする。
    """
    p_company = x_evaluation.saved.company
    try:
        p_path = qualitative.getQualitativePath(x_deps.dataDir, p_company.code)
        p_assessment, p_confirmedPeriodEnd, p_problem = loadAssessment(p_path)
        if p_problem:
            p_verdict = verdict.decideUnreadableAssessment(x_judgeRules)
        else:
            p_verdict = verdict.decideVerdict(x_evaluation, p_assessment, x_judgeRules)
        with closing(db.connectReadOnly(x_deps.dataDir / "assethub.db")) as p_conn:
            p_materials = material_store.loadMaterials(p_conn, p_company.code)
        return JudgedCompany(
            p_company.code,
            p_company.name,
            p_company.sector33,
            evaluation=x_evaluation,
            assessment=p_assessment,
            materials=p_materials,
            criteria=criteria.judgeCriteria(
                x_evaluation, p_assessment, x_rules, x_judgeRules
            ),
            signals=signals.judgeSignals(
                x_evaluation, p_assessment, x_rules, x_judgeRules
            ),
            verdict=p_verdict,
            newPeriodMark=markNewPeriod(
                p_confirmedPeriodEnd, x_evaluation.saved.latestPeriodEnd
            ),
            hasNewDraft=hasNewDraft(p_assessment),
            assessmentProblem=p_problem,
        )
    except Exception as p_err:  # noqa: BLE001 ほかの会社は続ける
        return buildUnexpectedFailure(
            p_company.code,
            p_company.name,
            p_company.sector33,
            evaluate_service.describeUnexpected(p_err),
        )


def loadAssessment(
    x_path: Path,
) -> tuple[Assessment | None, date | None, str | None]:
    """(定性評価, 確定したときの決算期, 読めないときのファイル名と理由)。"""
    try:
        return (*readAssessment(x_path), None)
    except qualitative.UnreadableAssessment as p_err:
        return None, None, f"{x_path.name}: {p_err.reason}"


def markNewPeriod(
    x_confirmedPeriodEnd: date | None, x_latestPeriodEnd: date
) -> NewPeriodMark | None:
    """確定したときより新しい決算期があれば、印。"""
    if x_confirmedPeriodEnd is None or x_latestPeriodEnd <= x_confirmedPeriodEnd:
        return None
    return NewPeriodMark(x_confirmedPeriodEnd, x_latestPeriodEnd)


def readAssessment(x_path: Path) -> tuple[Assessment | None, date | None]:
    """(定性評価, 確定したときの決算期)。ファイルがなければ (None, None)。

    読めないか confirmed が検査に通らなければ UnreadableAssessment。
    """
    p_assessment = qualitative.readFile(x_path)
    if p_assessment is None or p_assessment.confirmed is None:
        return p_assessment, None
    p_problems = qualitative.checkAssessment(p_assessment.confirmed)
    if p_problems:
        p_reasons = "、".join(f"{each.name}: {each.reason}" for each in p_problems)
        raise qualitative.UnreadableAssessment(f"confirmed の {p_reasons}")
    if not p_assessment.confirmedPeriodEnd:
        return p_assessment, None
    try:
        p_periodEnd = date.fromisoformat(p_assessment.confirmedPeriodEnd)
    except (TypeError, ValueError) as p_err:
        p_reason = "confirmed_period_end が日付ではない"
        raise qualitative.UnreadableAssessment(p_reason) from p_err
    return p_assessment, p_periodEnd


def hasNewDraft(x_assessment: Assessment | None) -> bool:
    """確定した会社に、確定と違う下書きがあるか。"""
    if x_assessment is None or x_assessment.confirmed is None:
        return False
    p_draft = x_assessment.draft
    return p_draft is not None and p_draft != x_assessment.confirmed


def buildFailedCompany(
    x_failure: run.FailedCompany, x_judgeRules: judge_rules.JudgeRules
) -> JudgedCompany:
    """評価できなかった会社。保存がないだけなら「判定できない（データ不足）」。"""
    p_verdict = None
    if lacksSavedData(x_failure.reasons):
        p_verdict = verdict.decideWithoutData(x_judgeRules)
    return JudgedCompany(
        x_failure.code,
        x_failure.name,
        x_failure.sector,
        verdict=p_verdict,
        failureReasons=x_failure.reasons,
    )


def lacksSavedData(x_reasons: tuple[str, ...]) -> bool:
    """失敗の理由が、保存した財務か株価がないことだけか。"""
    return set(x_reasons) <= {saved.NO_FINANCIALS, saved.NO_PRICES}


def runSaveDraft(x_deps: Deps, x_code: str) -> tuple[qualitative.FieldProblem, ...]:
    """下書きを保存し、ログを残す。空なら成功。"""
    return runLogged(x_deps, x_code, SAVE_DRAFT, qualitative.saveDraft)


def runConfirm(x_deps: Deps, x_code: str) -> tuple[qualitative.FieldProblem, ...]:
    """確定し、ログを残す。空なら成功。"""
    return runLogged(x_deps, x_code, CONFIRM, qualitative.confirm)


def runLogged(
    x_deps: Deps,
    x_code: str,
    x_command: QualitativeCommand,
    x_function: Callable[[Deps, str], tuple[qualitative.FieldProblem, ...]],
) -> tuple[qualitative.FieldProblem, ...]:
    """古いログを消し、始め、終わり、成功か失敗の理由、中断を残す（005-SPEC-31）。"""
    p_log = buildLog(x_deps)
    p_place = f"judge {x_command.name}"
    p_log.deleteOld()
    p_log.info(p_place, f"始め: 指定 {x_code}")
    try:
        p_problems = x_function(x_deps, x_code)
    except KeyboardInterrupt:
        p_log.warning(p_place, evaluate_service.INTERRUPTED)
        raise
    except Exception as p_err:
        p_log.error(x_code, evaluate_service.describeUnexpected(p_err))
        raise
    for problem in p_problems:
        p_log.error(x_code, describeProblem(x_code, x_command, problem))
    if not p_problems:
        p_log.info(x_code, f"{x_command.done} 成功")
    p_failedCount = int(bool(p_problems))
    p_log.info(p_place, f"終わり: 成功{1 - p_failedCount}件、失敗{p_failedCount}件")
    return p_problems


def describeProblem(
    x_code: str,
    x_command: QualitativeCommand,
    x_problem: qualitative.FieldProblem,
) -> str:
    """ファイル名、欄の名前、理由。

    ファイルの失敗は name がファイル名なので、欄の失敗にだけファイル名を添える。
    """
    p_text = f"{x_problem.name}: {x_problem.reason}"
    if x_problem.name.split("[")[0] in qualitative.FIELDS:
        return f"{x_code}{x_command.fileSuffix} {p_text}"
    return p_text


def writeNewFile(x_dir: Path, x_startedAt: datetime, x_label: str, x_text: str) -> Path:
    """実行日時の名前の新しいファイルに書く。前のファイルは上書きしない。"""
    x_dir.mkdir(parents=True, exist_ok=True)
    p_name = f"{x_startedAt.strftime(FILE_TIME_FORMAT)}-{x_label}"
    p_path = x_dir / f"{p_name}.md"
    p_number = 1
    while p_path.exists():
        p_number += 1
        p_path = x_dir / f"{p_name}-{p_number}.md"
    p_path.write_text(x_text, encoding="utf-8")
    return p_path
