"""006: テクニカル指標の計算。"""

from decimal import Decimal

from assethub.evaluate import figures
from assethub.timing import technical


def toNumbers(*x_values):
    return [Decimal(str(value)) for value in x_values]


def test_006_SPEC_06_moving_average_has_no_value_until_the_days_are_filled():
    p_result = technical.movingAverage(toNumbers(1, 2, 3, 7), 3)

    assert p_result == [None, None, Decimal(2), Decimal(4)]


def test_006_SPEC_06_deviation_is_the_population_one():
    with figures.exactContext():
        p_result = technical.deviation(toNumbers(2, 4, 4, 4, 5, 5, 7, 9), 8)

    assert p_result[-1] == 2
    assert p_result[:-1] == [None] * 7


def test_006_SPEC_06_exponential_average_starts_from_the_simple_average():
    p_values = [None, *toNumbers(1, 2, 3, 6)]

    p_result = technical.exponentialAverage(p_values, 3)

    # 2 + (6 − 2) × 2/4 = 4。
    assert p_result == [None, None, None, Decimal(2), Decimal(4)]
    assert technical.exponentialAverage(toNumbers(1, 2), 3) == [None, None]


def test_006_SPEC_06_relative_strength_follows_the_smoothing():
    p_result = technical.relativeStrength(toNumbers(10, 12, 11, 11, 13), 2)

    # 上げ幅の平均 1、0.5、1.25。下げ幅の平均 0.5、0.25、0.125。
    assert p_result[:2] == [None, None]
    assert [round(each, 2) for each in p_result[2:]] == toNumbers(66.67, 66.67, 90.91)


def test_006_SPEC_06_relative_strength_is_50_without_any_move():
    assert technical.relativeStrength(toNumbers(5, 5, 5), 2)[-1] == 50
    assert technical.relativeStrength(toNumbers(5, 5), 2) == [None, None]


def test_006_SPEC_06_trend_signal_is_the_gap_of_two_averages():
    p_macd, p_signal = technical.trendSignal(toNumbers(*range(1, 11)), 2, 4, 3)

    # 一定の傾きでは、2日と4日の平均の差は1で変わらない。
    assert p_macd[2] is None
    assert p_macd[3:] == [1] * 7
    assert p_signal[4] is None
    assert p_signal[5:] == [1] * 5


def test_006_SPEC_06_parabolic_turns_when_the_price_crosses_it():
    p_up = list(range(10, 20))
    p_highs = toNumbers(*p_up, 14, 10, 6)
    p_lows = [high - 1 for high in p_highs]

    p_result = technical.parabolic(
        p_highs, p_lows, p_highs, Decimal("0.02"), Decimal("0.2")
    )

    assert p_result[0] is None
    assert all(isUp for _value, isUp in p_result[1:10])
    assert not p_result[-1][1]
    # 下向きの間は、値が高値より上にある。
    assert p_result[-1][0] > p_highs[-1]


def test_006_SPEC_06_parabolic_needs_two_days():
    assert technical.parabolic(*[toNumbers(1)] * 3, 0, 0) == [None]


def test_006_SPEC_06_cloud_uses_the_values_before_the_shift():
    p_highs = toNumbers(4, 6, 8, 10, 100, 100)
    p_lows = toNumbers(2, 4, 6, 8, 100, 100)

    # 先行が3日なので、最後の2日の値は使わない。
    p_result = technical.cloud(p_highs, p_lows, 2, 3, 4)

    # 転換線 (10+4)…の代わりに、4日目までの2日・3日・4日の中値。
    p_conversion, p_base, p_span = Decimal(8), Decimal(7), Decimal(6)
    assert p_highs[2:4] == toNumbers(8, 10)
    assert p_result == (p_span, (p_conversion + p_base) / 2)
    assert technical.cloud(p_highs[:5], p_lows[:5], 2, 3, 4) is None


def test_006_SPEC_06_parabolic_starts_with_the_side_of_the_second_close():
    p_highs, p_lows = toNumbers(10, 9), toNumbers(5, 4)

    def start(*x_closes):
        p_closes = toNumbers(*x_closes)
        return technical.parabolic(p_highs, p_lows, p_closes, Decimal(0), Decimal(0))

    assert start(6, 6)[1] == (5, True)
    assert start(6, 5)[1] == (10, False)


def test_006_SPEC_06_peaks_need_the_days_after_them():
    p_values = toNumbers(1, 2, 5, 2, 1, 2, 6)

    assert technical.findPeaks(p_values, 2) == [2]
    assert technical.findPeaks(p_values[:4], 2) == []


def test_006_SPEC_06_the_oldest_of_the_same_values_is_the_peak():
    p_values = [None, *toNumbers(1, 5, 5, 1, 1)]

    assert technical.findPeaks(p_values, 2) == []
    assert technical.findPeaks([Decimal(1), *p_values[1:]], 2) == [2]
