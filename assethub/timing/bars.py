"""判定日を決め、株価を判定日の株の単位にそろえる（006-SPEC-07、006-SPEC-08）。

保存した調整後の値は、古い行と基準がずれることがあるので使わない。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from assethub.data.store import Bar


@dataclass(frozen=True)
class Day:
    """1営業日の四本値（判定日の株の単位）。使えない値は None。"""

    date: date
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal | None


@dataclass(frozen=True)
class PriceSeries:
    """判定日までの営業日。古い順で、最後が判定日。"""

    days: tuple[Day, ...]

    @property
    def judgeDate(self) -> date:
        return self.days[-1].date

    @property
    def close(self) -> Decimal:
        """判定日の終値。"""
        return self.days[-1].close


def buildSeries(
    x_bars: Sequence[Bar], x_until: date | None = None
) -> PriceSeries | None:
    """終値がある最も新しい日までの営業日。x_bars は取引日の古い順。

    x_until より後の日は使わない。終値が1日もなければ None。
    """
    p_bars = [bar for bar in x_bars if x_until is None or bar.tradeDate <= x_until]
    while p_bars and p_bars[-1].close is None:
        p_bars.pop()
    p_days = []
    # その日より後の、判定日までの調整の係数の積。分からなければ None。
    p_factor = Decimal(1)
    for bar in reversed(p_bars):
        p_values = (bar.open, bar.high, bar.low, bar.close)
        # 売買がない日は、営業日に数えない。
        if any(value is not None for value in p_values):
            p_adjusted = (multiply(value, p_factor) for value in p_values)
            p_days.append(Day(bar.tradeDate, *p_adjusted))
        p_factor = multiply(bar.adjFactor, p_factor)
    return PriceSeries(tuple(reversed(p_days))) if p_days else None


def multiply(x_left: Decimal | None, x_right: Decimal | None) -> Decimal | None:
    return None if x_left is None or x_right is None else x_left * x_right


def isStale(x_judgeDate: date, x_today: date, x_overDays: int) -> bool:
    """判定日から実行日までが、暦で x_overDays 日を超えるか。"""
    return (x_today - x_judgeDate).days > x_overDays
