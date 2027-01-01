"""価格の式、割引率、区分、バリュエーションの数字（004-SPEC-12、13、15〜20）。

計算は figures.exactContext の中で呼ぶ。
"""

from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from operator import mul, sub

from assethub.evaluate import figures, indicators, judging, rules, saved, shares

# 1株の価値と価格は小数第6位で四捨五入する（残すのは小数第5位まで）。
VALUE_STEP = Decimal("0.00001")


# 区分と、そのルール番号（004-SPEC-19）。安い順で、最後は適正価格より上。
ZONES = (("強い買い", "B-502"), ("買い", "B-504"), ("ウォッチ", "B-505"))
ABOVE_FAIR_ZONE = ("見送り", "B-506")

# 価格を出さない理由（004-SPEC-17）。
NO_EARNINGS = "基準オーナー収益が0以下"
NO_VALUE = "1株の価値が0以下"
NO_BOND_YIELD = "利回りが未入力"
# 利益が1年分だけのときの理由と印。
ONE_YEAR = "1年分では利益の伸びを出せない"

# 価格に使う common の年数（spec §3「読めないときに止まる範囲」）。
COMMON_KEYS = ("long_years", "min_long_years", "average_years")


@dataclass(frozen=True)
class Rates:
    """価格の計算に使った割引率、10年より先の成長率（g2）、長期国債利回り。"""

    conservativeDiscount: figures.Figure
    standardDiscount: figures.Figure
    conservativeTerminal: figures.Figure
    standardTerminal: figures.Figure
    bondYield: figures.Figure
    bondDate: str | None


@dataclass(frozen=True)
class Multiple:
    """倍率や利回り。difference は過去の水準との差で、OE利回りにはない。"""

    current: figures.Figure
    difference: figures.Figure | None


@dataclass(frozen=True)
class Multiples:
    per: Multiple
    pbr: Multiple
    fcfYield: Multiple
    oeYield: Multiple


@dataclass(frozen=True)
class Valuation:
    baseEarnings: figures.Figure
    # 適正価格（標準の価値）に使った g1。
    growth: figures.Figure
    # 1株の価値。
    conservative: figures.Figure
    standard: figures.Figure
    # 3つの価格。
    fair: figures.Figure
    tentative: figures.Figure
    main: figures.Figure
    # 価格に使った外の株数。
    shares: figures.Figure
    rates: Rates
    # 価格の区分と、そのルール番号。出せないときは None で、zoneReason に理由。
    zone: str | None
    zoneReason: str | None
    zoneRule: str | None
    # 最新の終値×価格に使った外の株数。
    marketCap: figures.Figure
    # (標準の価値−現在株価)÷標準の価値。
    safetyMargin: figures.Figure
    multiples: Multiples
    # OE利回り−長期国債利回り。
    oeYieldSpread: figures.Figure


def valueCompany(x_saved: saved.SavedCompany, x_rules: rules.Rules) -> Valuation:
    p_priceRule = x_rules.get("B-501")
    p_bondRule = x_rules.get("bond_yield")
    p_commonRules = [x_rules.get(f"common.{key}") for key in COMMON_KEYS]
    p_latest = x_saved.latestYear
    p_shares = shares.sharesOutstanding(
        x_saved, p_latest, x_saved.latestPrice.trade_date
    )
    p_rates = buildRates(p_priceRule, p_bondRule)
    p_cash = x_saved.item(p_latest, "cash_and_deposits")
    p_securities = x_saved.item(p_latest, "securities")
    p_debt = saved.totalDebt(x_saved, p_latest)

    # 止まる範囲。基準オーナー収益、成長率、価値と価格の順に広い。
    p_status, p_reasons = judging.findStop(x_saved, x_rules) or (None, ())
    if p_status == figures.EXCLUDED:
        p_excluded = figures.Figure(None, figures.EXCLUDED)
        p_baseStop = p_growthStop = p_valueStop = p_excluded
    else:
        p_baseStop = findUnreadable((p_priceRule,))
        p_growthStop = findUnreadable((p_priceRule, *p_commonRules))
        p_valueStop = findUnreadable(
            (p_priceRule, p_bondRule, *p_commonRules), p_reasons
        )

    # 成長率が止まらなければ基準オーナー収益も止まらないので、p_years は決まる。
    p_baseEarnings = p_baseStop
    if p_baseEarnings is None:
        p_years = indicators.listRecentYears(x_saved, p_priceRule.values["base_years"])
        p_baseEarnings = figures.averageAvailable(
            [x_saved.item(year, "net_income") for year in p_years]
        )
    p_rawGrowth = None
    if p_growthStop is None:
        p_rawGrowth = calculateGrowth(x_saved, x_rules, p_years)

    def capGrowth(x_name):
        """x_name（B-501 の欄の名前）の上限で止めた g1。"""
        if p_growthStop is not None:
            return p_growthStop
        p_cap = Decimal(p_priceRule.values[f"{x_name}.growth_cap"])
        return figures.combine(lambda x_growth: min(x_growth, p_cap), p_rawGrowth)

    def valueScenario(x_name, x_discount, x_terminal):
        """1株の価値。"""
        p_business = figures.combine(
            lambda x_base, x_growth, x_rate, x_terminalRate: businessValue(
                x_base,
                x_growth,
                x_rate,
                x_terminalRate,
                p_priceRule.values["forecast_years"],
            ),
            p_baseEarnings,
            capGrowth(x_name),
            x_discount,
            x_terminal,
        )
        p_equity = figures.combine(
            lambda x_business, x_cash, x_securities, x_debt: (
                x_business + x_cash + x_securities - x_debt
            ),
            p_business,
            p_cash,
            p_securities,
            p_debt,
        )
        return roundValue(figures.ratio(p_equity, p_shares))

    if p_valueStop is None:
        p_conservative = valueScenario(
            "conservative",
            p_rates.conservativeDiscount,
            p_rates.conservativeTerminal,
        )
        p_standard = valueScenario(
            "standard", p_rates.standardDiscount, p_rates.standardTerminal
        )
        p_fair, p_tentative, p_main = buildPrices(
            p_baseEarnings, p_conservative, p_standard, p_priceRule.values
        )
    else:
        p_conservative = p_standard = p_valueStop
        p_fair = p_tentative = p_main = p_valueStop

    p_zone, p_zoneReason, p_zoneRule = decideZone(
        x_saved.latestPrice.close, p_fair, p_tentative, p_main
    )
    p_close = x_saved.latestPrice.close
    p_marketCap = figures.combine(lambda x_shares: p_close * x_shares, p_shares)
    p_multiples = buildMultiples(x_saved, x_rules, p_marketCap, p_baseEarnings)
    return Valuation(
        baseEarnings=p_baseEarnings,
        growth=capGrowth("standard"),
        conservative=p_conservative,
        standard=p_standard,
        fair=p_fair,
        tentative=p_tentative,
        main=p_main,
        shares=p_shares,
        rates=p_rates,
        zone=p_zone,
        zoneReason=p_zoneReason,
        zoneRule=p_zoneRule,
        marketCap=p_marketCap,
        safetyMargin=calculateSafetyMargin(p_standard, p_fair, p_close),
        multiples=p_multiples,
        oeYieldSpread=calculateYieldSpread(
            p_multiples.oeYield.current, p_rates.bondYield
        ),
    )


def findStopped(*x_figures) -> figures.Figure | None:
    """「対象外」か「ルールを読み取れない」の最初の Figure。なければ None。

    figures.combine はこの2つを引き継がないので、計算の前に分ける。
    """
    p_stopStatuses = (figures.EXCLUDED, figures.UNREADABLE_RULE)
    return next(
        (figure for figure in x_figures if figure.status in p_stopStatuses), None
    )


def calculateSafetyMargin(x_standard, x_fair, x_close) -> figures.Figure:
    """今の株価が標準の価値より何割安いか。高ければマイナス。

    価格を「計算できない」にするときは、安全域も同じ理由で出さない。
    """
    if x_fair.reason in (NO_EARNINGS, NO_VALUE):
        return x_fair
    return findStopped(x_standard) or figures.ratio(
        figures.combine(lambda x_value: x_value - x_close, x_standard), x_standard
    )


def calculateYieldSpread(x_oeYield, x_bondYield) -> figures.Figure:
    """OE利回り−長期国債利回り。"""
    return findStopped(x_oeYield, x_bondYield) or figures.combine(
        sub, x_oeYield, x_bondYield
    )


def buildMultiples(
    x_saved: saved.SavedCompany,
    x_rules: rules.Rules,
    x_marketCap: figures.Figure,
    x_baseEarnings: figures.Figure,
) -> Multiples:
    """PER、PBR、FCF利回り、OE利回り。分母が0以下は計算できない。"""
    p_latest = x_saved.latestYear

    def calculatePer(x_year, x_cap):
        return figures.ratio(x_cap, x_saved.item(x_year, "net_income"))

    def calculatePbr(x_year, x_cap):
        return figures.ratio(x_cap, x_saved.item(x_year, "equity"))

    def calculateFcfYield(x_year, x_cap):
        return figures.ratio(indicators.freeCashFlow(x_saved, x_year), x_cap)

    p_yearRules = [
        x_rules.get(f"common.{key}") for key in ("long_years", "min_long_years")
    ]
    p_historyStop = findUnreadable(p_yearRules)
    p_yearEnds = []
    if p_historyStop is None:
        p_longYears = p_yearRules[0].values["long_years"]
        p_minYears = p_yearRules[1].values["min_long_years"]
        p_yearEnds = shares.listYearEnds(
            x_saved, indicators.listRecentYears(x_saved, p_longYears)
        )

    def buildMultiple(x_calculate):
        p_current = x_calculate(p_latest, x_marketCap)
        if p_historyStop is not None:
            return Multiple(p_current, p_historyStop)
        p_history = [x_calculate(end.year, end.marketCap) for end in p_yearEnds]
        p_median = medianOfYears(p_history, p_longYears, p_minYears)
        return Multiple(p_current, figures.combine(sub, p_current, p_median))

    return Multiples(
        per=buildMultiple(calculatePer),
        pbr=buildMultiple(calculatePbr),
        fcfYield=buildMultiple(calculateFcfYield),
        oeYield=Multiple(
            findStopped(x_baseEarnings) or figures.ratio(x_baseEarnings, x_marketCap),
            None,
        ),
    )


def medianOfYears(x_figures, x_longYears, x_minYears) -> figures.Figure:
    """値のある年度の中央値。年数の扱いは 004-SPEC-08 の10年で見るものと同じ。"""
    p_used = [
        figure.value for figure in x_figures if figure.status == figures.HAS_VALUE
    ]
    # 下限が0でも、値のある年度がなければ中央値は出せない。
    if len(p_used) < max(x_minYears, 1):
        p_gaps, _ = figures.joinGapsAndNotes(x_figures)
        return figures.Figure(
            None, figures.MISSING, f"値のある年度が{x_minYears}未満", p_gaps
        )
    p_notes = (f"{len(p_used)}年で計算",) if len(p_used) < x_longYears else ()
    return figures.Figure(figures.median(p_used), figures.HAS_VALUE, notes=p_notes)


def findUnreadable(x_entries, x_reasons=()) -> figures.Figure | None:
    """読めないルールがあれば「ルールを読み取れない」の Figure。なければ None。"""
    p_reasons = figures.joinUnique((x_reasons, judging.listProblemTexts(x_entries)))
    if not p_reasons:
        return None
    return figures.Figure(None, figures.UNREADABLE_RULE, "、".join(p_reasons))


def buildRates(x_priceRule, x_bondRule) -> Rates:
    """割引率は、表の値と「利回り＋上乗せ」の大きい方（004-SPEC-18）。"""
    p_bondDate = None
    p_bondYield = findUnreadable((x_bondRule,))
    if p_bondYield is None:
        p_bondDate = x_bondRule.date
        p_value = x_bondRule.values.get("value")
        if p_value is None:
            p_bondYield = figures.Figure(None, figures.MISSING, NO_BOND_YIELD)
        else:
            p_bondYield = figures.Figure(Decimal(p_value), figures.HAS_VALUE)

    p_priceStop = findUnreadable((x_priceRule,))
    p_discountStop = findUnreadable((x_priceRule, x_bondRule))

    def readRate(x_key):
        return Decimal(x_priceRule.values[x_key])

    def buildDiscount(x_name):
        if p_discountStop is not None:
            return p_discountStop
        p_rate = readRate(f"{x_name}.discount_rate")
        if p_bondYield.status == figures.HAS_VALUE:
            p_spread = readRate(f"{x_name}.bond_spread")
            p_rate = max(p_rate, p_bondYield.value + p_spread)
        return figures.Figure(p_rate, figures.HAS_VALUE)

    def buildTerminal(x_name):
        if p_priceStop is not None:
            return p_priceStop
        return figures.Figure(readRate(f"{x_name}.terminal_growth"), figures.HAS_VALUE)

    return Rates(
        conservativeDiscount=buildDiscount("conservative"),
        standardDiscount=buildDiscount("standard"),
        conservativeTerminal=buildTerminal("conservative"),
        standardTerminal=buildTerminal("standard"),
        bondYield=p_bondYield,
        bondDate=p_bondDate,
    )


def buildPrices(x_baseEarnings, x_conservative, x_standard, x_price):
    """(適正価格, 打診買い価格, 本命価格)。x_price は B-501 の値。"""
    p_reason = findUncomputableReason(x_baseEarnings, x_conservative, x_standard)
    if p_reason is not None:
        p_none = replace(
            x_standard, value=None, status=figures.UNCOMPUTABLE, reason=p_reason
        )
        return p_none, p_none, p_none
    return (
        x_standard,
        scaleValue(x_standard, x_price["tentative_ratio"]),
        scaleValue(x_conservative, x_price["main_ratio"]),
    )


def findUncomputableReason(x_baseEarnings, x_conservative, x_standard) -> str | None:
    """価格を「計算できない」にする理由（004-SPEC-17）。値がそろわなければ None。"""
    p_figures = (x_baseEarnings, x_conservative, x_standard)
    if any(figure.status != figures.HAS_VALUE for figure in p_figures):
        return None
    if x_baseEarnings.value <= 0:
        return NO_EARNINGS
    if min(x_conservative.value, x_standard.value) <= 0:
        return NO_VALUE
    return None


def decideZone(x_close, x_fair, x_tentative, x_main):
    """(区分, 出せない理由, ルール番号)。切り捨てる前の価格と比べる。"""
    if x_fair.status != figures.HAS_VALUE:
        # ルールを読み取れないときは、どのファイルのどの番号かまで出す。
        p_isUnreadable = x_fair.status == figures.UNREADABLE_RULE
        return None, x_fair.reason if p_isUnreadable else x_fair.status, None
    for limit, (zone, ruleId) in zip((x_main, x_tentative, x_fair), ZONES, strict=True):
        if x_close <= limit.value:
            return zone, None, ruleId
    p_zone, p_ruleId = ABOVE_FAIR_ZONE
    return p_zone, None, p_ruleId


def calculateGrowth(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_years: range
) -> figures.Figure:
    """上限で止める前の g1。利益の伸びと、ROE×内部留保率の低い方。

    どちらかが負か計算できないときは0。x_years は平均を取る直近の年度。
    """
    p_returns = figures.averageAvailable(
        [indicators.returnOnEquity(x_saved, year) for year in x_years]
    )
    p_retentions = figures.averageAvailable(
        [
            figures.ratio(
                indicators.retainedProfit(x_saved, year),
                x_saved.item(year, "net_income"),
                year,
            )
            for year in x_years
        ]
    )
    p_profitGrowth = calculateProfitGrowth(x_saved, x_rules)
    if p_profitGrowth.reason == ONE_YEAR:
        # 伸びを見込まず、低い方の価格にする。
        return figures.Figure(Decimal(0), figures.HAS_VALUE, notes=(ONE_YEAR,))
    p_lower = figures.combine(
        min,
        p_profitGrowth,
        figures.combine(mul, p_returns, p_retentions),
    )
    if p_lower.status == figures.UNCOMPUTABLE:
        return replace(p_lower, value=Decimal(0), status=figures.HAS_VALUE, reason=None)
    return figures.combine(lambda x_growth: max(x_growth, Decimal(0)), p_lower)


def calculateProfitGrowth(
    x_saved: saved.SavedCompany, x_rules: rules.Rules
) -> figures.Figure:
    """当期純利益の年平均の伸び（004-SPEC-08）。"""
    p_averageYears = x_rules.get("common.average_years").values["average_years"]
    p_profits, p_notes, p_missing = collectLongProfits(x_saved, x_rules)
    if p_missing is not None:
        return p_missing
    if len(p_profits) == 1:
        return figures.Figure(None, figures.MISSING, ONE_YEAR, notes=p_notes)
    p_averageYears = figures.fitAverageYears(len(p_profits), p_averageYears)
    return replace(figures.annualGrowth(p_profits, p_averageYears), notes=p_notes)


def collectLongProfits(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_leastYears: int = 0
) -> tuple[dict[int, Decimal], tuple[str, ...], figures.Figure | None]:
    """直近の長い年数の当期純利益（004-SPEC-08）。

    戻り値は ({年度: 値}, 「〇年で計算」の印, 足りないときの「データ不足」)。
    値のある年度が min_long_years か x_leastYears に満たなければ、足りないとする。
    """
    p_longYears, p_minYears = (
        x_rules.get(f"common.{key}").values[key]
        for key in ("long_years", "min_long_years")
    )
    p_figures = {
        year: x_saved.item(year, "net_income")
        for year in indicators.listRecentYears(x_saved, p_longYears)
    }
    p_used = {
        year: figure.value
        for year, figure in p_figures.items()
        if figure.status == figures.HAS_VALUE
    }
    p_notes = (f"{len(p_used)}年で計算",) if len(p_used) < p_longYears else ()
    p_missing = None
    if len(p_used) < max(p_minYears, x_leastYears):
        p_gaps, _ = figures.joinGapsAndNotes(tuple(p_figures.values()))
        p_missing = figures.Figure(
            None, figures.MISSING, f"値のある年度が{p_minYears}未満", p_gaps
        )
    return p_used, p_notes, p_missing


def businessValue(
    x_base: Decimal,
    x_growth: Decimal,
    x_discount: Decimal,
    x_terminal: Decimal,
    x_forecastYears: int,
) -> Decimal:
    """事業の価値。利益は1年目から成長させ、予測の後は x_terminal で伸び続ける。"""
    p_forecast = sum(
        x_base * (1 + x_growth) ** year / (1 + x_discount) ** year
        for year in range(1, x_forecastYears + 1)
    )
    p_lastProfit = x_base * (1 + x_growth) ** x_forecastYears
    p_beyond = p_lastProfit * (1 + x_terminal) / (x_discount - x_terminal)
    return p_forecast + p_beyond / (1 + x_discount) ** x_forecastYears


def roundValue(x_figure: figures.Figure) -> figures.Figure:
    """切り捨てる前の値（004-SPEC-20）。"""
    return figures.combine(
        lambda x_value: x_value.quantize(VALUE_STEP, rounding=ROUND_HALF_UP), x_figure
    )


def scaleValue(x_figure: figures.Figure, x_ratio) -> figures.Figure:
    return roundValue(figures.combine(lambda x_value: x_value * x_ratio, x_figure))
