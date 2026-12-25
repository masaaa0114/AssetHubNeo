"""28項目の判定（004-SPEC-07、09、10、21、26、27）。今あるのは年度ごとの項目。

計算は figures.exactContext の中で呼ぶ。
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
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
    # 比べる目安を、ルールの値でなく同じ業種の中央値にする（BS-2）。
    usesPeerMedian: bool = False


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


def judgeCompany(
    x_saved: saved.SavedCompany,
    x_rules: rules.Rules,
    x_peerMedians: dict[int, PeerMedian] | None,
) -> tuple[Judgement, ...]:
    """番号順の判定。x_peerMedians は peerMedians の戻り値（BS-2 で使う）。"""
    return tuple(
        judgeYearly(x_saved, x_rules, rule, x_peerMedians) for rule in YEARLY_RULES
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
