"""28項目の判定（004-SPEC-07〜10、21、23、26、27）。

今あるのは、年度ごとの項目と、10年で見る BS-3、BS-12、PL-7。
計算は figures.exactContext の中で呼ぶ。
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from operator import add, ge, gt, le, lt, sub

from assethub.data.items import ITEMS
from assethub.evaluate import figures, indicators, rules, saved, shares

PASSED = "○"
BORDER = "△"
FAILED = "×"

# ルールの値のキーの意味（spec §3）。
COMPARATORS = {
    "min": ge,
    "max": le,
    "below": lt,
    "above": gt,
    "roe_min": ge,
    "debt_ratio_below": lt,
}
# 直近の年度を数える項目が使う、年数のルール。
YEAR_KEYS = ("judge_years", "pass_years", "border_years")
# 10年で見る項目が使う、年数のルール。
LONG_KEYS = ("long_years", "min_long_years")
# 有利子負債が0の年度の BS-1。比率は出せないが、目安を満たす（004-SPEC-10）。
DEBT_FREE = figures.Figure(None, figures.UNCOMPUTABLE, "借金がない")


@dataclass(frozen=True)
class Judgement:
    """1項目の判定。mark があるのは status が HAS_VALUE のときだけ。"""

    rule_id: str
    label: str
    mark: str | None
    status: str
    # 年度ごとでなく、1つにまとめて比べる値。
    result: figures.Figure | None = None
    resultLabel: str | None = None
    resultUnit: str | None = None
    usedYears: tuple[int, ...] = ()
    inputs: tuple[str, ...] = ()
    # 直近の年数分の推移。最初が主な値。
    series: tuple[figures.Series, ...] = ()
    reasons: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    gaps: tuple[figures.Gap, ...] = ()
    view: tuple[str, ...] = ()


@dataclass(frozen=True)
class Measure:
    """年度ごとに推移を出す値。key は比べるルールの値。なければ表示するだけ。"""

    label: str
    unit: str
    calculate: Callable[[saved.SavedCompany, int], figures.Figure]
    key: str | None = None


@dataclass(frozen=True)
class YearlyRule:
    """年度ごとに目安と比べて、満たす年を数える項目。"""

    rule_id: str
    label: str
    inputs: tuple[str, ...]
    # 最初が主な値。
    measures: tuple[Measure, ...]
    # 比べる目安を、ルールの値でなく同じ業種の中央値にする（BS-2）。
    usesPeerMedian: bool = False


@dataclass(frozen=True)
class LongRule:
    """長い年数の、値がそろう年度を使って○か×を付ける項目。"""

    rule_id: str
    label: str
    inputs: tuple[str, ...]
    # この値が全部ある年度だけを使う。
    measures: tuple[Measure, ...]
    # ({年度: measures の順の値}, 項目のルールの値, common の値) から
    # (比べた値, 満たすか) を返す。
    judge: Callable[[dict, dict, dict], tuple[figures.Figure | None, bool]]
    # 表示するだけの推移。
    shownMeasures: tuple[Measure, ...] = ()
    # long_years、min_long_years のほかに使う common のキー。
    commonKeys: tuple[str, ...] = ()
    resultLabel: str | None = None
    resultUnit: str | None = None


@dataclass(frozen=True)
class PeerMedian:
    """同じ業種の、ある年度の売上債権÷売上高の中央値。"""

    median: Decimal
    # その年度に値がある会社の証券コード。
    codes: frozenset[str]


def listLabels(*x_items: str) -> tuple[str, ...]:
    return tuple(ITEMS[item].label for item in x_items)


def cashToDebt(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """（現金及び預金＋有価証券）÷有利子負債。"""
    p_debt = saved.totalDebt(x_saved, x_year)
    if p_debt.status == figures.HAS_VALUE and p_debt.value == 0:
        return DEBT_FREE
    p_cash = figures.combine(
        add,
        x_saved.item(x_year, "cash_and_deposits"),
        x_saved.item(x_year, "securities"),
    )
    return figures.ratio(p_cash, p_debt, x_year)


def receivablesRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """売上債権÷売上高。"""
    return indicators.itemRatio(x_saved, x_year, "trade_receivables", "net_sales")


def peerMedians(
    x_companies: tuple[saved.SavedCompany, ...], x_rules: rules.Rules
) -> dict[int, PeerMedian] | None:
    """年度ごとの中央値（004-SPEC-27）。2社未満なら None。

    x_companies は、同じ業種で評価できた会社（自社を含み、対象外を除く）。
    """
    if len(x_companies) < 2:
        return None
    p_judgeYears = x_rules.get("common.judge_years")
    if isinstance(p_judgeYears, rules.RuleProblem):
        # 年度ごとの判定は、どれも「ルールを読み取れない」で止まる。
        return {}
    p_count = p_judgeYears.values["judge_years"]
    # どれかの会社の直近の年度に入る年度。値は、その範囲の外の会社のものも使う。
    p_years = sorted(
        {
            year
            for company in x_companies
            for year in indicators.listRecentYears(company, p_count)
        }
    )
    p_medians = {}
    for year in p_years:
        p_ratios = {
            company.company.code: receivablesRatio(company, year)
            for company in x_companies
        }
        p_values = {
            code: figure.value
            for code, figure in p_ratios.items()
            if figure.status == figures.HAS_VALUE
        }
        if p_values:
            p_median = figures.median(p_values.values())
            p_medians[year] = PeerMedian(p_median, frozenset(p_values))
    return p_medians


def capexRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """営業CFが0以下の年度は「計算できない」になり、満たさない年に数える。"""
    return indicators.itemRatio(x_saved, x_year, "capex", "operating_cf")


def tangibleAssets(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return x_saved.item(x_year, "property_plant_equipment")


def repaymentYears(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """長期の有利子負債÷当期純利益（004-SPEC-26）。"""
    return figures.ratio(
        saved.longTermDebt(x_saved, x_year),
        x_saved.item(x_year, "net_income"),
        x_year,
    )


def sgaRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return indicators.itemRatio(x_saved, x_year, "sga_expenses", "gross_profit")


def depreciationRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return indicators.itemRatio(x_saved, x_year, "depreciation", "gross_profit")


def interestRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """支払利息は、キャッシュ・フロー計算書の行も使う（004-SPEC-21）。"""
    return figures.ratio(
        saved.interestExpense(x_saved, x_year),
        x_saved.item(x_year, "operating_income"),
        x_year,
    )


def netIncome(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return x_saved.item(x_year, "net_income")


def retainedEarnings(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return x_saved.item(x_year, "retained_earnings")


def judgeInventoryGrowth(x_values: dict, x_ruleValues: dict, x_common: dict):
    """棚卸資産の年平均の伸び−当期純利益の年平均の伸び（BS-3）。"""
    p_growths = [
        figures.annualGrowth(
            {year: values[index] for year, values in x_values.items()},
            x_common["average_years"],
        )
        for index in (0, 1)
    ]
    p_gap = figures.combine(sub, *p_growths)
    p_isPassed = (
        p_gap.status == figures.HAS_VALUE and p_gap.value <= x_ruleValues["max_gap"]
    )
    return p_gap, p_isPassed


def judgeDecreases(x_values: dict, x_ruleValues: dict, x_common: dict):
    """前の年度より小さい年の数。連続する年度の組だけを数える（BS-12）。"""
    p_count = sum(
        year - 1 in x_values and x_values[year][0] < x_values[year - 1][0]
        for year in x_values
    )
    p_figure = figures.Figure(Decimal(p_count), figures.HAS_VALUE)
    return p_figure, p_count <= x_ruleValues["max_decreases"]


def judgeProfitTrend(x_values: dict, x_ruleValues: dict, x_common: dict):
    """赤字の年度がなく、後の平均が最初の平均より大きい（PL-7）。

    平均の年数は common.average_years。
    """
    p_averageYears = x_common["average_years"]
    # 年度の数が平均の年数以下だと、2つの組が同じになる。
    if len(x_values) <= p_averageYears:
        return figures.Figure(None, figures.MISSING, "中央の年度の差が0以下"), False
    p_profits = [x_values[year][0] for year in sorted(x_values)]
    # 同じ年数の平均どうしは、合計で比べられる。
    p_isGrown = sum(p_profits[-p_averageYears:]) > sum(p_profits[:p_averageYears])
    return None, min(p_profits) >= 0 and p_isGrown


def buildRatioRule(x_ruleId, x_label, x_items, x_unit, x_calculate, x_key):
    """1つの比率を比べる項目。推移の名前は項目の名前。"""
    p_measure = Measure(x_label, x_unit, x_calculate, x_key)
    return YearlyRule(x_ruleId, x_label, listLabels(*x_items), (p_measure,))


# 番号順。
YEARLY_RULES = (
    YearlyRule(
        "BS-1",
        "現金と有利子負債",
        (*listLabels("cash_and_deposits", "securities"), "有利子負債"),
        (Measure("現金と有利子負債", figures.TIMES, cashToDebt, "min"),),
    ),
    YearlyRule(
        "BS-2",
        "売掛金の比率",
        listLabels("trade_receivables", "net_sales"),
        (Measure("売掛金の比率", figures.PERCENT, receivablesRatio, "max"),),
        usesPeerMedian=True,
    ),
    YearlyRule(
        "BS-5",
        "有形固定資産と設備投資",
        listLabels("capex", "operating_cf", "property_plant_equipment"),
        (
            Measure("有形固定資産と設備投資", figures.TIMES, capexRatio, "max"),
            Measure("有形固定資産", figures.YEN, tangibleAssets),
        ),
    ),
    YearlyRule(
        "BS-9",
        "長期負債の返済年数",
        ("長期の有利子負債", *listLabels("net_income")),
        (Measure("長期負債の返済年数", figures.YEARS, repaymentYears, "max"),),
    ),
    buildRatioRule(
        "BS-10",
        "調整後 負債資本比率",
        ("total_liabilities", "net_assets", "treasury_shares"),
        figures.PERCENT,
        indicators.adjustedDebtRatio,
        "below",
    ),
    YearlyRule(
        "BS-14",
        "ROE",
        listLabels(
            "net_income",
            "equity",
            "total_liabilities",
            "net_assets",
            "treasury_shares",
        ),
        (
            Measure("ROE", figures.PERCENT, indicators.returnOnEquity, "roe_min"),
            Measure(
                "調整後 負債資本比率",
                figures.PERCENT,
                indicators.adjustedDebtRatio,
                "debt_ratio_below",
            ),
        ),
    ),
    buildRatioRule(
        "PL-1",
        "粗利率",
        ("gross_profit", "net_sales"),
        figures.PERCENT,
        indicators.grossMargin,
        "min",
    ),
    buildRatioRule(
        "PL-2",
        "販管費率",
        ("sga_expenses", "gross_profit"),
        figures.PERCENT,
        sgaRatio,
        "below",
    ),
    buildRatioRule(
        "PL-4",
        "減価償却費",
        ("depreciation", "gross_profit"),
        figures.PERCENT,
        depreciationRatio,
        "below",
    ),
    buildRatioRule(
        "PL-5",
        "支払利息",
        ("interest_expense", "operating_income"),
        figures.PERCENT,
        interestRatio,
        "below",
    ),
    buildRatioRule(
        "PL-6",
        "純利益率",
        ("net_income", "net_sales"),
        figures.PERCENT,
        indicators.netMargin,
        "above",
    ),
    buildRatioRule(
        "CF-3",
        "利益の現金化",
        ("operating_cf", "net_income"),
        figures.TIMES,
        indicators.cashConversion,
        "min",
    ),
)


LONG_RULES = (
    LongRule(
        "BS-3",
        "棚卸資産の推移",
        ("棚卸資産", *listLabels("net_income")),
        (
            Measure("棚卸資産", figures.YEN, saved.inventories),
            Measure("当期純利益", figures.YEN, netIncome),
        ),
        judgeInventoryGrowth,
        commonKeys=("average_years",),
        resultLabel="棚卸資産と当期純利益の年平均の伸びの差",
        resultUnit=figures.PERCENT,
    ),
    LongRule(
        "BS-12",
        "利益剰余金の推移",
        listLabels("retained_earnings"),
        (Measure("利益剰余金", figures.YEN, retainedEarnings),),
        judgeDecreases,
        resultLabel="利益剰余金が減った年の数",
        resultUnit=figures.COUNT,
    ),
    LongRule(
        "PL-7",
        "純利益・EPSの推移",
        listLabels("net_income"),
        (Measure("当期純利益", figures.YEN, netIncome),),
        judgeProfitTrend,
        commonKeys=("average_years",),
        shownMeasures=(Measure("1株あたり利益", figures.PRICE, shares.adjustedEps),),
    ),
)
# 番号順（rules の一覧の順）。
ALL_RULES = tuple(
    sorted(
        (*YEARLY_RULES, *LONG_RULES),
        key=lambda x_rule: list(rules.RULE_FIELDS).index(x_rule.rule_id),
    )
)


def judgeCompany(
    x_saved: saved.SavedCompany,
    x_rules: rules.Rules,
    x_peerMedians: dict[int, PeerMedian] | None,
) -> tuple[Judgement, ...]:
    """番号順の判定。x_peerMedians は peerMedians の戻り値（BS-2 で使う）。"""
    return tuple(
        judgeLong(x_saved, x_rules, rule)
        if isinstance(rule, LongRule)
        else judgeYearly(x_saved, x_rules, rule, x_peerMedians)
        for rule in ALL_RULES
    )


def listProblemTexts(x_entries: tuple) -> tuple[str, ...]:
    """読めないルールの文。重なりは除く。"""
    return figures.joinUnique(
        [figures.unreadableText(entry)]
        for entry in x_entries
        if isinstance(entry, rules.RuleProblem)
    )


def groupByYear(x_series: tuple[figures.Series, ...]) -> dict[int, tuple]:
    """{年度: 推移の順の Figure}。推移はどれも同じ年度の並び。"""
    return {
        points[0][0]: tuple(figure for _, figure in points)
        for points in zip(*(series.points for series in x_series), strict=True)
    }


def judgeLong(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_rule: LongRule
) -> Judgement:
    """値がそろう年度が少なければ「データ不足」。そろえば○か×。"""
    p_entry = x_rules.get(x_rule.rule_id)
    p_commonEntries = {
        key: x_rules.get(f"common.{key}") for key in (*LONG_KEYS, *x_rule.commonKeys)
    }
    p_series = tuple(
        indicators.buildSeries(
            x_saved,
            p_commonEntries["long_years"],
            measure.label,
            measure.unit,
            measure.calculate,
            "long_years",
        )
        for measure in (*x_rule.measures, *x_rule.shownMeasures)
    )
    p_byYear = groupByYear(p_series[: len(x_rule.measures)])
    p_used = {
        year: found
        for year, found in p_byYear.items()
        if all(figure.status == figures.HAS_VALUE for figure in found)
    }
    p_problems = listProblemTexts((p_entry, *p_commonEntries.values()))
    p_judgement = Judgement(
        x_rule.rule_id,
        x_rule.label,
        mark=None,
        status=figures.UNREADABLE_RULE,
        usedYears=tuple(p_used),
        inputs=x_rule.inputs,
        series=p_series,
        reasons=p_problems,
    )
    if p_problems:
        return p_judgement
    if p_entry == rules.UNDECIDED:
        return replace(p_judgement, status=figures.UNDECIDED)
    p_common = {key: entry.values[key] for key, entry in p_commonEntries.items()}
    p_gaps, _ = figures.joinGapsAndNotes(
        [figure for found in p_byYear.values() for figure in found]
    )
    p_judgement = replace(p_judgement, view=p_entry.view)
    p_lacking = replace(p_judgement, status=figures.MISSING, gaps=p_gaps)
    p_minYears = p_common["min_long_years"]
    # 下限が0でも、値のある年度がなければ判定できない。
    if len(p_used) < max(p_minYears, 1):
        return replace(p_lacking, reasons=(f"値のある年度が{p_minYears}未満",))
    p_values = {
        year: tuple(figure.value for figure in found) for year, found in p_used.items()
    }
    p_result, p_isPassed = x_rule.judge(p_values, p_entry.values, p_common)
    p_status = None if p_result is None else p_result.status
    if p_status == figures.MISSING:
        return replace(p_lacking, reasons=(p_result.reason,))
    # joinGapsAndNotes は2回たどるので、ジェネレーターを渡さない。
    _, p_notes = figures.joinGapsAndNotes(
        [figure for found in p_used.values() for figure in found]
    )
    if len(p_used) < p_common["long_years"]:
        p_notes = (f"{len(p_used)}年で計算", *p_notes)
    return replace(
        p_judgement,
        mark=PASSED if p_isPassed else FAILED,
        status=figures.HAS_VALUE,
        result=p_result,
        resultLabel=x_rule.resultLabel,
        resultUnit=x_rule.resultUnit,
        # 伸びを出せないのは、最初か後の平均が0以下のとき（004-SPEC-10）。
        reasons=("分母が0以下",) if p_status == figures.UNCOMPUTABLE else (),
        notes=p_notes,
    )


def judgeYearly(
    x_saved: saved.SavedCompany,
    x_rules: rules.Rules,
    x_rule: YearlyRule,
    x_peerMedians: dict[int, PeerMedian] | None,
) -> Judgement:
    p_entry = x_rules.get(x_rule.rule_id)
    p_yearEntries = {key: x_rules.get(f"common.{key}") for key in YEAR_KEYS}
    p_series = tuple(
        indicators.buildSeries(
            x_saved,
            p_yearEntries["judge_years"],
            measure.label,
            measure.unit,
            measure.calculate,
        )
        for measure in x_rule.measures
    )
    p_problems = listProblemTexts((p_entry, *p_yearEntries.values()))
    p_judgement = Judgement(
        x_rule.rule_id,
        x_rule.label,
        mark=None,
        status=figures.UNREADABLE_RULE,
        usedYears=tuple(year for year, _ in p_series[0].points),
        inputs=x_rule.inputs,
        series=p_series,
        reasons=p_problems,
    )
    if p_problems:
        return p_judgement
    if p_entry == rules.UNDECIDED:
        return replace(p_judgement, status=figures.UNDECIDED)
    p_passYears = p_yearEntries["pass_years"].values["pass_years"]
    p_borderYears = p_yearEntries["border_years"].values["border_years"]
    p_thresholds = [p_entry.values] * len(p_judgement.usedYears)
    p_lacking = []
    if x_rule.usesPeerMedian:
        if x_peerMedians is None:
            return replace(
                p_judgement,
                status=figures.NOT_JUDGED,
                reasons=("同じ業種の指定がない",),
                view=p_entry.view,
            )
        p_thresholds = listPeerThresholds(p_judgement.usedYears, x_peerMedians)
        p_lacking = listYearsWithoutPeers(x_saved, p_judgement, x_peerMedians)
    return countYears(
        p_judgement,
        x_rule,
        p_entry.view,
        p_thresholds,
        p_lacking,
        p_passYears,
        p_borderYears,
    )


def listPeerThresholds(
    x_years: tuple[int, ...], x_peerMedians: dict[int, PeerMedian]
) -> list[dict]:
    """年度ごとの目安（中央値以下）。

    値のある会社がない年度は、自社にも値がないので、目安を使わない。
    """
    return [
        {"max": x_peerMedians[year].median} if year in x_peerMedians else {}
        for year in x_years
    ]


def listYearsWithoutPeers(
    x_saved: saved.SavedCompany,
    x_judgement: Judgement,
    x_peerMedians: dict[int, PeerMedian],
) -> list[figures.Figure]:
    """値のある会社が自社だけの年度の、「データ不足」の値（004-SPEC-27）。"""
    p_label = f"同じ業種の会社の{x_judgement.label}"
    p_figures = []
    for year in x_judgement.usedYears:
        p_peer = x_peerMedians.get(year)
        if p_peer is None or p_peer.codes != {x_saved.company.code}:
            continue
        p_reason = f"{year}年度は値のある会社が自社だけ"
        p_gap = figures.Gap(
            p_label,
            year,
            x_saved.years[year].rows.period_end,
            figures.MISSING,
            p_reason,
        )
        p_figures.append(figures.Figure(None, figures.MISSING, p_reason, (p_gap,)))
    return p_figures


def listCheckedYears(
    x_rule: YearlyRule, x_series: tuple[figures.Series, ...]
) -> list[tuple[tuple[str, figures.Figure], ...]]:
    """年度ごとの (比べるルールの値のキー, 値) の並び。表示だけの推移は除く。"""
    p_columns = [
        [(measure.key, figure) for _, figure in series.points]
        for measure, series in zip(x_rule.measures, x_series, strict=True)
        if measure.key is not None
    ]
    return list(zip(*p_columns, strict=True))


def isMet(x_figure: figures.Figure, x_key: str, x_thresholds: dict) -> bool:
    if x_figure == DEBT_FREE:
        return True
    if x_figure.status != figures.HAS_VALUE:
        return False
    return COMPARATORS[x_key](x_figure.value, x_thresholds[x_key])


def countYears(
    x_judgement: Judgement,
    x_rule: YearlyRule,
    x_view: tuple[str, ...],
    x_thresholds: list[dict],
    x_lacking: list[figures.Figure],
    x_passYears: int,
    x_borderYears: int,
) -> Judgement:
    """満たす年を数える。値がない年があれば、○△×を付けない。

    x_thresholds は年度ごとの目安。x_lacking は、比べる相手が足りない年度。
    """
    p_years = listCheckedYears(x_rule, x_judgement.series)
    p_ownFigures = [figure for year in p_years for _, figure in year]
    p_figures = [*p_ownFigures, *x_lacking]
    p_gaps, p_notes = figures.joinGapsAndNotes(p_figures)
    # 分母が0以下の年度は、満たさない年に数える（004-SPEC-10）。
    p_uncomputable = [
        figure for figure in p_ownFigures if figure.status == figures.UNCOMPUTABLE
    ]
    p_judgement = replace(
        x_judgement,
        reasons=figures.joinUnique(
            [figure.reason] for figure in (*p_uncomputable, *x_lacking)
        ),
        notes=p_notes,
        gaps=p_gaps,
        view=x_view,
    )
    for status in (figures.MISSING, figures.NEEDS_REVIEW):
        if any(figure.status == status for figure in p_figures):
            return replace(p_judgement, status=status)
    p_metCount = sum(
        all(isMet(figure, key, thresholds) for key, figure in year)
        for year, thresholds in zip(p_years, x_thresholds, strict=True)
    )
    if p_metCount >= x_passYears:
        p_mark = PASSED
    elif p_metCount >= x_borderYears:
        p_mark = BORDER
    else:
        p_mark = FAILED
    return replace(p_judgement, mark=p_mark, status=figures.HAS_VALUE)
