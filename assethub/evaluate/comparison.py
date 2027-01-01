"""同じ業種の会社の比較と、データ不足の影響のまとめ（004-SPEC-30〜33、35）。

計算の入口 compareSector は、有効桁34の設定の中で動かす。
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from operator import gt, lt

from assethub.evaluate import (
    evaluation,
    figures,
    indicators,
    judging,
    rules,
    saved,
    valuation,
)

# データ不足の影響の名前（004-SPEC-35）。判定はルール番号。
PRICE_IMPACT = "価格"
COLUMN_IMPACT_PREFIX = "比較："

# 値のある会社が2社未満の列。
NOTHING_TO_COMPARE = "比べる相手がない"
EXCLUDED_SECTOR = "対象外の業種"

# 印（004-SPEC-32、33）。
DIFFERENT_STANDARD = "会計基準が違う"
DIFFERENT_MONTH = "決算月が違う"
STALE_PRICE = "株価の日付が古い"
NOT_COMPARABLE = "そのまま比べられない"

# 「〇年の値がない」ときに、直近の少ない年数の平均で代える状態（004-SPEC-31）。
LACKING_STATUSES = (figures.MISSING, figures.NEEDS_REVIEW)

# 列ごとの、読めないと順位を止める番号（spec §3「読めないときに止まる範囲」）。
AVERAGE_RULES = ("common.judge_years",)
LOSS_RULES = ("common.long_years", "common.min_long_years")
GROWTH_RULES = (*LOSS_RULES, "common.average_years")
DISCOUNT_RULES = ("B-501", "bond_yield", *GROWTH_RULES)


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
    ruleIds: tuple[str, ...] = ()
    # 値が better(a, b) を満たす a が、b より上位。
    better: Callable[[Decimal, Decimal], bool] = gt
    # 会計基準が違う会社の値は、そのまま比べられない。
    dependsOnStandard: bool = False


def averageRecentYears(x_function):
    """直近の年度ごとの x_function の平均を出す式。

    値がそろわなければ、比較の表に限り、少ない年数の平均で代える。
    """

    def calculate(x_evaluation, x_rules):
        p_saved = x_evaluation.saved

        def averageOver(x_count):
            return figures.average(
                [
                    x_function(p_saved, year)
                    for year in indicators.listRecentYears(p_saved, x_count)
                ]
            )

        p_judgeYears = x_rules.get("common.judge_years").values["judge_years"]
        if not p_judgeYears:
            return figures.Figure(None, figures.MISSING, "年度がない")
        p_average = averageOver(p_judgeYears)
        if p_average.status not in LACKING_STATUSES:
            return p_average
        p_fallback = x_rules.get("common.fallback_years")
        if isinstance(p_fallback, rules.RuleProblem):
            return figures.Figure(
                None, figures.UNREADABLE_RULE, figures.unreadableText(p_fallback)
            )
        p_years = p_fallback.values["fallback_years"]
        p_short = averageOver(p_years)
        if p_short.status == figures.HAS_VALUE:
            return replace(p_short, notes=(*p_short.notes, f"{p_years}年の値"))
        if p_short.status not in LACKING_STATUSES:
            return p_short
        # 直近がそろわなくても、値のある年度が1年でもあれば、その平均で比べる。
        p_found = [
            figure
            for figure in (
                x_function(p_saved, year)
                for year in indicators.listRecentYears(p_saved, p_judgeYears)
            )
            if not figures.isLacking(figure)
        ]
        if not p_found:
            return replace(p_short, reason="値のある年度がない")
        p_partial = figures.average(p_found)
        return replace(p_partial, notes=(*p_partial.notes, f"{len(p_found)}年の値"))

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
    # 下限が0でも、値のある年度がなければ数えられない。
    p_profits, p_notes, p_missing = valuation.collectLongProfits(
        x_evaluation.saved, x_rules, x_leastYears=1
    )
    if p_missing is not None:
        return p_missing
    p_count = Decimal(sum(profit < 0 for profit in p_profits.values()))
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
    ColumnRule(
        "ROE",
        figures.PERCENT,
        averageRecentYears(indicators.returnOnEquity),
        AVERAGE_RULES,
        dependsOnStandard=True,
    ),
    ColumnRule(
        "粗利率",
        figures.PERCENT,
        averageRecentYears(indicators.grossMargin),
        AVERAGE_RULES,
        dependsOnStandard=True,
    ),
    ColumnRule(
        "営業利益率",
        figures.PERCENT,
        averageRecentYears(indicators.operatingMargin),
        AVERAGE_RULES,
        dependsOnStandard=True,
    ),
    ColumnRule(
        "純利益率",
        figures.PERCENT,
        averageRecentYears(indicators.netMargin),
        AVERAGE_RULES,
    ),
    ColumnRule("負債の重さ", figures.PERCENT, debtBurden, better=lt),
    ColumnRule("利益の伸び", figures.PERCENT, profitGrowth, GROWTH_RULES),
    ColumnRule("利益の安定", figures.COUNT, countLossYears, LOSS_RULES, better=lt),
    ColumnRule(
        "現金を生む力",
        figures.PERCENT,
        averageRecentYears(cashGeneration),
        AVERAGE_RULES,
    ),
    ColumnRule("割安度", figures.PERCENT, priceDiscount, DISCOUNT_RULES),
)

# 画面の表だけに足す列。レポートと、他社より良い点・悪い点の判定には使わない。
ROA_RULE = ColumnRule(
    "ROA",
    figures.PERCENT,
    averageRecentYears(indicators.returnOnAssets),
    AVERAGE_RULES,
    dependsOnStandard=True,
)
PER_RULE = ColumnRule(
    "PER",
    figures.TIMES,
    lambda x_evaluation, x_rules: x_evaluation.valuation.multiples.per.current,
    better=lt,
)
PBR_RULE = ColumnRule(
    "PBR",
    figures.TIMES,
    lambda x_evaluation, x_rules: x_evaluation.valuation.multiples.pbr.current,
    better=lt,
)
SCREEN_RULES = (COLUMN_RULES[0], ROA_RULE, *COLUMN_RULES[1:], PER_RULE, PBR_RULE)


def buildColumn(
    x_rule: ColumnRule,
    x_evaluations: tuple[evaluation.Evaluation, ...],
    x_rules: rules.Rules,
    x_stopReasons: tuple[str, ...],
    x_marks: dict[str, tuple[str, ...]],
) -> ComparisonColumn:
    """値のある会社だけで、順位、中央値、差を出す。

    x_stopReasons は全部の列の順位を止める理由、x_marks は会社の印。
    """
    p_ruleReasons = judging.listProblemTexts(
        tuple(x_rules.get(ruleId) for ruleId in x_rule.ruleIds)
    )
    # 列の番号が読めないと、値も計算できない。
    p_unreadable = figures.Figure(
        None, figures.UNREADABLE_RULE, "、".join(p_ruleReasons)
    )
    p_values = {
        each.saved.company.code: p_unreadable
        if p_ruleReasons
        else x_rule.calculate(each, x_rules)
        for each in x_evaluations
    }
    p_columnMarks = {
        code: (NOT_COMPARABLE,)
        for code, marks in x_marks.items()
        if x_rule.dependsOnStandard and DIFFERENT_STANDARD in marks
    }

    def buildUnranked(x_status, x_reason):
        return ComparisonColumn(
            x_rule.label,
            x_rule.unit,
            p_values,
            ranks={},
            median=figures.Figure(None, x_status, x_reason),
            differences={},
            marks=p_columnMarks,
            problem=x_reason,
        )

    # 業種をまたいだ比較では、対象外の業種の会社は値だけにする。
    p_excluded = {each.saved.company.code for each in x_evaluations if each.isExcluded}
    p_reasons = figures.joinUnique((x_stopReasons, p_ruleReasons))
    if p_reasons:
        return buildUnranked(figures.UNREADABLE_RULE, "、".join(p_reasons))
    p_numbers = {
        code: figure.value
        for code, figure in p_values.items()
        if figure.status == figures.HAS_VALUE and code not in p_excluded
    }
    if len(p_numbers) < 2:
        return buildUnranked(figures.UNCOMPUTABLE, NOTHING_TO_COMPARE)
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
        marks=p_columnMarks,
    )


def findMinority(x_values: dict) -> set[str]:
    """数が多い方と違う値の会社。多い方が決まらなければ全社（004-SPEC-32）。"""
    p_counts = Counter(x_values.values())
    if len(p_counts) < 2:
        return set()
    p_most = max(p_counts.values())
    p_majority = [value for value, count in p_counts.items() if count == p_most]
    if len(p_majority) > 1:
        return set(x_values)
    return {code for code, value in x_values.items() if value != p_majority[0]}


def markCompanies(
    x_evaluations: tuple[evaluation.Evaluation, ...],
) -> dict[str, tuple[str, ...]]:
    """会計基準、決算月、株価の日付の印。印のある会社だけ。"""
    p_companies = {each.saved.company.code: each.saved for each in x_evaluations}
    p_standards = findMinority(
        {
            code: company.years[company.latestYear].rows.standard
            for code, company in p_companies.items()
        }
    )
    p_months = findMinority(
        {code: company.latestPeriodEnd.month for code, company in p_companies.items()}
    )
    p_newestDay = max(
        company.latestPrice.trade_date for company in p_companies.values()
    )
    p_marks = {}
    for code, company in p_companies.items():
        p_day = company.latestPrice.trade_date
        p_found = (
            (code in p_standards, DIFFERENT_STANDARD),
            (code in p_months, DIFFERENT_MONTH),
            (p_day < p_newestDay, f"{STALE_PRICE}（{p_day:%Y-%m-%d}）"),
        )
        p_texts = tuple(text for isFound, text in p_found if isFound)
        if p_texts:
            p_marks[code] = p_texts
    return p_marks


def listSectorStopReasons(x_rules: rules.Rules) -> tuple[str, ...]:
    """全部の列の順位を止める理由（対象外の業種の一覧、比較のルールの版）。"""
    p_reasons = judging.listProblemTexts((x_rules.get("B-306"),))
    if x_rules.versions[rules.COMPARISON_FILE] is None:
        p_reasons += (f"{rules.VERSION_UNREADABLE}（context/{rules.COMPARISON_FILE}）",)
    return p_reasons


def compareSector(
    x_evaluations: tuple[evaluation.Evaluation, ...],
    x_dropped: dict[str, str],
    x_rules: rules.Rules,
    x_columnRules: tuple[ColumnRule, ...] = COLUMN_RULES,
) -> SectorComparison:
    """x_evaluations は、同じ業種の会社。画面だけは、業種をまたいでも渡す。

    1社だけか、対象外の業種の会社は、値だけで順位を出さない（画面だけが渡す）。
    x_dropped は、外した会社の {証券コード: 理由}。
    """
    p_stopReasons = listSectorStopReasons(x_rules)
    p_marks = markCompanies(x_evaluations)
    if all(each.isExcluded for each in x_evaluations):
        p_stopReasons += (EXCLUDED_SECTOR,)
    else:
        for each in x_evaluations:
            if each.isExcluded:
                p_code = each.saved.company.code
                p_marks[p_code] = (EXCLUDED_SECTOR, *p_marks.get(p_code, ()))
    with figures.exactContext():
        p_columns = tuple(
            buildColumn(rule, x_evaluations, x_rules, p_stopReasons, p_marks)
            for rule in x_columnRules
        )
    return SectorComparison(
        x_evaluations[0].saved.company.sector33,
        p_columns,
        marks=p_marks,
        included=tuple(each.saved.company.code for each in x_evaluations),
        dropped=dict(x_dropped),
    )


@dataclass(frozen=True)
class Impact:
    """足りない項目と年度の1つと、それで判定できなくなるもの。"""

    label: str
    year: int
    period_end: date | None
    reason: str
    affected: tuple[str, ...]


def listOutcomes(
    x_evaluation: evaluation.Evaluation, x_comparison: SectorComparison | None
) -> list[tuple[str, str, tuple[figures.Gap, ...]]]:
    """(影響の名前, 状態, gaps)。判定、価格、比較の列の順。"""
    p_outcomes = [
        (each.rule_id, each.status, each.gaps) for each in x_evaluation.judgements
    ]
    p_valuation = x_evaluation.valuation
    p_outcomes += [
        (PRICE_IMPACT, price.status, price.gaps)
        for price in (p_valuation.fair, p_valuation.tentative, p_valuation.main)
    ]
    if x_comparison is not None:
        p_code = x_evaluation.saved.company.code
        p_outcomes += [
            (
                f"{COLUMN_IMPACT_PREFIX}{column.label}",
                column.values[p_code].status,
                column.values[p_code].gaps,
            )
            for column in x_comparison.columns
        ]
    return p_outcomes


def listImpacts(
    x_evaluation: evaluation.Evaluation, x_comparison: SectorComparison | None
) -> list[Impact]:
    """データ不足の項目と年度ごとの影響。項目と年度の順（004-SPEC-35）。

    「データ不足」になった判定、価格、比較の列の、「データ不足」の項目だけを数える。
    x_comparison は自社の業種の比較。なければ None。
    """
    p_gaps = {}
    # 影響の名前は、重なりを除いて出てきた順に残す。
    p_affected = {}
    for name, status, gaps in listOutcomes(x_evaluation, x_comparison):
        if status != figures.MISSING:
            continue
        for gap in gaps:
            if gap.status == figures.MISSING:
                p_key = (gap.label, gap.year)
                p_gaps.setdefault(p_key, gap)
                p_affected.setdefault(p_key, {})[name] = None
    return [
        Impact(gap.label, gap.year, gap.period_end, gap.reason, tuple(p_affected[key]))
        for key, gap in sorted(p_gaps.items())
    ]
