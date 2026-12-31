"""テクニカル指標の計算（006-SPEC-06）。

どの関数も、日の古い順の値の並びを受け取り、同じ長さの並びを返す。
日数が足りない日は None。計算は figures.exactContext の中で呼ぶ。
浮動小数点数は使わない。
"""

import itertools
from collections.abc import Sequence
from decimal import Decimal

Values = Sequence[Decimal | None]


def movingAverage(x_values: Sequence[Decimal], x_days: int) -> list[Decimal | None]:
    """単純移動平均。"""
    p_result = []
    p_sum = Decimal(0)
    for index, value in enumerate(x_values):
        p_sum += value
        if index >= x_days:
            p_sum -= x_values[index - x_days]
        p_result.append(p_sum / x_days if index >= x_days - 1 else None)
    return p_result


def deviation(x_values: Sequence[Decimal], x_days: int) -> list[Decimal | None]:
    """標準偏差（母集団）。ボリンジャーバンドの1σ。"""
    p_result = []
    for index in range(len(x_values)):
        if index < x_days - 1:
            p_result.append(None)
            continue
        p_window = x_values[index - x_days + 1 : index + 1]
        p_mean = sum(p_window) / x_days
        p_variance = sum((value - p_mean) ** 2 for value in p_window) / x_days
        p_result.append(p_variance.sqrt())
    return p_result


def exponentialAverage(x_values: Values, x_days: int) -> list[Decimal | None]:
    """指数移動平均。最初の値は、値のある最初の x_days 日の単純平均。"""
    p_start = next(
        (index for index, value in enumerate(x_values) if value is not None),
        len(x_values),
    )
    p_first = p_start + x_days - 1
    p_result = [None] * min(p_first, len(x_values))
    if p_first >= len(x_values):
        return p_result
    p_average = sum(x_values[p_start : p_first + 1]) / x_days
    p_result.append(p_average)
    p_weight = Decimal(2) / (x_days + 1)
    for value in x_values[p_first + 1 :]:
        p_average += (value - p_average) * p_weight
        p_result.append(p_average)
    return p_result


def relativeStrength(x_values: Sequence[Decimal], x_days: int) -> list[Decimal | None]:
    """RSI（0〜100）。ワイルダーのならし方。値動きがなければ50。"""
    p_result = [None] * min(x_days, len(x_values))
    if len(x_values) <= x_days:
        return p_result
    p_changes = [b - a for a, b in itertools.pairwise(x_values)]
    p_rise = sum(max(change, Decimal(0)) for change in p_changes[:x_days]) / x_days
    p_fall = sum(max(-change, Decimal(0)) for change in p_changes[:x_days]) / x_days
    p_result.append(toStrength(p_rise, p_fall))
    for change in p_changes[x_days:]:
        p_rise = (p_rise * (x_days - 1) + max(change, Decimal(0))) / x_days
        p_fall = (p_fall * (x_days - 1) + max(-change, Decimal(0))) / x_days
        p_result.append(toStrength(p_rise, p_fall))
    return p_result


def toStrength(x_rise: Decimal, x_fall: Decimal) -> Decimal:
    p_total = x_rise + x_fall
    return x_rise / p_total * 100 if p_total else Decimal(50)


def trendSignal(
    x_values: Sequence[Decimal], x_short: int, x_long: int, x_signal: int
) -> tuple[list[Decimal | None], list[Decimal | None]]:
    """(MACD, シグナル)。"""
    p_macd = [
        None if short is None or long is None else short - long
        for short, long in zip(
            exponentialAverage(x_values, x_short),
            exponentialAverage(x_values, x_long),
            strict=True,
        )
    ]
    return p_macd, exponentialAverage(p_macd, x_signal)


def parabolic(
    x_highs: Sequence[Decimal],
    x_lows: Sequence[Decimal],
    x_closes: Sequence[Decimal],
    x_step: Decimal,
    x_max: Decimal,
) -> list[tuple[Decimal, bool] | None]:
    """パラボリック SAR。日ごとの (値, 上向きか)。最初の日は None。

    初めの向きは、2日目の終値が1日目以上なら上向き。
    """
    if len(x_highs) < 2:
        return [None] * len(x_highs)
    p_isUp = x_closes[1] >= x_closes[0]
    p_sar = x_lows[0] if p_isUp else x_highs[0]
    p_extreme = max(x_highs[:2]) if p_isUp else min(x_lows[:2])
    p_factor = x_step
    p_result = [None, (p_sar, p_isUp)]
    for index in range(2, len(x_highs)):
        p_sar += p_factor * (p_extreme - p_sar)
        p_high, p_low = x_highs[index], x_lows[index]
        # 前の2日の安値（下向きなら高値）より内側には入れない。
        if p_isUp:
            p_sar = min(p_sar, x_lows[index - 1], x_lows[index - 2])
            p_isTurned = p_low <= p_sar
            p_isNew = p_high > p_extreme
        else:
            p_sar = max(p_sar, x_highs[index - 1], x_highs[index - 2])
            p_isTurned = p_high >= p_sar
            p_isNew = p_low < p_extreme
        if p_isTurned:
            p_isUp = not p_isUp
            p_sar = p_extreme
            p_extreme = p_high if p_isUp else p_low
            p_factor = x_step
        elif p_isNew:
            p_extreme = p_high if p_isUp else p_low
            p_factor = min(p_factor + x_step, x_max)
        p_result.append((p_sar, p_isUp))
    return p_result


def cloud(
    x_highs: Sequence[Decimal],
    x_lows: Sequence[Decimal],
    x_conversion: int,
    x_base: int,
    x_span: int,
) -> tuple[Decimal, Decimal] | None:
    """最後の日の一目均衡表の雲の (下限, 上限)。

    先行スパンは当日を1日目と数えて x_base 日先に書くので、
    x_base − 1 日前までの値で決まる。
    """
    p_end = len(x_highs) - (x_base - 1)
    if p_end < max(x_conversion, x_base, x_span):
        return None

    def middle(x_days):
        p_highest = max(x_highs[p_end - x_days : p_end])
        return (p_highest + min(x_lows[p_end - x_days : p_end])) / 2

    p_spans = ((middle(x_conversion) + middle(x_base)) / 2, middle(x_span))
    return min(p_spans), max(p_spans)


def findPeaks(x_values: Values, x_days: int) -> list[int]:
    """山の日の番号。前後 x_days 日を含む中で最高の日。同じ値なら古い日。

    後ろの日数がそろうまでは山にしない。
    """
    p_found = []
    for index in range(x_days, len(x_values) - x_days):
        p_window = x_values[index - x_days : index + x_days + 1]
        if None in p_window:
            continue
        if max(p_window[:x_days]) < x_values[index] == max(p_window):
            p_found.append(index)
    return p_found
