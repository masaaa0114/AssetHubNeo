"""同じ業種の会社の比較（004-SPEC-30）。

計算の入口 compareSector は、有効桁34の設定の中で動かす。
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from operator import gt, lt

from assethub.evaluate import evaluation, figures, indicators, rules, saved, valuation

# 値のある会社が2社未満の列。
NOTHING_TO_COMPARE = "比べる相手がない"


@dataclass(frozen=True)
class ComparisonColumn:
    """1つの比較の項目。キーは証券コード。"""

    label: str
    unit: str
    # 値のない会社は、理由を持つ Figure。
    values: dict[str, figures.Figure]
    # 順位のない会社は入れない。
    ranks: dict[str, int]
    median: figures.Figure
    differences: dict[str, figures.Figure]
    marks: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # 列の全体で順位を出さない理由。
    problem: str | None = None


@dataclass(frozen=True)
class SectorComparison:
    sector: str
    columns: tuple[ComparisonColumn, ...]
    marks: dict[str, tuple[str, ...]] = field(default_factory=dict)
    included: tuple[str, ...] = ()
    dropped: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ColumnRule:
    label: str
    unit: str
    calculate: Callable[[evaluation.Evaluation, rules.Rules], figures.Figure]
    # 値が better(a, b) を満たす a が、b より上位。
    better: Callable[[Decimal, Decimal], bool] = gt


def averageRecentYears(x_function):
    """直近の年度ごとの x_function の平均を出す式。"""

    def calculate(x_evaluation, x_rules):
        p_saved = x_evaluation.saved
        p_count = x_rules.get("common.judge_years").values["judge_years"]
        p_points = [
            x_function(p_saved, year)
            for year in indicators.listRecentYears(p_saved, p_count)
        ]
        if not p_points:
            return figures.Figure(None, figures.MISSING, "年度がない")
        return figures.average(p_points)

    return calculate


def cashGeneration(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """FCF÷売上高。"""
    return figures.ratio(
        indicators.freeCashFlow(x_saved, x_year),
        x_saved.item(x_year, "net_sales"),
        x_year,
    )


def debtBurden(x_evaluation, x_rules):
    p_saved = x_evaluation.saved
    return indicators.adjustedDebtRatio(p_saved, p_saved.latestYear)


def profitGrowth(x_evaluation, x_rules):
    return valuation.calculateProfitGrowth(x_evaluation.saved, x_rules)


def countLossYears(x_evaluation, x_rules):
    """直近の長い年数のうち、当期純利益が赤字の年度の数。"""
    p_saved = x_evaluation.saved
    p_longYears = x_rules.get("common.long_years").values["long_years"]
    p_minYears = x_rules.get("common.min_long_years").values["min_long_years"]
    p_profits = [
        p_saved.item(year, "net_income")
        for year in indicators.listRecentYears(p_saved, p_longYears)
    ]
    p_used = [
        figure.value for figure in p_profits if figure.status == figures.HAS_VALUE
    ]
    # 下限が0でも、値のある年度がなければ数えられない。
    if len(p_used) < max(p_minYears, 1):
        p_gaps, _ = figures.joinGapsAndNotes(p_profits)
        return figures.Figure(
            None, figures.MISSING, f"値のある年度が{p_minYears}未満", p_gaps
        )
    p_count = Decimal(sum(profit < 0 for profit in p_used))
    p_notes = (f"{len(p_used)}年で計算",) if len(p_used) < p_longYears else ()
    return figures.Figure(p_count, figures.HAS_VALUE, notes=p_notes)


def priceDiscount(x_evaluation, x_rules):
    """割安度。（適正価格−株価）÷適正価格。"""
    p_fair = x_evaluation.valuation.fair
    p_close = x_evaluation.saved.latestPrice.close
    return valuation.findStopped(p_fair) or figures.ratio(
        figures.combine(lambda x_fair: x_fair - p_close, p_fair), p_fair
    )


# spec §3「比較の項目」の順。
COLUMN_RULES = (
    ColumnRule("ROE", figures.PERCENT, averageRecentYears(indicators.returnOnEquity)),
    ColumnRule("粗利率", figures.PERCENT, averageRecentYears(indicators.grossMargin)),
    ColumnRule(
        "営業利益率", figures.PERCENT, averageRecentYears(indicators.operatingMargin)
    ),
    ColumnRule("純利益率", figures.PERCENT, averageRecentYears(indicators.netMargin)),
    ColumnRule("負債の重さ", figures.PERCENT, debtBurden, lt),
    ColumnRule("利益の伸び", figures.PERCENT, profitGrowth),
    ColumnRule("利益の安定", figures.COUNT, countLossYears, lt),
    ColumnRule("現金を生む力", figures.PERCENT, averageRecentYears(cashGeneration)),
    ColumnRule("割安度", figures.PERCENT, priceDiscount),
)


def buildColumn(
    x_rule: ColumnRule,
    x_evaluations: tuple[evaluation.Evaluation, ...],
    x_rules: rules.Rules,
) -> ComparisonColumn:
    """値のある会社だけで、順位、中央値、差を出す。"""
    p_values = {
        each.saved.company.code: x_rule.calculate(each, x_rules)
        for each in x_evaluations
    }
    p_numbers = {
        code: figure.value
        for code, figure in p_values.items()
        if figure.status == figures.HAS_VALUE
    }
    if len(p_numbers) < 2:
        p_none = figures.Figure(None, figures.UNCOMPUTABLE, NOTHING_TO_COMPARE)
        return ComparisonColumn(
            x_rule.label,
            x_rule.unit,
            p_values,
            ranks={},
            median=p_none,
            differences={},
            problem=NOTHING_TO_COMPARE,
        )
    p_median = figures.median(p_numbers.values())
    return ComparisonColumn(
        x_rule.label,
        x_rule.unit,
        p_values,
        # 自分より上位の会社の数+1。同じ値は同じ順位になり、次の順位は飛ぶ。
        ranks={
            code: 1 + sum(x_rule.better(other, value) for other in p_numbers.values())
            for code, value in p_numbers.items()
        },
        median=figures.Figure(p_median, figures.HAS_VALUE),
        differences={
            code: figures.Figure(value - p_median, figures.HAS_VALUE)
            for code, value in p_numbers.items()
        },
    )


def compareSector(
    x_evaluations: tuple[evaluation.Evaluation, ...],
    x_dropped: dict[str, str],
    x_rules: rules.Rules,
) -> SectorComparison:
    """x_evaluations は、同じ業種の2社以上。"""
    with figures.exactContext():
        p_columns = tuple(
            buildColumn(rule, x_evaluations, x_rules) for rule in COLUMN_RULES
        )
    return SectorComparison(x_evaluations[0].saved.company.sector33, p_columns)
