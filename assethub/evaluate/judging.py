"""28項目の判定（004-SPEC-07、09、10、21）。今あるのは比率の6項目。

計算は figures.exactContext の中で呼ぶ。
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from operator import ge, gt, lt

from assethub.data.items import ITEMS
from assethub.evaluate import figures, indicators, rules, saved

PASSED = "○"
BORDER = "△"
FAILED = "×"

# ルールの値のキーの意味（spec §3）。
COMPARATORS = {"min": ge, "below": lt, "above": gt}
# 直近の年度を数える項目が使う、年数のルール。
YEAR_KEYS = ("judge_years", "pass_years", "border_years")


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
class YearlyRule:
    """年度ごとに目安と比べて、満たす年を数える項目。"""

    rule_id: str
    label: str
    unit: str
    items: tuple[str, ...]
    calculate: Callable[[saved.SavedCompany, int], figures.Figure]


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


# 番号順。
YEARLY_RULES = (
    YearlyRule(
        "PL-1",
        "粗利率",
        figures.PERCENT,
        ("gross_profit", "net_sales"),
        indicators.grossMargin,
    ),
    YearlyRule(
        "PL-2",
        "販管費率",
        figures.PERCENT,
        ("sga_expenses", "gross_profit"),
        sgaRatio,
    ),
    YearlyRule(
        "PL-4",
        "減価償却費",
        figures.PERCENT,
        ("depreciation", "gross_profit"),
        depreciationRatio,
    ),
    YearlyRule(
        "PL-5",
        "支払利息",
        figures.PERCENT,
        ("interest_expense", "operating_income"),
        interestRatio,
    ),
    YearlyRule(
        "PL-6",
        "純利益率",
        figures.PERCENT,
        ("net_income", "net_sales"),
        indicators.netMargin,
    ),
    YearlyRule(
        "CF-3",
        "利益の現金化",
        figures.TIMES,
        ("operating_cf", "net_income"),
        indicators.cashConversion,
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
    p_series = buildSeries(x_saved, x_rule, p_yearEntries["judge_years"])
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
        usedYears=tuple(year for year, _ in p_series.points),
        inputs=tuple(ITEMS[item].label for item in x_rule.items),
        series=(p_series,),
        reasons=p_problems,
    )
    if p_problems:
        return p_judgement
    if p_entry == rules.UNDECIDED:
        return replace(p_judgement, status=figures.UNDECIDED)
    p_passYears = p_yearEntries["pass_years"].values["pass_years"]
    p_borderYears = p_yearEntries["border_years"].values["border_years"]
    return countYears(p_judgement, p_entry, p_passYears, p_borderYears)


def buildSeries(
    x_saved: saved.SavedCompany, x_rule: YearlyRule, x_judgeYears
) -> figures.Series:
    """直近の年数分の値。x_judgeYears は common.judge_years のルール。"""
    if isinstance(x_judgeYears, rules.RuleProblem):
        p_problem = figures.unreadableText(x_judgeYears)
        return figures.Series(x_rule.label, x_rule.unit, (), p_problem)
    p_years = indicators.listRecentYears(x_saved, x_judgeYears.values["judge_years"])
    p_points = tuple((year, x_rule.calculate(x_saved, year)) for year in p_years)
    return figures.Series(x_rule.label, x_rule.unit, p_points)


def countYears(
    x_judgement: Judgement,
    x_entry: rules.RuleValues,
    x_passYears: int,
    x_borderYears: int,
) -> Judgement:
    """満たす年を数える。値がない年があれば、○△×を付けない。"""
    p_figures = [figure for _, figure in x_judgement.series[0].points]
    p_gaps, p_notes = figures.joinGapsAndNotes(p_figures)
    p_judgement = replace(
        x_judgement,
        # 分母が0以下の年度は、満たさない年に数える（004-SPEC-10）。
        reasons=tuple(
            figure.reason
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
    ((p_key, p_limit),) = x_entry.values.items()
    p_metCount = sum(
        figure.status == figures.HAS_VALUE
        and COMPARATORS[p_key](figure.value, p_limit)
        for figure in p_figures
    )
    if p_metCount >= x_passYears:
        p_mark = PASSED
    elif p_metCount >= x_borderYears:
        p_mark = BORDER
    else:
        p_mark = FAILED
    return replace(p_judgement, mark=p_mark, status=figures.HAS_VALUE)
