"""株価の指標を、営業日と同じ長さの列で出す（006-SPEC-08）。

「N日前に交差した」を列を見るだけで確かめられるように、全部の日の分を先に計算する。
どの列も、その日より後の株価を使わない。浮動小数点数を使わない。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, localcontext

from assethub.evaluate.rules import RuleValues
from assethub.timing.bars import PriceSeries
from assethub.timing.rules import TimingRules

PRECISION = 28
Values = tuple[Decimal | None, ...]


@dataclass(frozen=True)
class Column:
    """1つの指標の列。出せない日は None。"""

    values: Values
    # 1つの値を出すのに要る日数。
    need: int
    # その日まで、使う株価が続けてそろっている日数。
    runs: tuple[int, ...]
    # 判定日の値の計算を始めた日。使える株価がなければ None。
    startDate: date | None

    def explain(self, x_index: int) -> str | None:
        """その日の値がない理由。値があれば None。"""
        if self.values[x_index] is not None:
            return None
        p_run = self.runs[x_index]
        if p_run == x_index + 1:
            return f"日数が足りない（要る日数{self.need}日、ある日数{p_run}日）"
        return f"値がない日がある（要る日数{self.need}日、続けてある日数{p_run}日）"


@dataclass(frozen=True)
class Indicators:
    """使う数値のルールを読めないか「未定」の指標は None。"""

    short: Column | None
    middle: Column | None
    long: Column | None
    center: Column | None
    sigma: Column | None
    rsi: Column | None
    macd: Column | None
    signal: Column | None


def calculate(x_series: PriceSeries, x_rules: TimingRules) -> Indicators:
    p_closes = tuple(day.close for day in x_series.days)

    def build(x_values, x_need):
        return buildColumn(x_series, x_values, x_need, p_closes)

    with localcontext(Context(prec=PRECISION)):
        p_columns = dict.fromkeys(Indicators.__dataclass_fields__)
        for name, days in getValues(x_rules, "moving_average").items():
            p_columns[name] = build(average(p_closes, days), days)
        for days in getValues(x_rules, "bollinger").values():
            p_center = average(p_closes, days)
            p_columns["center"] = build(p_center, days)
            p_columns["sigma"] = build(deviate(p_closes, p_center, days), days)
        for days in getValues(x_rules, "rsi").values():
            p_columns["rsi"] = build(calculateRsi(p_closes, days), days + 1)
        p_macdDays = getValues(x_rules, "macd")
        if p_macdDays:
            p_slow = p_macdDays["slow"]
            p_macd = subtract(
                smooth(p_closes, p_macdDays["fast"]), smooth(p_closes, p_slow)
            )
            p_columns["macd"] = build(p_macd, p_slow)
            p_columns["signal"] = build(
                smooth(p_macd, p_macdDays["signal"]), p_slow + p_macdDays["signal"] - 1
            )
    return Indicators(**p_columns)


def getValues(x_rules: TimingRules, x_key: str) -> dict:
    """項目の数値。使えなければ空。"""
    p_entry = x_rules.get(x_key)
    return p_entry.values if isinstance(p_entry, RuleValues) else {}


def buildColumn(
    x_series: PriceSeries, x_values: Values, x_need: int, x_inputs: Sequence
) -> Column:
    """x_inputs は日ごとの、計算に使う株価。None の日で途切れる。"""
    p_runs = []
    p_run = 0
    for value in x_inputs:
        p_run = 0 if value is None else p_run + 1
        p_runs.append(p_run)
    p_startDate = x_series.days[len(p_runs) - p_run].date if p_run else None
    return Column(tuple(x_values), x_need, tuple(p_runs), p_startDate)


def listWindows(x_values: Values, x_days: int):
    """日ごとの、その日を含む直近 x_days 日の値。そろわない日は None。"""
    for end in range(1, len(x_values) + 1):
        p_window = x_values[max(end - x_days, 0) : end]
        yield None if len(p_window) < x_days or None in p_window else p_window


def average(x_values: Values, x_days: int) -> Values:
    return tuple(
        None if window is None else sum(window) / x_days
        for window in listWindows(x_values, x_days)
    )


def deviate(x_values: Values, x_centers: Values, x_days: int) -> Values:
    """標準偏差（x_days で割る）。"""
    return tuple(
        None
        if window is None
        else (sum((value - center) ** 2 for value in window) / x_days).sqrt()
        for window, center in zip(listWindows(x_values, x_days), x_centers, strict=True)
    )


def subtract(x_left: Values, x_right: Values) -> Values:
    return tuple(
        None if left is None or right is None else left - right
        for left, right in zip(x_left, x_right, strict=True)
    )


def smooth(x_values: Values, x_days: int) -> Values:
    """指数平均。最初の値は単純な平均、重みは 2÷(日数+1)。"""
    p_weight = Decimal(2) / (x_days + 1)
    return carry(
        x_values, x_days, lambda x_last, x_value: x_last + (x_value - x_last) * p_weight
    )


def carry(x_values: Values, x_days: int, x_step) -> Values:
    """最初の x_days 個の平均から始め、前の値を引き継ぐ列。

    値がない日で途切れたら、その次の日から始め直す。
    """
    p_result = []
    p_last = None
    for value, first in zip(x_values, average(x_values, x_days), strict=True):
        if value is None:
            p_last = None
        else:
            p_last = first if p_last is None else x_step(p_last, value)
        p_result.append(p_last)
    return tuple(p_result)


def calculateRsi(x_closes: Values, x_days: int) -> Values:
    """ワイルダーの方法。"""
    p_moves = (None, *subtract(x_closes[1:], x_closes[:-1]))

    def smoothMoves(x_sign):
        p_parts = tuple(
            None if move is None else max(move * x_sign, Decimal(0)) for move in p_moves
        )
        return carry(
            p_parts,
            x_days,
            lambda x_last, x_value: (x_last * (x_days - 1) + x_value) / x_days,
        )

    return tuple(
        None if gain is None else toRsi(gain, loss)
        for gain, loss in zip(smoothMoves(1), smoothMoves(-1), strict=True)
    )


def toRsi(x_gain: Decimal, x_loss: Decimal) -> Decimal:
    if x_loss == 0:
        return Decimal(50 if x_gain == 0 else 100)
    return 100 * x_gain / (x_gain + x_loss)
