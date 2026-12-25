"""価格の式（004-SPEC-15、16、20）。割引率は表の値を使う。

計算は figures.exactContext の中で呼ぶ。
"""

from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from operator import mul

from assethub.evaluate import figures, indicators, rules, saved, shares

# 1株の価値と価格は小数第6位で四捨五入する（残すのは小数第5位まで）。
VALUE_STEP = Decimal("0.00001")


@dataclass(frozen=True)
class Rates:
    """価格の計算に使った割引率と、10年より先の成長率（g2）。"""

    conservativeDiscount: figures.Figure
    standardDiscount: figures.Figure
    conservativeTerminal: figures.Figure
    standardTerminal: figures.Figure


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


def valueCompany(x_saved: saved.SavedCompany, x_rules: rules.Rules) -> Valuation:
    p_price = x_rules.get("B-501").values
    p_latest = x_saved.latestYear
    p_years = indicators.listRecentYears(x_saved, p_price["base_years"])
    p_baseEarnings = figures.average(
        [x_saved.item(year, "net_income") for year in p_years]
    )
    p_rawGrowth = calculateGrowth(x_saved, x_rules, p_years)
    p_shares = shares.sharesOutstanding(
        x_saved, p_latest, x_saved.latestPrice.trade_date
    )
    p_cash = x_saved.item(p_latest, "cash_and_deposits")
    p_securities = x_saved.item(p_latest, "securities")
    p_debt = saved.totalDebt(x_saved, p_latest)

    def valueScenario(x_name):
        """(1株の価値, 使った g1, 割引率, g2)。"""
        p_discount = Decimal(p_price[f"{x_name}.discount_rate"])
        p_terminal = Decimal(p_price[f"{x_name}.terminal_growth"])
        p_cap = Decimal(p_price[f"{x_name}.growth_cap"])
        p_growth = figures.combine(
            lambda x_growth: min(x_growth, p_cap), p_rawGrowth
        )
        p_business = figures.combine(
            lambda x_base, x_growth: businessValue(
                x_base, x_growth, p_discount, p_terminal, p_price["forecast_years"]
            ),
            p_baseEarnings,
            p_growth,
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
        return (
            roundValue(figures.ratio(p_equity, p_shares)),
            p_growth,
            figures.Figure(p_discount, figures.HAS_VALUE),
            figures.Figure(p_terminal, figures.HAS_VALUE),
        )

    p_conservative, _, p_conservativeDiscount, p_conservativeTerminal = valueScenario(
        "conservative"
    )
    p_standard, p_growth, p_standardDiscount, p_standardTerminal = valueScenario(
        "standard"
    )
    return Valuation(
        baseEarnings=p_baseEarnings,
        growth=p_growth,
        conservative=p_conservative,
        standard=p_standard,
        fair=p_standard,
        tentative=scaleValue(p_standard, p_price["tentative_ratio"]),
        main=scaleValue(p_conservative, p_price["main_ratio"]),
        shares=p_shares,
        rates=Rates(
            p_conservativeDiscount,
            p_standardDiscount,
            p_conservativeTerminal,
            p_standardTerminal,
        ),
    )


def calculateGrowth(
    x_saved: saved.SavedCompany, x_rules: rules.Rules, x_years: range
) -> figures.Figure:
    """上限で止める前の g1。利益の伸びと、ROE×内部留保率の低い方。

    どちらかが負か計算できないときは0。x_years は平均を取る直近の年度。
    """
    p_returns = figures.average(
        [indicators.returnOnEquity(x_saved, year) for year in x_years]
    )
    p_retentions = figures.average(
        [
            figures.ratio(
                indicators.retainedProfit(x_saved, year),
                x_saved.item(year, "net_income"),
                year,
            )
            for year in x_years
        ]
    )
    p_lower = figures.combine(
        min,
        calculateProfitGrowth(x_saved, x_rules),
        figures.combine(mul, p_returns, p_retentions),
    )
    if p_lower.status == figures.UNCOMPUTABLE:
        return replace(p_lower, value=Decimal(0), status=figures.HAS_VALUE, reason=None)
    return figures.combine(lambda x_growth: max(x_growth, Decimal(0)), p_lower)


def calculateProfitGrowth(
    x_saved: saved.SavedCompany, x_rules: rules.Rules
) -> figures.Figure:
    """当期純利益の年平均の伸び（004-SPEC-08）。"""
    p_longYears, p_minYears, p_averageYears = (
        x_rules.get(f"common.{key}").values[key]
        for key in ("long_years", "min_long_years", "average_years")
    )
    p_profits = {
        year: x_saved.item(year, "net_income")
        for year in indicators.listRecentYears(x_saved, p_longYears)
    }
    p_used = {
        year: figure.value
        for year, figure in p_profits.items()
        if figure.status == figures.HAS_VALUE
    }
    if len(p_used) < p_minYears:
        p_gaps, _ = figures.joinGapsAndNotes(tuple(p_profits.values()))
        return figures.Figure(
            None, figures.MISSING, f"値のある年度が{p_minYears}未満", p_gaps
        )
    p_growth = figures.annualGrowth(p_used, p_averageYears)
    if len(p_used) < p_longYears:
        return replace(p_growth, notes=(f"{len(p_used)}年で計算",))
    return p_growth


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
