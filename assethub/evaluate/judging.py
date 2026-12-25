"""28項目の判定（004-SPEC-07、09、10、21、26）。今あるのは年度ごとの項目（BS-2 を除く）。

計算は figures.exactContext の中で呼ぶ。
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from operator import add, ge, gt, le, lt

from assethub.data.items import ITEMS
from assethub.evaluate import figures, indicators, rules, saved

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


def judgeCompany(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_peerMedians
) -> tuple[Judgement, ...]:
    """番号順の判定。x_peerMedians は同じ業種の中央値（BS-2 で使う）。"""
    return tuple(judgeYearly(x_saved, x_rules, rule) for rule in YEARLY_RULES)


def judgeYearly(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_rule: YearlyRule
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
    p_problems = figures.joinUnique(
        [figures.unreadableText(entry)]
        for entry in (p_entry, *p_yearEntries.values())
        if isinstance(entry, rules.RuleProblem)
    )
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
    return countYears(p_judgement, x_rule, p_entry, p_passYears, p_borderYears)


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


def isMet(x_figure: figures.Figure, x_key: str, x_entry: rules.RuleValues) -> bool:
    if x_figure == DEBT_FREE:
        return True
    if x_figure.status != figures.HAS_VALUE:
        return False
    return COMPARATORS[x_key](x_figure.value, x_entry.values[x_key])


def countYears(
    x_judgement: Judgement,
    x_rule: YearlyRule,
    x_entry: rules.RuleValues,
    x_passYears: int,
    x_borderYears: int,
) -> Judgement:
    """満たす年を数える。値がない年があれば、○△×を付けない。"""
    p_years = listCheckedYears(x_rule, x_judgement.series)
    p_figures = [figure for year in p_years for _, figure in year]
    p_gaps, p_notes = figures.joinGapsAndNotes(p_figures)
    p_judgement = replace(
        x_judgement,
        # 分母が0以下の年度は、満たさない年に数える（004-SPEC-10）。
        reasons=figures.joinUnique(
            [figure.reason]
            for figure in p_figures
            if figure.status == figures.UNCOMPUTABLE
        ),
        notes=p_notes,
        gaps=p_gaps,
        view=x_entry.view,
    )
    for status in (figures.MISSING, figures.NEEDS_REVIEW):
        if any(figure.status == status for figure in p_figures):
            return replace(p_judgement, status=status)
    p_metCount = sum(
        all(isMet(figure, key, x_entry) for key, figure in year) for year in p_years
    )
    if p_metCount >= x_passYears:
        p_mark = PASSED
    elif p_metCount >= x_borderYears:
        p_mark = BORDER
    else:
        p_mark = FAILED
    return replace(p_judgement, mark=p_mark, status=figures.HAS_VALUE)
