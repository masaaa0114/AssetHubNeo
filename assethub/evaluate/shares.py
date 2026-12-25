"""株式の分割・併合の倍率と、それをそろえた株数と1株あたり利益（004-SPEC-12）。"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from math import prod

from assethub.evaluate import figures, saved

# 倍率は小数第6位で四捨五入する（残すのは小数第5位まで）。
FACTOR_STEP = Decimal("0.00001")
FACTOR_LABEL = "株価の調整係数"
NO_FACTOR = "株価の調整係数がない"


@dataclass(frozen=True)
class Split:
    """分割・併合。factor は株数が何倍になるか。"""

    ex_date: date
    factor: Decimal


def listSplits(x_saved: saved.SavedCompany) -> list[Split]:
    """保存した株価にある分割・併合。権利落ち日の古い順。欠けは含まない。"""
    return [
        Split(price.trade_date, toMultiplier(price.adj_factor))
        for price in x_saved.prices
        if price.adj_factor_status == figures.HAS_VALUE and price.adj_factor != 1
    ]


def toMultiplier(x_adjFactor: Decimal) -> Decimal:
    return (1 / x_adjFactor).quantize(FACTOR_STEP, rounding=ROUND_HALF_UP)


def sharesIssued(
    x_saved: saved.SavedCompany, x_year: int, x_date: date
) -> figures.Figure:
    """年度末の発行済株式数を、取引日 x_date の株価と同じ基準にした数。"""
    return adjustedCount(x_saved, x_year, "shares_issued", x_date)


def sharesOutstanding(
    x_saved: saved.SavedCompany, x_year: int, x_date: date
) -> figures.Figure:
    """外の株数。発行済株式数と自己株式数を、それぞれそろえてから引く。"""
    return figures.combine(
        lambda x_issued, x_treasury: x_issued - x_treasury,
        sharesIssued(x_saved, x_year, x_date),
        adjustedCount(x_saved, x_year, "treasury_share_count", x_date),
    )


def adjustedCount(
    x_saved: saved.SavedCompany, x_year: int, x_item: str, x_date: date
) -> figures.Figure:
    """株数の項目に倍率を掛けて、1株未満を切り捨てる。"""
    p_count = x_saved.item(x_year, x_item)
    p_year = x_saved.years.get(x_year)
    if p_year is None:
        return p_count
    p_start = firstAppliedDay(x_saved, p_year.rows.period_end)
    p_multiplier = combinedMultiplier(
        x_saved,
        x_year,
        [price for price in x_saved.prices if p_start <= price.trade_date <= x_date],
    )
    return figures.combine(
        lambda x_count, x_multiplier: (x_count * x_multiplier).to_integral_value(
            rounding=ROUND_DOWN
        ),
        p_count,
        p_multiplier,
    )


def firstAppliedDay(x_saved: saved.SavedCompany, x_periodEnd: date) -> date:
    """決算期末日以前の取引日のうち、後ろから2番目の日。

    保存した株価に2日分なければ、保存した取引日の全部が対象。
    """
    p_days = [
        price.trade_date
        for price in x_saved.prices
        if price.trade_date <= x_periodEnd
    ]
    return p_days[-2] if len(p_days) >= 2 else date.min


def adjustedEps(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """1株あたり利益を、最新の株価と同じ基準にした値。"""
    p_eps = x_saved.item(x_year, "eps")
    p_year = x_saved.years.get(x_year)
    if p_year is None:
        return p_eps
    # 提出日までの分割は、書類の値に反映されている。
    p_submittedDay = p_year.submitted_at.date()
    p_latestDay = x_saved.latestPrice.trade_date
    p_multiplier = combinedMultiplier(
        x_saved,
        x_year,
        [
            price
            for price in x_saved.prices
            if p_submittedDay < price.trade_date <= p_latestDay
        ],
    )
    return figures.combine(
        lambda x_eps, x_multiplier: x_eps / x_multiplier, p_eps, p_multiplier
    )


def combinedMultiplier(
    x_saved: saved.SavedCompany, x_year: int, x_prices: list
) -> figures.Figure:
    """期間の株価にある倍率の積。調整係数がない取引日があれば「データ不足」。"""
    if any(price.adj_factor_status != figures.HAS_VALUE for price in x_prices):
        return saved.buildNoValue(
            FACTOR_LABEL,
            x_year,
            x_saved.years[x_year].rows.period_end,
            figures.MISSING,
            NO_FACTOR,
        )
    p_product = prod(
        (toMultiplier(price.adj_factor) for price in x_prices if price.adj_factor != 1),
        start=Decimal(1),
    )
    return figures.Figure(p_product, figures.HAS_VALUE)
