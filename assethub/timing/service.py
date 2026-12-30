"""買い時の判定の流れ（plan §1.7）。006-SPEC-06、07、18、24、25。

保存データは読むだけで、通信はしない。鍵を持たないので、`.env` も読まない。
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from assethub import db
from assethub.clock import Clock
from assethub.data import disclosure_store, store
from assethub.evaluate import output, saved
from assethub.evaluate import rules as evaluate_rules
from assethub.evaluate.service import (
    INTERRUPTED,
    NOT_OPENED,
    SafeLog,
    describeError,
    describeUnexpected,
    removeLeftovers,
)
from assethub.logs import DayLog
from assethub.timing import (
    bars,
    company_report,
    conditions,
    earnings,
    guides,
    indicators,
    rules,
    summary_report,
    verdict,
)

LOG_PLACE = "timing"
NO_RANGES = "高値と安値がまだ取り込まれていない"


@dataclass(frozen=True)
class Deps:
    dataDir: Path
    contextDir: Path
    clock: Clock


@dataclass(frozen=True)
class FailedCompany:
    code: str
    # 一覧にない会社は、社名を持たない。
    name: str | None
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class TimedCompany:
    """1社の結果。"""

    company: store.Company
    series: bars.PriceSeries
    # 株価が古いか。日数のルールを使えなければ None。
    isStale: bool | None
    indicators: indicators.Indicators
    conditions: conditions.Conditions
    verdict: verdict.Verdict
    priceGuide: guides.PriceGuide
    targets: tuple[guides.Target, ...]
    position: guides.Position
    exitGuide: guides.ExitGuide
    quarters: tuple[earnings.Quarter, ...]
    forecasts: tuple[earnings.ForecastYear, ...]
    # 判定日の株価の、取得元と取得日時。
    priceSource: str
    pricedAt: datetime
    fetchStates: dict[str, disclosure_store.FetchState]


@dataclass(frozen=True)
class TimingRun:
    startedAt: datetime
    codes: tuple[str, ...]
    companies: tuple[TimedCompany, ...]
    failures: tuple[FailedCompany, ...]
    rules: rules.TimingRules
    # 買い方の目安の価格に使う、004 のルール。
    evaluateRules: evaluate_rules.Rules
    # 結果のフォルダ。書いていなければ None。
    folder: Path | None = None
    writeError: str | None = None

    @property
    def counts(self) -> str:
        return f"成功{len(self.companies)}件、失敗{len(self.failures)}件"

    @property
    def problems(self) -> tuple[evaluate_rules.RuleProblem, ...]:
        """ルールの読み取りの問題。目安の価格に使う rules-params.yaml の分も含む。"""
        p_shared = (
            each
            for each in self.evaluateRules.problems
            if each.file == evaluate_rules.PARAMS_FILE
        )
        # 同じファイルの同じ番号は、1回だけ出す。
        p_all = {
            (each.file, each.rule_id): each
            for each in (*p_shared, *self.rules.problems)
        }
        return tuple(p_all.values())


class CompanyFailure(Exception):
    """その会社を判定できない。株価を取り込めば直る。"""


def runTiming(
    x_deps: Deps, x_codes: list[str], x_positions: dict[str, guides.Position]
) -> TimingRun:
    """指定の順に判定して、結果のフォルダを書く。同じコードは最初の1回だけ扱う。

    ログには、始め、終わり、会社の失敗、中断を残す。指定した買値などは残さない
    （006-SPEC-18、006-SPEC-25）。
    """
    p_codes = tuple(dict.fromkeys(x_codes))
    # 鍵を持たないので、伏せる値はない。
    p_log = SafeLog(DayLog(x_deps.dataDir / "logs", x_deps.clock, ()))
    p_log.deleteOld()
    p_log.info(LOG_PLACE, f"始め: 指定 {'、'.join(p_codes)}")
    try:
        p_run = judgeAndWrite(x_deps, p_codes, x_positions, p_log)
    except KeyboardInterrupt:
        p_log.warning(LOG_PLACE, INTERRUPTED)
        raise
    except Exception as p_err:
        p_log.error(LOG_PLACE, describeUnexpected(p_err))
        raise
    for failure in p_run.failures:
        p_log.error(failure.code, "、".join(failure.reasons))
    if p_run.writeError is not None:
        p_log.error("結果の書き込み", p_run.writeError)
    p_log.info(LOG_PLACE, f"終わり: {p_run.counts}")
    return p_run


def judgeAndWrite(
    x_deps: Deps,
    x_codes: tuple[str, ...],
    x_positions: dict[str, guides.Position],
    x_log: SafeLog,
) -> TimingRun:
    """保存データを開けないときは、全社を失敗にして、何も書かない。"""
    p_timingDir = x_deps.dataDir / "timing"
    removeLeftovers(p_timingDir, x_log)
    p_run, p_isOpened = judgeCompanies(x_deps, x_codes, x_positions)
    if not p_isOpened:
        return p_run
    p_run, p_files = buildFiles(p_run)
    try:
        p_folder = output.writeRun(p_timingDir, p_run.startedAt, p_files)
    except OSError as p_err:
        return replace(p_run, writeError=describeError(p_err))
    return replace(p_run, folder=p_folder)


def buildFiles(x_run: TimingRun) -> tuple[TimingRun, dict[str, str]]:
    """({ファイル名: 文字} を作れなかった会社を失敗に移した結果, 全部の文書)。"""
    p_files = {}
    p_companies = []
    p_failures = list(x_run.failures)
    for company in x_run.companies:
        p_code = company.company.code
        try:
            p_text = company_report.buildCompanyReport(x_run, company)
        except Exception as p_err:  # noqa: BLE001 ほかの会社は続ける
            p_reasons = (describeUnexpected(p_err),)
            p_failures.append(FailedCompany(p_code, company.company.name, p_reasons))
        else:
            p_files[f"company-{p_code}.md"] = p_text
            p_companies.append(company)
    p_failures.sort(key=lambda x_failure: x_run.codes.index(x_failure.code))
    p_run = replace(x_run, companies=tuple(p_companies), failures=tuple(p_failures))
    p_files["summary.md"] = summary_report.buildSummary(p_run)
    return p_run, p_files


def judgeCompanies(
    x_deps: Deps, x_codes: tuple[str, ...], x_positions: dict[str, guides.Position]
) -> tuple[TimingRun, bool]:
    """(全社の判定, 保存データを開けたか)。何も書かない。"""
    p_startedAt = x_deps.clock.now()
    p_rules = rules.readTimingRules(x_deps.contextDir)
    p_evaluateRules = evaluate_rules.readRules(x_deps.contextDir)
    p_companies = []
    p_failures = []
    p_isOpened = True
    try:
        # 全社の分を1つの取引で読み、途中で変わらない。閉じると取引も終わる。
        with closing(db.connectReadOnly(x_deps.dataDir / "assethub.db")) as p_conn:
            p_conn.execute("BEGIN")
            p_list = store.load_companies(p_conn)
            for code in x_codes:
                p_name = p_list[code].name if code in p_list else None
                try:
                    p_companies.append(
                        judgeCompany(
                            p_conn,
                            p_list,
                            code,
                            x_positions.get(code, guides.Position()),
                            p_startedAt,
                            p_rules,
                            p_evaluateRules,
                        )
                    )
                except CompanyFailure as p_err:
                    p_command = f"python -m assethub data fetch {code} で取り込む"
                    p_reasons = (str(p_err), p_command)
                    p_failures.append(FailedCompany(code, p_name, p_reasons))
                except Exception as p_err:  # noqa: BLE001 ほかの会社は続ける
                    p_reasons = (describeUnexpected(p_err),)
                    p_failures.append(FailedCompany(code, p_name, p_reasons))
    except sqlite3.Error:
        p_companies = []
        p_failures = [FailedCompany(code, None, (NOT_OPENED,)) for code in x_codes]
        p_isOpened = False
    p_run = TimingRun(
        p_startedAt,
        x_codes,
        tuple(p_companies),
        tuple(p_failures),
        p_rules,
        p_evaluateRules,
    )
    return p_run, p_isOpened


def judgeCompany(
    x_conn: sqlite3.Connection,
    x_companies: dict[str, store.Company],
    x_code: str,
    x_position: guides.Position,
    x_now: datetime,
    x_rules: rules.TimingRules,
    x_evaluateRules: evaluate_rules.Rules,
) -> TimedCompany:
    if x_code not in x_companies:
        raise CompanyFailure(saved.NOT_LISTED)
    p_prices = store.load_prices(x_conn, x_code)
    if all(price.close is None for price in p_prices):
        raise CompanyFailure(saved.NO_PRICES)
    p_bars = store.load_bars(x_conn, x_code)
    if p_bars is None or all(None in (bar.high, bar.low) for bar in p_bars):
        raise CompanyFailure(NO_RANGES)
    p_series = bars.buildSeries(p_bars)
    p_indicators = indicators.calculate(p_series, x_rules)
    p_states = disclosure_store.loadFetchStates(x_conn, x_code)
    p_marginState = p_states.get(disclosure_store.MARGIN)
    p_conditions = conditions.judgeAll(
        p_series,
        p_indicators,
        disclosure_store.loadMargins(x_conn, x_code),
        p_marginState is not None
        and p_marginState.state == disclosure_store.OUT_OF_PLAN,
        x_rules,
    )
    p_statements = disclosure_store.loadStatements(x_conn, x_code)
    p_judgePrice = next(
        price for price in reversed(p_prices) if price.trade_date == p_series.judgeDate
    )
    return TimedCompany(
        company=x_companies[x_code],
        series=p_series,
        isStale=findStale(p_series, x_now, x_rules),
        indicators=p_indicators,
        conditions=p_conditions,
        verdict=verdict.decide(p_conditions),
        priceGuide=buildPriceGuide(x_conn, x_companies, x_code, x_evaluateRules),
        targets=guides.buildTargets(p_series, p_indicators, x_rules),
        position=x_position,
        exitGuide=guides.buildExitGuide(x_code, x_position, p_series.close, x_rules),
        quarters=earnings.buildQuarters(p_statements),
        forecasts=earnings.buildForecasts(p_statements, x_now.date()),
        priceSource=p_judgePrice.source,
        pricedAt=p_judgePrice.fetched_at,
        fetchStates=p_states,
    )


def findStale(
    x_series: bars.PriceSeries, x_now: datetime, x_rules: rules.TimingRules
) -> bool | None:
    p_entry = x_rules.get("stale_price")
    if not isinstance(p_entry, evaluate_rules.RuleValues):
        return None
    p_overDays = p_entry.values["over_days"]
    return bars.isStale(x_series.judgeDate, x_now.date(), p_overDays)


def buildPriceGuide(x_conn, x_companies, x_code, x_rules) -> guides.PriceGuide:
    """財務がない会社も、買い時の判定は続ける。"""
    try:
        p_saved = saved.loadCompany(x_conn, x_companies, x_code)
    except saved.CompanyFailure as p_err:
        return guides.buildMissingPriceGuide(p_err.reasons)
    return guides.buildPriceGuide(p_saved, x_rules)
