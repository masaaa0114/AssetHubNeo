"""株価の指標を、営業日と同じ長さの列で出す（006-SPEC-08）。

「N日前に交差した」を列を見るだけで確かめられるように、全部の日の分を先に計算する。
どの列も、その日より後の株価を使わない。浮動小数点数を使わない。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, localcontext

from assethub.evaluate.rules import RuleValues
from assethub.timing.bars import Day, PriceSeries
from assethub.timing.rules import TimingRules

PRECISION = 28
# パラボリックの向きを決めるのに要る日数。
PARABOLIC_NEED = 2
Values = tuple[Decimal | None, ...]


@dataclass(frozen=True)
class Column:
    """1つの指標の列。出せない日は None。"""

    values: Values | tuple[bool | None, ...]
    # 1つの値を出すのに要る日数。
    need: int
    # その日まで、使う株価が続けてそろっている日数。
    runs: tuple[int, ...]
    # 判定日の値の計算を始めた日。使える株価がなければ None。
    startDate: date | None

    def explain(self, x_index: int, x_back: int = 0) -> str | None:
        """x_index の日から x_back 日前の値がない理由。値があれば None。

        日数は、x_index の日までで数える。
        """
        if x_index >= x_back and self.values[x_index - x_back] is not None:
            return None
        return describeLack(self.runs, x_index, self.need + x_back)


def describeLack(x_runs: Sequence[int], x_index: int, x_need: int) -> str:
    """x_index の日まで続く x_need 日の株価がそろわない理由。"""
    p_run = x_runs[x_index]
    if p_run == x_index + 1:
        return f"日数が足りない（要る日数{x_need}日、ある日数{p_run}日）"
    return f"値がない日がある（要る日数{x_need}日、続けてある日数{p_run}日）"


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
    cloudTop: Column | None
    cloudBottom: Column | None
    # パラボリックの線と、その向き（上向きなら True）。
    sar: Column | None
    isRising: Column | None
    # 終値と RSI の山の、日の番号。古い順。
    closePeaks: tuple[int, ...] | None
    rsiPeaks: tuple[int, ...] | None


def calculate(x_series: PriceSeries, x_rules: TimingRules) -> Indicators:
    p_closes = tuple(day.close for day in x_series.days)

    # 高値、安値、終値の全部がある日だけを、それらを使う指標に使う。
    p_ranges = tuple(
        None if None in (day.high, day.low, day.close) else day for day in x_series.days
    )

    def build(x_values, x_need, x_inputs=p_closes):
        return buildColumn(x_series, x_values, x_need, x_inputs)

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
        p_cloudDays = getValues(x_rules, "ichimoku")
        if p_cloudDays:
            p_top, p_bottom = calculateCloud(p_ranges, *p_cloudDays.values())
            p_need = max(p_cloudDays.values()) + p_cloudDays["base"] - 1
            p_columns["cloudTop"] = build(p_top, p_need, p_ranges)
            p_columns["cloudBottom"] = build(p_bottom, p_need, p_ranges)
        p_steps = getValues(x_rules, "parabolic")
        if p_steps:
            p_sar, p_isRising = followParabolic(p_ranges, *p_steps.values())
            p_columns["sar"] = build(p_sar, PARABOLIC_NEED, p_ranges)
            p_columns["isRising"] = build(p_isRising, PARABOLIC_NEED, p_ranges)
    for sideDays in getValues(x_rules, "peak").values():
        p_columns["closePeaks"] = findPeaks(p_closes, sideDays)
        if p_columns["rsi"] is not None:
            p_columns["rsiPeaks"] = findPeaks(p_columns["rsi"].values, sideDays)
    return Indicators(**p_columns)


def getValues(x_rules: TimingRules, x_key: str) -> dict:
    """項目の数値。使えなければ空。"""
    p_entry = x_rules.get(x_key)
    return p_entry.values if isinstance(p_entry, RuleValues) else {}


def buildColumn(
    x_series: PriceSeries, x_values: Values, x_need: int, x_inputs: Sequence
) -> Column:
    """x_inputs は日ごとの、計算に使う株価。None の日で途切れる。"""
    p_runs = countRuns(x_inputs)
    p_run = p_runs[-1]
    p_startDate = x_series.days[len(p_runs) - p_run].date if p_run else None
    return Column(tuple(x_values), x_need, p_runs, p_startDate)


def countRuns(x_inputs: Sequence) -> tuple[int, ...]:
    """その日まで、値が続けてある日数。"""
    p_runs = []
    p_run = 0
    for value in x_inputs:
        p_run = 0 if value is None else p_run + 1
        p_runs.append(p_run)
    return tuple(p_runs)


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


def calculateCloud(
    x_days: Sequence[Day | None], x_conversion: int, x_base: int, x_span: int
) -> tuple[Values, Values]:
    """一目の雲の上限と下限。

    先行スパンは、計算した日を1日目として x_base 日目に置く。
    """

    def findMiddle(x_count):
        return [
            None
            if window is None
            else (max(day.high for day in window) + min(day.low for day in window)) / 2
            for window in listWindows(x_days, x_count)
        ]

    p_tops = []
    p_bottoms = []
    for fast, slow, spanB in zip(
        findMiddle(x_conversion), findMiddle(x_base), findMiddle(x_span), strict=True
    ):
        if None in (fast, slow, spanB):
            p_tops.append(None)
            p_bottoms.append(None)
        else:
            p_spanA = (fast + slow) / 2
            p_tops.append(max(p_spanA, spanB))
            p_bottoms.append(min(p_spanA, spanB))
    p_blank = [None] * (x_base - 1)
    p_count = len(x_days)
    return (
        tuple((p_blank + p_tops)[:p_count]),
        tuple((p_blank + p_bottoms)[:p_count]),
    )


def followParabolic(
    x_days: Sequence[Day | None], x_step: Decimal, x_max: Decimal
) -> tuple[Values, tuple[bool | None, ...]]:
    """ワイルダーの方法の、線と向き。値がない日で途切れたら、始め直す。

    下向きは、高値と安値、最大と最小を入れ替えて、上向きと同じに計算する。
    """
    p_lines = []
    p_directions = []
    p_line = p_extreme = p_speed = p_isRising = None
    # 使える続きの、前の日と前の前の日。
    p_last = p_beforeLast = None
    for day in x_days:
        if day is None or p_last is None:
            p_line = p_isRising = p_beforeLast = None
        elif p_line is None:
            p_isRising = day.close >= p_last.close
            p_line = getFarSide(p_last, p_isRising)
            p_extreme = pickBest(
                p_isRising,
                getNearSide(p_last, p_isRising),
                getNearSide(day, p_isRising),
            )
            p_speed = x_step
        else:
            p_line += p_speed * (p_extreme - p_line)
            # 線は、前の2日の安値（下向きなら高値）を越えて近づけない。
            p_line = pickBest(
                not p_isRising,
                p_line,
                getFarSide(p_last, p_isRising),
                getFarSide(p_beforeLast, p_isRising),
            )
            if pickBest(p_isRising, p_line, getFarSide(day, p_isRising)) == p_line:
                p_isRising = not p_isRising
                p_line = p_extreme
                p_extreme = getNearSide(day, p_isRising)
                p_speed = x_step
            else:
                p_newExtreme = pickBest(
                    p_isRising, p_extreme, getNearSide(day, p_isRising)
                )
                if p_newExtreme != p_extreme:
                    p_extreme = p_newExtreme
                    p_speed = min(p_speed + x_step, x_max)
        p_beforeLast, p_last = p_last, day
        p_lines.append(p_line)
        p_directions.append(p_isRising)
    return tuple(p_lines), tuple(p_directions)


def getNearSide(x_day: Day, x_isRising: bool) -> Decimal:
    """向かっている側の値。上向きなら高値。"""
    return x_day.high if x_isRising else x_day.low


def getFarSide(x_day: Day, x_isRising: bool) -> Decimal:
    return x_day.low if x_isRising else x_day.high


def pickBest(x_isRising: bool, *x_values: Decimal) -> Decimal:
    """向かっている側に、最も進んだ値。"""
    return max(x_values) if x_isRising else min(x_values)


def findPeaks(x_values: Values, x_sideDays: int) -> tuple[int, ...]:
    """前後 x_sideDays 日を含む中で最高の日の番号。同じ値なら古い日。

    後の日がそろうまでは山としない。
    """
    p_peaks = []
    for index in range(x_sideDays, len(x_values) - x_sideDays):
        p_before = x_values[index - x_sideDays : index]
        p_after = x_values[index : index + x_sideDays + 1]
        if None in p_before or None in p_after:
            continue
        if max(p_before) < x_values[index] == max(p_after):
            p_peaks.append(index)
    return tuple(p_peaks)
