"""28項目の判定と合格ライン B-310（004-SPEC-07〜10、13、14、21、23、26〜28）。

直近の年数を数える項目、10年で見る BS-3、BS-6、BS-12、BS-13、PL-7、CF-2、CF-4、
直近の年を見る BS-11、判定しない BS-4、BS-7、BS-8、PL-3、CF-5、CF-6。
対象外の業種などでは全部の判定を止める。計算は figures.exactContext の中で呼ぶ。
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from decimal import Decimal
from operator import add, ge, gt, le, lt, mul, sub

from assethub.data.items import ITEMS
from assethub.evaluate import figures, indicators, rules, saved, shares

PASSED = "○"
BORDER = "△"
FAILED = "×"

# 合格ライン B-310 の結果。
MET = "満たす"
NOT_MET = "満たさない"
UNDETERMINABLE = "判定できない"
SAFETY_VIEW = "安全"

# ルールの値のキーの意味（spec §3）。
COMPARATORS = {
    "min": ge,
    "max": le,
    "below": lt,
    "above": gt,
    "roe_min": ge,
    "debt_ratio_below": lt,
    "loss_share": le,
}
# 直近の年度を数えて○△×を付ける項目が使う、年数のルール。
YEAR_KEYS = ("judge_years", "pass_years", "border_years")
# 有無の項目の「ある」の値。
HELD = "あり"
# 10年で見る項目が使う、年数のルール。
LONG_KEYS = ("long_years", "min_long_years")
# 比べる相手がない年度の理由（BS-2）。
ONLY_OWN = "値のある会社が自社だけ"
# 中央値の代わりに渡す、相手がいない理由（指定がないときは None）。
PEERS_FAILED = "比べる相手が失敗した"
# 増減を見る項目に、続いた2つの年度がないときの理由。
NO_PREVIOUS = "前の年度と比べられない"
# 有利子負債が0の年度の BS-1。比率は出せないが、目安を満たす（004-SPEC-10）。
DEBT_FREE = figures.Figure(None, figures.UNCOMPUTABLE, "借金がない")


@dataclass(frozen=True)
class PeerYear:
    """ある年度に比べた、同じ業種の中央値と会社。中央値がなければ理由を持つ。"""

    year: int
    median: figures.Figure
    # 中央値に使った会社の証券コード。
    codes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class BuybackYear:
    """自己株式の取得が目安を満たした年度と、割った数（BS-13）。"""

    year: int
    amount: figures.Figure
    marketCap: figures.Figure
    # 自己株式数がないので、時価総額を発行済株式数で出した。
    usesIssuedShares: bool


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
    # 同じ業種の中央値と比べる項目（BS-2）の、年度ごとの中央値と会社。
    peerYears: tuple[PeerYear, ...] = ()
    # BS-13 を○にした年度。
    buybackYears: tuple[BuybackYear, ...] = ()


@dataclass(frozen=True)
class TotalResult:
    """28項目のまとめと B-310 の結果。"""

    status: str
    bsPassed: int
    bsJudged: int
    plcfPassed: int
    plcfJudged: int
    # ×が付いた「安全」の項目の番号。
    failedSafety: tuple[str, ...]
    # BS の観点ごとの○の数。
    bsViewPassed: dict[str, int]
    # 28項目のうち「データ不足」と「対象外」の数。
    missingCount: int
    excludedCount: int


@dataclass(frozen=True)
class Measure:
    """年度ごとに推移を出す値。key は比べるルールの値。なければ表示するだけ。"""

    label: str
    unit: str
    calculate: Callable[[saved.SavedCompany, int], figures.Figure]
    key: str | None = None


def gradeByYears(x_metCount, x_yearCount, x_ruleValues, x_common) -> str:
    """満たす年が多ければ○、次が△。

    年数が足りなければ、judge_years に対する割合で比べる（004-SPEC-09）。
    """
    p_met = x_metCount * x_common["judge_years"]
    if p_met >= x_common["pass_years"] * x_yearCount:
        return PASSED
    if p_met >= x_common["border_years"] * x_yearCount:
        return BORDER
    return FAILED


def gradeByMisses(x_metCount, x_yearCount, x_ruleValues, x_common) -> str:
    """満たさない年が max_count 回以下なら○（PL-8）。年数が足りなければ割合で比べる。"""
    p_misses = (x_yearCount - x_metCount) * x_common["judge_years"]
    p_isPassed = p_misses <= x_ruleValues["max_count"] * x_yearCount
    return PASSED if p_isPassed else FAILED


def gradeAllYears(x_metCount, x_yearCount, x_ruleValues, x_common) -> str:
    """全部の年で満たせば○（CF-1）。"""
    return PASSED if x_metCount == x_yearCount else FAILED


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
    # 使う年数のルール（common のキー）と、満たす年の数から○△×を付ける式。
    commonKeys: tuple[str, ...] = YEAR_KEYS
    grade: Callable[[int, int, dict, dict], str] = gradeByYears


def listYearsWithPrevious(x_years: tuple[int, ...]) -> list[int]:
    """前の年度も使う年度。"""
    return [year for year in x_years if year - 1 in x_years]


def listYearsAfterOldest(x_years: tuple[int, ...]) -> range:
    """最も古い使う年度の次の年度から、最新の使う年度まで。使わない年度も含む。"""
    return range(min(x_years) + 1, max(x_years) + 1)


@dataclass(frozen=True)
class LongRule:
    """長い年数の、値がそろう年度を使って○か×を付ける項目（CF-6 は判定しない）。"""

    rule_id: str
    label: str
    inputs: tuple[str, ...]
    # この値が全部ある年度だけを使う。
    measures: tuple[Measure, ...]
    # ({年度: measures の順の値}, {年度: extraMeasures の順の値},
    # 項目のルールの値, common の値) から (比べた値, 満たすか) を返す。
    judge: Callable[[dict, dict, dict, dict], tuple[figures.Figure | None, bool]]
    # listExtraYears の年度で要る値。1つでもなければ、○△×を付けない。
    extraMeasures: tuple[Measure, ...] = ()
    # 値がそろう年度から、extraMeasures が要る年度を返す。
    listExtraYears: Callable[[tuple[int, ...]], Iterable[int]] = listYearsWithPrevious
    # 表示するだけの推移。
    shownMeasures: tuple[Measure, ...] = ()
    # long_years、min_long_years のほかに使う common のキー。
    commonKeys: tuple[str, ...] = ()
    resultLabel: str | None = None
    resultUnit: str | None = None
    # False なら judge の「満たすか」を使わず、○△×を付けない（CF-6）。
    isGraded: bool = True


@dataclass(frozen=True)
class ShownRule:
    """直近の年数分の推移を出すだけで、判定しない項目（004-SPEC-24）。"""

    rule_id: str
    label: str
    inputs: tuple[str, ...]
    measures: tuple[Measure, ...]


@dataclass(frozen=True)
class FlagRule:
    """直近の年の有無を見て、どれも「ある」でなければ○の項目（BS-11）。"""

    rule_id: str
    label: str
    inputs: tuple[str, ...]
    measures: tuple[Measure, ...]


@dataclass(frozen=True)
class BuybackRule:
    """長い年数のうち1年でも目安を満たせば○の項目（BS-13、004-SPEC-22）。"""

    rule_id: str
    label: str
    inputs: tuple[str, ...]
    measures: tuple[Measure, ...]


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


def currentRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """流動資産合計÷流動負債合計。"""
    return indicators.itemRatio(
        x_saved, x_year, "current_assets", "current_liabilities"
    )


def shortToLongDebt(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """（短期借入金＋1年内返済予定の長期借入金）÷（長期借入金＋社債）。"""
    p_short = figures.combine(
        add,
        x_saved.item(x_year, "short_term_borrowings"),
        x_saved.item(x_year, "current_portion_of_long_term_borrowings"),
    )
    p_long = figures.combine(
        add,
        x_saved.item(x_year, "long_term_borrowings"),
        x_saved.item(x_year, "bonds"),
    )
    return figures.ratio(p_short, p_long, x_year)


def researchRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return indicators.itemRatio(x_saved, x_year, "rd_expenses", "gross_profit")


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


def readItem(
    x_item: str,
) -> Callable[[saved.SavedCompany, int], figures.Figure]:
    """保存した項目の値を、そのまま出す式。"""
    return lambda x_saved, x_year: x_saved.item(x_year, x_item)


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


def extraordinaryLossRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return indicators.itemRatio(
        x_saved, x_year, "extraordinary_loss", "income_before_tax"
    )


def buybackRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """自己株式の取得の額÷年度末の時価総額。"""
    return figures.ratio(
        x_saved.item(x_year, "share_buybacks"),
        shares.yearEndMarketCap(x_saved, x_year),
        x_year,
    )


def issuedMarketCap(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """年度末の株価×発行済株式数。"""
    p_yearEnd = shares.listYearEnds(x_saved, (x_year,))[0]
    # 株価の行がない年度は、株数をそろえる基準の日がない。
    if p_yearEnd.trade_date is None:
        return p_yearEnd.price
    return figures.combine(
        mul,
        p_yearEnd.price,
        shares.sharesIssued(x_saved, x_year, p_yearEnd.trade_date),
    )


def checkBuybackYear(
    x_saved: saved.SavedCompany, x_year: int, x_ruleValues: dict
) -> tuple[BuybackYear | None, figures.Figure | None]:
    """(目安を満たす年度ならその内訳, 分からない年度ならその状態と足りない項目)。"""
    p_amount = x_saved.item(x_year, "share_buybacks")
    p_marketCap = shares.yearEndMarketCap(x_saved, x_year)
    p_hasMarketCap = p_marketCap.status == figures.HAS_VALUE
    # 自己株式数がない年度の時価総額は、発行済株式数で出す。実際より大きいので、
    # 満たすことは分かるが、満たさないことは分からない。
    p_base = p_marketCap if p_hasMarketCap else issuedMarketCap(x_saved, x_year)
    if isMet(figures.ratio(p_amount, p_base, x_year), "min", x_ruleValues):
        return BuybackYear(x_year, p_amount, p_base, not p_hasMarketCap), None
    # 取得がない年度は、時価総額が出せなくても分かる。
    if p_amount.value == 0 or buybackRatio(x_saved, x_year).status == figures.HAS_VALUE:
        return None, None
    # 「要確認」は、取得の額だけが「要確認」の年度。
    p_isReview = p_amount.status == figures.NEEDS_REVIEW and p_hasMarketCap
    p_gaps, _ = figures.joinGapsAndNotes((p_amount, p_marketCap))
    p_status = figures.NEEDS_REVIEW if p_isReview else figures.MISSING
    return None, figures.Figure(None, p_status, gaps=p_gaps)


def judgeGoodwillSurge(
    x_values: dict, x_extras: dict, x_ruleValues: dict, x_common: dict
):
    """のれんが急に増えた年がない（BS-6、004-SPEC-28）。

    値は (のれん,)。資産合計は、前の年度がある年度の x_extras にある。
    """
    if not x_extras:
        return figures.Figure(None, figures.MISSING, NO_PREVIOUS), False
    p_hasSurge = any(
        x_values[year][0] > x_values[year - 1][0] * x_ruleValues["max_times"]
        and x_values[year][0] - x_values[year - 1][0]
        >= x_extras[year][0] * x_ruleValues["min_asset_share"]
        for year in x_extras
    )
    return None, not p_hasSurge


def judgeCapexTotal(x_values: dict, x_extras: dict, x_ruleValues: dict, x_common: dict):
    """設備投資の合計÷当期純利益の合計（CF-2）。"""
    p_totals = [
        figures.Figure(sum(column), figures.HAS_VALUE)
        for column in zip(*x_values.values(), strict=True)
    ]
    p_ratio = figures.ratio(*p_totals)
    return p_ratio, isMet(p_ratio, "below", x_ruleValues)


def judgeMarketCapGrowth(
    x_values: dict, x_extras: dict, x_ruleValues: dict, x_common: dict
):
    """時価総額の増加÷内部留保の合計（CF-4）。

    値は (年度末の時価総額,)。内部留保は、間の全部の年度の x_extras にある。
    """
    if len(x_values) < 2:
        return figures.Figure(None, figures.MISSING, "年度末が2つ未満"), False
    p_ratio = increaseOverRetained(x_values, x_extras)
    return p_ratio, isMet(p_ratio, "min", x_ruleValues)


def increaseOverRetained(x_values: dict, x_extras: dict) -> figures.Figure:
    """最も古い年度から最新の年度への増加÷内部留保の合計（CF-4、CF-6）。"""
    p_increase = x_values[max(x_values)][0] - x_values[min(x_values)][0]
    p_retained = sum(values[0] for values in x_extras.values())
    return figures.ratio(
        figures.Figure(p_increase, figures.HAS_VALUE),
        figures.Figure(p_retained, figures.HAS_VALUE),
    )


def judgeProfitOnRetained(
    x_values: dict, x_extras: dict, x_ruleValues: dict, x_common: dict
):
    """増加した利益÷内部留保の合計（CF-6、004-SPEC-25）。判定はしない。

    値は (当期純利益,)。内部留保は、間の全部の年度の x_extras にある。
    """
    if len(x_values) < 2:
        return figures.Figure(None, figures.MISSING, "年度が2つ未満"), False
    return increaseOverRetained(x_values, x_extras), False


def judgeInventoryGrowth(
    x_values: dict, x_extras: dict, x_ruleValues: dict, x_common: dict
):
    """棚卸資産の年平均の伸び−当期純利益の年平均の伸び（BS-3）。"""
    p_averageYears = figures.fitAverageYears(len(x_values), x_common["average_years"])
    p_growths = [
        figures.annualGrowth(
            {year: values[index] for year, values in x_values.items()},
            p_averageYears,
        )
        for index in (0, 1)
    ]
    p_gap = figures.combine(sub, *p_growths)
    p_isPassed = (
        p_gap.status == figures.HAS_VALUE and p_gap.value <= x_ruleValues["max_gap"]
    )
    return p_gap, p_isPassed


def judgeDecreases(x_values: dict, x_extras: dict, x_ruleValues: dict, x_common: dict):
    """前の年度より小さい年の数。連続する年度の組だけを数える（BS-12）。"""
    p_decreases = [
        x_values[year][0] < x_values[year - 1][0]
        for year in x_values
        if year - 1 in x_values
    ]
    if not p_decreases:
        return figures.Figure(None, figures.MISSING, NO_PREVIOUS), False
    p_count = sum(p_decreases)
    p_figure = figures.Figure(Decimal(p_count), figures.HAS_VALUE)
    # 比べた年の全部で減っていれば、回数が少なくても満たさない。
    p_isPassed = p_count <= x_ruleValues["max_decreases"] and not all(p_decreases)
    return p_figure, p_isPassed


def judgeProfitTrend(
    x_values: dict, x_extras: dict, x_ruleValues: dict, x_common: dict
):
    """赤字の年度がなく、後の平均が最初の平均より大きい（PL-7）。

    平均の年数は common.average_years。
    """
    p_averageYears = figures.fitAverageYears(len(x_values), x_common["average_years"])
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
            Measure("有形固定資産", figures.YEN, readItem("property_plant_equipment")),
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
    YearlyRule(
        "PL-8",
        "特別損益の頻度",
        listLabels("extraordinary_loss", "income_before_tax"),
        (
            Measure(
                "特別損益の頻度",
                figures.PERCENT,
                extraordinaryLossRatio,
                "loss_share",
            ),
        ),
        commonKeys=("judge_years",),
        grade=gradeByMisses,
    ),
    YearlyRule(
        "CF-1",
        "オーナー・アーニングス",
        listLabels("net_income"),
        # オーナー収益は当期純利益（004-SPEC-15）。
        (
            Measure(
                "オーナー・アーニングス", figures.YEN, readItem("net_income"), "above"
            ),
        ),
        commonKeys=("judge_years",),
        grade=gradeAllYears,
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
            Measure("当期純利益", figures.YEN, readItem("net_income")),
        ),
        judgeInventoryGrowth,
        commonKeys=("average_years",),
        resultLabel="棚卸資産と当期純利益の年平均の伸びの差",
        resultUnit=figures.PERCENT,
    ),
    LongRule(
        "BS-6",
        "のれんの推移",
        listLabels("goodwill", "total_assets"),
        (Measure("のれん", figures.YEN, readItem("goodwill")),),
        judgeGoodwillSurge,
        extraMeasures=(Measure("資産合計", figures.YEN, readItem("total_assets")),),
    ),
    LongRule(
        "BS-12",
        "利益剰余金の推移",
        listLabels("retained_earnings"),
        (Measure("利益剰余金", figures.YEN, readItem("retained_earnings")),),
        judgeDecreases,
        resultLabel="利益剰余金が減った年の数",
        resultUnit=figures.COUNT,
    ),
    LongRule(
        "PL-7",
        "純利益・EPSの推移",
        listLabels("net_income"),
        (Measure("当期純利益", figures.YEN, readItem("net_income")),),
        judgeProfitTrend,
        commonKeys=("average_years",),
        shownMeasures=(Measure("1株あたり利益", figures.PRICE, shares.adjustedEps),),
    ),
    LongRule(
        "CF-2",
        "設備投資比率",
        listLabels("capex", "net_income"),
        (
            Measure("設備投資", figures.YEN, readItem("capex")),
            Measure("当期純利益", figures.YEN, readItem("net_income")),
        ),
        judgeCapexTotal,
        resultLabel="設備投資の合計÷当期純利益の合計",
        resultUnit=figures.PERCENT,
    ),
    LongRule(
        "CF-4",
        "1ドル・テスト",
        ("年度末の時価総額", *listLabels("net_income", "dividends_paid")),
        (Measure("年度末の時価総額", figures.YEN, shares.yearEndMarketCap),),
        judgeMarketCapGrowth,
        extraMeasures=(Measure("内部留保", figures.YEN, indicators.retainedProfit),),
        listExtraYears=listYearsAfterOldest,
        resultLabel="時価総額の増加÷内部留保の合計",
        resultUnit=figures.TIMES,
    ),
    LongRule(
        "CF-6",
        "留保利益の再投資効率",
        listLabels("net_income", "dividends_paid"),
        (Measure("当期純利益", figures.YEN, readItem("net_income")),),
        judgeProfitOnRetained,
        extraMeasures=(Measure("内部留保", figures.YEN, indicators.retainedProfit),),
        listExtraYears=listYearsAfterOldest,
        resultLabel="増加した利益÷内部留保の合計",
        resultUnit=figures.TIMES,
        isGraded=False,
    ),
)
SHOWN_RULES = (
    ShownRule(
        "BS-4",
        "流動比率（参考）",
        listLabels("current_assets", "current_liabilities"),
        (Measure("流動比率（参考）", figures.TIMES, currentRatio),),
    ),
    ShownRule(
        "BS-7",
        "無形資産",
        listLabels("intangible_assets"),
        (Measure("無形固定資産", figures.YEN, readItem("intangible_assets")),),
    ),
    ShownRule(
        "BS-8",
        "短期と長期の負債",
        listLabels(
            "short_term_borrowings",
            "current_portion_of_long_term_borrowings",
            "long_term_borrowings",
            "bonds",
        ),
        (Measure("短期と長期の負債", figures.TIMES, shortToLongDebt),),
    ),
    ShownRule(
        "PL-3",
        "研究開発費",
        listLabels("rd_expenses", "gross_profit"),
        (Measure("研究開発費", figures.PERCENT, researchRatio),),
    ),
    ShownRule(
        "CF-5",
        "株主還元の内容",
        (*listLabels("dividends_paid", "share_buybacks"), "年度末の株価"),
        (
            Measure("配当", figures.YEN, readItem("dividends_paid")),
            Measure("自己株式の取得", figures.YEN, readItem("share_buybacks")),
            Measure("年度末の株価", figures.PRICE, shares.adjustedYearEndPrice),
        ),
    ),
)
FLAG_RULES = (
    FlagRule(
        "BS-11",
        "優先株・種類株",
        listLabels("has_preferred_shares", "has_subordinated_bonds"),
        (
            Measure(
                "優先株・種類株の有無",
                figures.FLAG,
                readItem("has_preferred_shares"),
            ),
            Measure("劣後債の有無", figures.FLAG, readItem("has_subordinated_bonds")),
        ),
    ),
)
BUYBACK_RULES = (
    BuybackRule(
        "BS-13",
        "自己株式",
        (*listLabels("share_buybacks"), "年度末の時価総額"),
        (
            Measure("自己株式の取得÷年度末の時価総額", figures.PERCENT, buybackRatio),
            Measure("自己株式の取得", figures.YEN, readItem("share_buybacks")),
        ),
    ),
)
# 番号順（rules の一覧の順）。
ALL_RULES = tuple(
    sorted(
        (*YEARLY_RULES, *LONG_RULES, *SHOWN_RULES, *FLAG_RULES, *BUYBACK_RULES),
        key=lambda x_rule: list(rules.RULE_FIELDS).index(x_rule.rule_id),
    )
)


def judgeCompany(
    x_saved: saved.SavedCompany,
    x_rules: rules.Rules,
    x_peerMedians: dict[int, PeerMedian] | str | None,
) -> tuple[Judgement, ...]:
    """番号順の判定。x_peerMedians は BS-2 で使う。

    peerMedians の戻り値か、相手が失敗したときは PEERS_FAILED。

    対象外の業種と、財務の判定の全部を止めるときは、推移だけを残す。
    """

    def judgeRule(x_rule):
        if isinstance(x_rule, LongRule):
            return judgeLong(x_saved, x_rules, x_rule)
        if isinstance(x_rule, ShownRule):
            return judgeShown(x_saved, x_rules, x_rule)
        if isinstance(x_rule, FlagRule):
            return judgeLatest(x_saved, x_rules, x_rule)
        if isinstance(x_rule, BuybackRule):
            return judgeBuybacks(x_saved, x_rules, x_rule)
        return judgeYearly(x_saved, x_rules, x_rule, x_peerMedians)

    p_judgements = tuple(judgeRule(rule) for rule in ALL_RULES)
    p_stop = findStop(x_saved, x_rules)
    if p_stop is None:
        return p_judgements
    p_status, p_reasons = p_stop
    return tuple(
        replace(
            judgement,
            mark=None,
            status=p_status,
            result=None,
            resultLabel=None,
            resultUnit=None,
            reasons=p_reasons,
            notes=(),
            gaps=(),
            peerYears=(),
            buybackYears=(),
        )
        for judgement in p_judgements
    )


def findStop(
    x_saved: saved.SavedCompany, x_rules: rules.Rules
) -> tuple[str, tuple[str, ...]] | None:
    """28項目の全部を判定せず、価格も出さないときの (状態, 理由)。なければ None。"""
    p_sectors = x_rules.get("B-306")
    # 対象外の業種は、ほかのファイルが読めなくても「対象外」と分かる。
    if (
        isinstance(p_sectors, rules.RuleValues)
        and x_saved.company.sector33 in p_sectors.names
    ):
        return figures.EXCLUDED, ()
    p_reasons = listStopReasons(x_rules)
    return (figures.UNREADABLE_RULE, p_reasons) if p_reasons else None


def listStopReasons(x_rules: rules.Rules) -> tuple[str, ...]:
    """財務の判定を止める理由（対象外の業種の一覧、buffett-analysis.md の版）。"""
    p_reasons = listProblemTexts((x_rules.get("B-306"),))
    if x_rules.versions[rules.BUFFETT_FILE] is None:
        p_reasons += (f"{rules.VERSION_UNREADABLE}（context/{rules.BUFFETT_FILE}）",)
    return p_reasons


def countMarks(x_table: list[Judgement]) -> tuple[int, int]:
    """(○の数, ○△×が付いた項目の数)。"""
    return (
        sum(each.mark == PASSED for each in x_table),
        sum(each.mark is not None for each in x_table),
    )


def decideTotalStatus(
    x_rules: rules.Rules,
    x_statuses: list[str],
    x_tables: tuple[tuple[int, int], ...],
    x_failedSafety: tuple[str, ...],
) -> str:
    """B-310 の結果。x_tables は表ごとの countMarks の値。"""
    if x_statuses and set(x_statuses) == {figures.EXCLUDED}:
        return figures.EXCLUDED
    p_line = x_rules.get("B-310")
    if listStopReasons(x_rules) or isinstance(p_line, rules.RuleProblem):
        return figures.UNREADABLE_RULE
    # 下限が0でも、印の付いた項目がない表は判定できない。
    p_minJudged = max(p_line.values["min_judged"], 1)
    if any(judged < p_minJudged for _, judged in x_tables):
        return UNDETERMINABLE
    # 割り算をせずに、丸める前の値で比べる。
    p_rate = p_line.values["pass_rate"]
    p_isRateMet = all(passed >= p_rate * judged for passed, judged in x_tables)
    return MET if p_isRateMet and not x_failedSafety else NOT_MET


def judgeTotal(
    x_judgements: tuple[Judgement, ...], x_rules: rules.Rules
) -> TotalResult:
    """BS と PL・CF の2つの表の合格率と「安全」の×から出す（004-SPEC-14）。

    数は、B-310 を読めないときも入れる。
    """
    p_bs = [each for each in x_judgements if each.rule_id.startswith("BS-")]
    p_plcf = [each for each in x_judgements if each not in p_bs]
    p_bsCounts = countMarks(p_bs)
    p_plcfCounts = countMarks(p_plcf)
    p_failedSafety = tuple(
        each.rule_id
        for each in x_judgements
        if each.mark == FAILED and SAFETY_VIEW in each.view
    )
    p_statuses = [each.status for each in x_judgements]
    return TotalResult(
        decideTotalStatus(
            x_rules, p_statuses, (p_bsCounts, p_plcfCounts), p_failedSafety
        ),
        *p_bsCounts,
        *p_plcfCounts,
        p_failedSafety,
        {
            view: sum(each.mark == PASSED and view in each.view for each in p_bs)
            for view in rules.VIEWS
        },
        p_statuses.count(figures.MISSING),
        p_statuses.count(figures.EXCLUDED),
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


def findLackingStatus(x_figures: list[figures.Figure]) -> str | None:
    """○△×を付けられない状態。「データ不足」が「要確認」より先。なければ None。"""
    return next(
        (
            status
            for status in (figures.MISSING, figures.NEEDS_REVIEW)
            if any(figure.status == status for figure in x_figures)
        ),
        None,
    )


def buildMeasureSeries(
    x_saved: saved.SavedCompany,
    x_years: rules.RuleValues | rules.RuleProblem,
    x_measures: tuple[Measure, ...],
    x_key: str = "judge_years",
) -> tuple[figures.Series, ...]:
    """直近の年数分の推移。x_measures の順。x_years は common の x_key のルール。"""
    return tuple(
        indicators.buildSeries(
            x_saved,
            x_years,
            measure.label,
            measure.unit,
            measure.calculate,
            x_key,
        )
        for measure in x_measures
    )


def judgeLong(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_rule: LongRule
) -> Judgement:
    """値がそろう年度が少なければ「データ不足」。そろえば○か×。

    判定しない項目は「判定なし」。値を計算できなければ「計算できない」。
    """
    p_entry = x_rules.get(x_rule.rule_id)
    p_commonEntries = {
        key: x_rules.get(f"common.{key}") for key in (*LONG_KEYS, *x_rule.commonKeys)
    }
    p_series = buildMeasureSeries(
        x_saved,
        p_commonEntries["long_years"],
        (*x_rule.measures, *x_rule.extraMeasures, *x_rule.shownMeasures),
        "long_years",
    )
    p_extraStart = len(x_rule.measures)
    p_extraEnd = p_extraStart + len(x_rule.extraMeasures)
    p_byYear = groupByYear(p_series[:p_extraStart])
    p_extraByYear = groupByYear(p_series[p_extraStart:p_extraEnd])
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
    p_extras = {
        year: p_extraByYear.get(year, ())
        for year in x_rule.listExtraYears(tuple(p_used))
    }
    p_extraFigures = [figure for found in p_extras.values() for figure in found]
    p_extraStatus = findLackingStatus(p_extraFigures)
    if p_extraStatus is not None:
        p_extraGaps, _ = figures.joinGapsAndNotes(p_extraFigures)
        return replace(p_judgement, status=p_extraStatus, gaps=p_extraGaps)
    p_values, p_extraValues = (
        {
            year: tuple(figure.value for figure in found)
            for year, found in byYear.items()
        }
        for byYear in (p_used, p_extras)
    )
    p_result, p_isPassed = x_rule.judge(
        p_values, p_extraValues, p_entry.values, p_common
    )
    p_status = None if p_result is None else p_result.status
    if p_status == figures.MISSING:
        return replace(p_lacking, reasons=(p_result.reason,))
    # joinGapsAndNotes は2回たどるので、ジェネレーターを渡さない。
    _, p_notes = figures.joinGapsAndNotes(
        [figure for found in p_used.values() for figure in found]
    )
    if len(p_used) < p_common["long_years"]:
        p_notes = (f"{len(p_used)}年で計算", *p_notes)
    p_mark = PASSED if p_isPassed else FAILED
    p_judgedStatus = figures.HAS_VALUE
    if not x_rule.isGraded:
        p_mark = None
        p_isUncomputable = p_status == figures.UNCOMPUTABLE
        p_judgedStatus = p_status if p_isUncomputable else figures.NOT_JUDGED
    return replace(
        p_judgement,
        mark=p_mark,
        status=p_judgedStatus,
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
    x_peerMedians: dict[int, PeerMedian] | str | None,
) -> Judgement:
    p_entry = x_rules.get(x_rule.rule_id)
    p_yearEntries = {key: x_rules.get(f"common.{key}") for key in x_rule.commonKeys}
    p_series = buildMeasureSeries(
        x_saved, p_yearEntries["judge_years"], x_rule.measures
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
    p_common = {key: entry.values[key] for key, entry in p_yearEntries.items()}
    p_thresholds = [p_entry.values] * len(p_judgement.usedYears)
    p_lacking = []
    if x_rule.usesPeerMedian:
        if x_peerMedians is None or x_peerMedians == PEERS_FAILED:
            return replace(
                p_judgement,
                status=figures.NOT_JUDGED,
                reasons=(x_peerMedians or "同じ業種の指定がない",),
                view=p_entry.view,
            )
        p_thresholds = listPeerThresholds(p_judgement.usedYears, x_peerMedians)
        p_lacking = listYearsWithoutPeers(x_saved, p_judgement, x_peerMedians)
        p_peerYears = listPeerYears(x_saved, p_judgement.usedYears, x_peerMedians)
        p_judgement = replace(p_judgement, peerYears=p_peerYears)
    return countYears(p_judgement, x_rule, p_entry, p_thresholds, p_lacking, p_common)


def judgeShown(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_rule: ShownRule
) -> Judgement:
    """数字だけを出す。推移に値のない年度があれば、その状態にする。

    分母が0以下の年度があっても「判定なし」のままで、理由を出す。
    """
    p_entry = x_rules.get(x_rule.rule_id)
    p_judgeYears = x_rules.get("common.judge_years")
    p_series = buildMeasureSeries(x_saved, p_judgeYears, x_rule.measures)
    p_problems = listProblemTexts((p_entry, p_judgeYears))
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
    p_byYear = groupByYear(p_series)
    p_usable = {
        year: found
        for year, found in p_byYear.items()
        if not any(figures.isLacking(figure) for figure in found)
    }
    # 値のそろう年度があれば、その年度の数字を出す。
    p_figures = [
        figure for found in (p_usable or p_byYear).values() for figure in found
    ]
    p_gaps, p_notes = figures.joinGapsAndNotes(p_figures)
    if p_usable:
        p_notes = (*figures.yearsNote(len(p_usable), len(p_byYear)), *p_notes)
        p_judgement = replace(p_judgement, usedYears=tuple(p_usable))
    return replace(
        p_judgement,
        status=findLackingStatus(p_figures) or figures.NOT_JUDGED,
        reasons=figures.joinUnique(
            [figure.reason]
            for figure in p_figures
            if figure.status == figures.UNCOMPUTABLE
        ),
        notes=p_notes,
        gaps=p_gaps,
        view=p_entry.view,
    )


def judgeLatest(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_rule: FlagRule
) -> Judgement:
    """直近の年だけで決める。「あり」が1つでもあれば×（plan §1.3）。

    推移は表示だけなので、年数のルールが読めなくても判定する。
    """
    p_entry = x_rules.get(x_rule.rule_id)
    p_judgeYears = x_rules.get("common.judge_years")
    p_problems = listProblemTexts((p_entry,))
    p_judgement = Judgement(
        x_rule.rule_id,
        x_rule.label,
        mark=None,
        status=figures.UNREADABLE_RULE,
        usedYears=(x_saved.latestYear,),
        inputs=x_rule.inputs,
        series=buildMeasureSeries(x_saved, p_judgeYears, x_rule.measures),
        reasons=p_problems,
    )
    if p_problems:
        return p_judgement
    p_latest = [
        measure.calculate(x_saved, x_saved.latestYear) for measure in x_rule.measures
    ]
    p_judgement = replace(p_judgement, view=p_entry.view)
    p_hasValue = replace(p_judgement, status=figures.HAS_VALUE)
    if any(figure.value == HELD for figure in p_latest):
        return replace(p_hasValue, mark=FAILED)
    p_status = findLackingStatus(p_latest)
    if p_status is not None:
        p_gaps, _ = figures.joinGapsAndNotes(p_latest)
        return replace(p_judgement, status=p_status, gaps=p_gaps)
    return replace(p_hasValue, mark=PASSED)


def judgeBuybacks(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_rule: BuybackRule
) -> Judgement:
    """満たす年があれば○。なければ、分かる年が1年でもあれば×。

    取れる年数で判定する min_long_years は使わないが、読めなければ止める
    （spec §3「読めないときに止まる範囲」）。
    """
    p_entry = x_rules.get(x_rule.rule_id)
    p_commonEntries = {key: x_rules.get(f"common.{key}") for key in LONG_KEYS}
    p_problems = listProblemTexts((p_entry, *p_commonEntries.values()))
    p_judgement = Judgement(
        x_rule.rule_id,
        x_rule.label,
        mark=None,
        status=figures.UNREADABLE_RULE,
        inputs=x_rule.inputs,
        series=buildMeasureSeries(
            x_saved, p_commonEntries["long_years"], x_rule.measures, "long_years"
        ),
        reasons=p_problems,
    )
    if p_problems:
        return p_judgement
    if p_entry == rules.UNDECIDED:
        return replace(p_judgement, status=figures.UNDECIDED)
    p_longYears = p_commonEntries["long_years"].values["long_years"]
    p_checks = {
        year: checkBuybackYear(x_saved, year, p_entry.values)
        for year in indicators.listRecentYears(x_saved, p_longYears)
    }
    p_unknown = [figure for _, figure in p_checks.values() if figure is not None]
    p_judgement = replace(
        p_judgement,
        usedYears=tuple(
            year for year, (_, figure) in p_checks.items() if figure is None
        ),
        view=p_entry.view,
    )
    p_hasValue = replace(p_judgement, status=figures.HAS_VALUE)
    p_metYears = tuple(met for met, _ in p_checks.values() if met is not None)
    if p_metYears:
        return replace(p_hasValue, mark=PASSED, buybackYears=p_metYears)
    # 年数が0のルールでは、×と決めない。
    if not p_checks:
        return replace(p_judgement, status=figures.MISSING, reasons=("年度がない",))
    p_known = len(p_judgement.usedYears)
    p_status = findLackingStatus(p_unknown)
    if not p_known:
        p_gaps, _ = figures.joinGapsAndNotes(p_unknown)
        return replace(p_judgement, status=p_status, gaps=p_gaps)
    return replace(
        p_hasValue, mark=FAILED, notes=figures.yearsNote(p_known, p_longYears)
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
        if p_peer is None or not isOnlyOwn(p_peer, x_saved):
            continue
        p_reason = f"{year}年度は{ONLY_OWN}"
        p_gap = figures.Gap(
            p_label,
            year,
            x_saved.years[year].rows.period_end,
            figures.MISSING,
            p_reason,
        )
        p_figures.append(figures.Figure(None, figures.MISSING, p_reason, (p_gap,)))
    return p_figures


def listPeerYears(
    x_saved: saved.SavedCompany,
    x_years: tuple[int, ...],
    x_peerMedians: dict[int, PeerMedian],
) -> tuple[PeerYear, ...]:
    """文書に出す、年度ごとの中央値と会社。自社としか比べられない年度は出さない。"""
    p_peerYears = []
    for year in x_years:
        p_peer = x_peerMedians.get(year)
        if p_peer is None:
            p_reason = "値のある会社がない"
        elif isOnlyOwn(p_peer, x_saved):
            p_reason = ONLY_OWN
        else:
            p_median = figures.Figure(p_peer.median, figures.HAS_VALUE)
            p_peerYears.append(PeerYear(year, p_median, p_peer.codes))
            continue
        p_noMedian = figures.Figure(None, figures.MISSING, p_reason)
        p_peerYears.append(PeerYear(year, p_noMedian))
    return tuple(p_peerYears)


def isOnlyOwn(x_peer: PeerMedian, x_saved: saved.SavedCompany) -> bool:
    """その年度に値のある会社が、自社だけか（004-SPEC-27）。"""
    return x_peer.codes == {x_saved.company.code}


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
    x_entry: rules.RuleValues,
    x_thresholds: list[dict],
    x_lacking: list[figures.Figure],
    x_common: dict,
) -> Judgement:
    """値のある年度だけで、満たす年を数える。1年もなければ、○△×を付けない。

    x_thresholds は年度ごとの目安。x_lacking は、比べる相手が足りない年度。
    """
    p_allYears = listCheckedYears(x_rule, x_judgement.series)
    p_noPeerYears = {gap.year for figure in x_lacking for gap in figure.gaps}
    p_usable = [
        (number, checked, thresholds)
        for number, checked, thresholds in zip(
            x_judgement.usedYears, p_allYears, x_thresholds, strict=True
        )
        if number not in p_noPeerYears
        and not any(figures.isLacking(figure) for _, figure in checked)
    ]
    p_yearNotes = ()
    p_years = p_allYears
    if p_usable:
        p_yearNotes = figures.yearsNote(len(p_usable), len(p_allYears))
        p_numbers, p_years, x_thresholds = zip(*p_usable, strict=True)
        x_lacking = []
        x_judgement = replace(x_judgement, usedYears=p_numbers)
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
        notes=(*p_yearNotes, *p_notes),
        gaps=p_gaps,
        view=x_entry.view,
    )
    p_status = findLackingStatus(p_figures)
    if p_status is not None:
        return replace(p_judgement, status=p_status)
    # 年数が0のルールでは、全部の年で満たすことにしない。
    if not p_years:
        return replace(p_judgement, status=figures.MISSING, reasons=("年度がない",))
    p_metCount = sum(
        all(isMet(figure, key, thresholds) for key, figure in year)
        for year, thresholds in zip(p_years, x_thresholds, strict=True)
    )
    p_mark = x_rule.grade(p_metCount, len(p_years), x_entry.values, x_common)
    return replace(p_judgement, mark=p_mark, status=figures.HAS_VALUE)
