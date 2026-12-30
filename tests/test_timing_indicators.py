"""006: 株価のそろえ方と、指標の計算（006-SPEC-07、006-SPEC-08）。"""

import statistics
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from assethub.timing import bars, indicators
from tests import timing_builders as builders


def listCloses(x_series):
    return [day.close for day in x_series.days]


def test_006_AC_07_01_judge_date_is_the_latest_day_with_a_close():
    p_series = bars.buildSeries(builders.buildBars([100, 101, 102]))

    assert p_series.judgeDate == builders.LAST_DAY
    assert p_series.close == Decimal(102)
    assert len(p_series.days) == 3


def test_006_AC_07_03_latest_day_without_a_close_is_not_the_judge_date():
    p_bars = builders.buildBars([100, 101, None])
    # 始値だけがある日も、終値がなければ判定日にしない。
    p_bars[-1] = replace(p_bars[-1], open=Decimal(5))

    p_series = bars.buildSeries(p_bars)

    assert p_series.judgeDate == date(2026, 12, 23)
    assert listCloses(p_series) == [Decimal(100), Decimal(101)]


def test_006_SPEC_07_no_close_at_all_has_no_series():
    assert bars.buildSeries([]) is None
    assert bars.buildSeries(builders.buildBars([None, None])) is None


@pytest.mark.parametrize(("x_days", "x_isStale"), [(1, False), (7, False), (8, True)])
def test_006_AC_07_02_price_older_than_seven_days_is_stale(x_days, x_isStale):
    p_today = builders.LAST_DAY + timedelta(days=x_days)

    assert bars.isStale(builders.LAST_DAY, p_today, 7) is x_isStale


def test_006_AC_08_07_prices_before_splits_are_in_the_unit_of_the_judge_date():
    # 2番目の日に 1:2、4番目の日に 1:5 の分割。
    p_bars = builders.buildBars(
        [2000, 1000, 1010, 202, 200], x_width=10, x_factors={1: "0.5", 3: "0.2"}
    )

    p_series = bars.buildSeries(p_bars)

    assert listCloses(p_series) == [200, 200, 202, 202, 200]
    assert p_series.days[0].high == Decimal(201)
    assert p_series.days[0].low == Decimal(199)
    assert p_series.days[0].open == Decimal(200)


def test_006_SPEC_08_split_after_the_judge_date_is_not_used():
    p_bars = builders.buildBars([100, 100, None], x_factors={2: "0.5"})

    assert listCloses(bars.buildSeries(p_bars)) == [100, 100]


def test_006_SPEC_08_day_without_trades_is_not_counted_but_its_split_is_used():
    p_bars = builders.buildBars([200, None, 100], x_factors={1: "0.5"})

    p_series = bars.buildSeries(p_bars)

    assert listCloses(p_series) == [100, 100]


def test_006_SPEC_08_values_before_an_unknown_factor_are_missing():
    p_bars = builders.buildBars([100, 100, 100])
    p_bars[1] = replace(p_bars[1], adjFactor=None)

    p_series = bars.buildSeries(p_bars)

    # 日は数えるが、そろえられない値は出さない。
    assert listCloses(p_series) == [None, 100, 100]
    assert p_series.days[0].high is None


def test_006_SPEC_08_day_with_only_a_part_of_the_values_is_kept():
    p_bars = builders.buildBars([100, 100, 100])
    p_bars[1] = replace(p_bars[1], high=None, low=None)

    p_series = bars.buildSeries(p_bars)

    assert p_series.days[1].high is None
    assert p_series.days[1].close == Decimal(100)


def test_006_SPEC_08_later_prices_do_not_change_the_earlier_values(tmp_path):
    p_bars = builders.buildBars(buildWave(130), x_width=3)

    p_before = calculate(tmp_path / "a", p_bars[:120])
    p_after = calculate(tmp_path / "b", p_bars)

    for name in builders.NEUTRAL_COLUMNS:
        p_values = getattr(p_after, name).values
        assert getattr(p_before, name).values == p_values[:120], name


SMALL = {
    "moving_average": "{short: 2, middle: 3, long: 4}",
    "bollinger": "{days: 4}",
    "rsi": "{days: 3}",
    "macd": "{fast: 2, slow: 3, signal: 2}",
    "ichimoku": "{conversion: 1, base: 2, span: 3}",
    "parabolic": "{step: 0.1, max: 0.2}",
    "peak": "{side_days: 2}",
}


def calculate(x_dir, x_bars, x_changes=None):
    p_rules = builders.buildTimingRules(x_dir, x_changes)
    return indicators.calculate(bars.buildSeries(x_bars), p_rules)


def roundAll(x_column):
    return [None if v is None else round(v, 4) for v in x_column.values]


def toDecimals(*x_values):
    return [builders.toDecimal(value) for value in x_values]


def buildWave(x_count):
    """上下しながら動く終値。"""
    return [1000 + (day * 37) % 101 - (day * 13) % 47 + day for day in range(x_count)]


def test_006_AC_08_01_moving_averages_match_the_hand_calculation(tmp_path):
    p_result = calculate(tmp_path, builders.buildBars([1, 2, 3, 4, 10]), SMALL)

    assert roundAll(p_result.short) == toDecimals(None, 1.5, 2.5, 3.5, 7)
    assert roundAll(p_result.middle) == toDecimals(None, None, 2, 3, 5.6667)
    assert roundAll(p_result.long) == toDecimals(None, None, None, 2.5, 4.75)


def test_006_AC_08_01_bollinger_band_matches_the_hand_calculation(tmp_path):
    p_result = calculate(tmp_path, builders.buildBars([2, 6, 2, 6]), SMALL)

    # 平均4、差は全部2なので、標準偏差（4で割る）は2。
    assert roundAll(p_result.center) == toDecimals(None, None, None, 4)
    assert roundAll(p_result.sigma) == toDecimals(None, None, None, 2)


def test_006_AC_08_01_rsi_matches_the_hand_calculation(tmp_path):
    p_result = calculate(tmp_path, builders.buildBars([10, 11, 12, 11, 13]), SMALL)

    # 4日目は 値上がり2/3、値下がり1/3。5日目は (2/3×2+2)÷3＝10/9 と 2/9。
    p_expected = toDecimals(None, None, None, 66.6667, 83.3333)
    assert roundAll(p_result.rsi) == p_expected


@pytest.mark.parametrize(
    ("x_closes", "x_rsi"), [([1, 2, 3, 4], 100), ([4, 3, 2, 1], 0), ([5] * 4, 50)]
)
def test_006_SPEC_08_rsi_without_losses(tmp_path, x_closes, x_rsi):
    p_result = calculate(tmp_path, builders.buildBars(x_closes), SMALL)

    assert p_result.rsi.values[-1] == x_rsi


def test_006_AC_08_01_macd_matches_the_hand_calculation(tmp_path):
    p_result = calculate(tmp_path, builders.buildBars([1, 2, 3, 5, 4]), SMALL)

    assert roundAll(p_result.macd) == toDecimals(None, None, 0.5, 0.6667, 0.3056)
    assert roundAll(p_result.signal) == toDecimals(None, None, None, 0.5833, 0.3981)


def test_006_AC_08_01_long_series_matches_another_calculation(tmp_path):
    p_closes = buildWave(130)

    p_result = calculate(tmp_path, builders.buildBars(p_closes))

    def ema(x_values, x_days):
        p_value = statistics.fmean(x_values[:x_days])
        p_all = [p_value]
        for value in x_values[x_days:]:
            p_value = value * 2 / (x_days + 1) + p_value * (1 - 2 / (x_days + 1))
            p_all.append(p_value)
        return p_all

    p_fast = ema(p_closes, 12)[14:]
    p_macd = [fast - slow for fast, slow in zip(p_fast, ema(p_closes, 26), strict=True)]
    p_gain = p_loss = 0
    for day in range(1, 130):
        p_move = p_closes[day] - p_closes[day - 1]
        p_days = min(day, 14)
        p_gain += (max(p_move, 0) - p_gain) / p_days
        p_loss += (max(-p_move, 0) - p_loss) / p_days
    p_last = {
        "short": statistics.fmean(p_closes[-5:]),
        "middle": statistics.fmean(p_closes[-25:]),
        "long": statistics.fmean(p_closes[-75:]),
        "center": statistics.fmean(p_closes[-25:]),
        "sigma": statistics.pstdev(p_closes[-25:]),
        "rsi": 100 * p_gain / (p_gain + p_loss),
        "macd": p_macd[-1],
        "signal": ema(p_macd, 9)[-1],
    }
    for name, value in p_last.items():
        p_column = getattr(p_result, name)
        assert len(p_column.values) == 130
        assert float(p_column.values[-1]) == pytest.approx(value, rel=1e-9), name


def test_006_SPEC_08_short_series_tells_the_needed_and_existing_days(tmp_path):
    p_result = calculate(tmp_path, builders.buildBars(buildWave(74)))

    assert p_result.long.values[-1] is None
    assert p_result.long.explain(73) == ("日数が足りない（要る日数75日、ある日数74日）")
    assert p_result.middle.values[-1] is not None
    assert p_result.middle.explain(73) is None
    assert p_result.rsi.explain(13) == "日数が足りない（要る日数15日、ある日数14日）"
    assert p_result.signal.explain(32) == (
        "日数が足りない（要る日数34日、ある日数33日）"
    )


def test_006_SPEC_08_day_without_a_close_stops_the_indicators_that_use_it(tmp_path):
    p_bars = builders.buildBars([1, 2, 3, 4, 5, 6, 7, 8], x_width=0.5)
    p_bars[3] = replace(p_bars[3], close=None)

    p_result = calculate(tmp_path, p_bars, SMALL)

    p_long = toDecimals(None, None, None, None, None, None, None, 6.5)
    assert roundAll(p_result.long) == p_long
    assert p_result.long.explain(6) == (
        "値がない日がある（要る日数4日、続けてある日数3日）"
    )
    # 前の日の値を使い続ける指標は、値がない日の次から計算し直す。
    assert [value is None for value in p_result.rsi.values] == [True] * 7 + [False]
    assert p_result.rsi.startDate == p_bars[4].tradeDate


def test_006_SPEC_22_indicator_without_a_usable_rule_is_not_calculated(tmp_path):
    p_changes = {"rsi": None, "macd": "未定"}

    p_result = calculate(tmp_path, builders.buildBars(buildWave(80)), p_changes)

    assert p_result.rsi is None
    assert p_result.macd is None
    assert p_result.signal is None
    assert p_result.long.values[-1] is not None


def test_006_AC_08_01_cloud_matches_the_hand_calculation(tmp_path):
    p_bars = builders.buildBars([10, 12, 14, 20], x_width=1)

    p_result = calculate(tmp_path, p_bars, SMALL)

    # 3日目は 転換線14、基準線 (15+11)÷2＝13、先行スパンA 13.5、B (15+9)÷2＝12。
    # 基準線の日数（2日）の分、計算した日を1日目として2日目に置く。
    assert roundAll(p_result.cloudTop) == toDecimals(None, None, None, 13.5)
    assert roundAll(p_result.cloudBottom) == toDecimals(None, None, None, 12)


def test_006_AC_08_01_cloud_is_placed_25_days_later(tmp_path):
    p_closes = buildWave(100)

    p_result = calculate(tmp_path, builders.buildBars(p_closes, x_width=3))

    def middle(x_days):
        p_window = p_closes[: 100 - 25][-x_days:]
        return (max(p_window) + min(p_window)) / 2

    p_spans = ((middle(9) + middle(26)) / 2, middle(52))
    assert float(p_result.cloudTop.values[-1]) == max(p_spans)
    assert float(p_result.cloudBottom.values[-1]) == min(p_spans)


def test_006_AC_16_02_short_series_has_no_cloud_but_has_the_average(tmp_path):
    p_result = calculate(tmp_path, builders.buildBars(buildWave(76), x_width=1))

    assert p_result.cloudTop.explain(75) == (
        "日数が足りない（要る日数77日、ある日数76日）"
    )
    assert p_result.middle.values[-1] is not None


def buildDays(*x_prices):
    """(高値, 安値, 終値) の並びから四本値。"""
    p_bars = builders.buildBars([close for _, _, close in x_prices])
    return [
        replace(bar, high=builders.toDecimal(high), low=builders.toDecimal(low))
        for bar, (high, low, _) in zip(p_bars, x_prices, strict=True)
    ]


def test_006_AC_08_01_parabolic_matches_the_hand_calculation(tmp_path):
    p_bars = buildDays(
        (10, 8, 9), (12, 9, 11), (14, 10, 13), (13, 11, 12), (12, 9.5, 10), (11, 9, 9)
    )

    p_result = calculate(tmp_path, p_bars, SMALL)

    # 3日目は 8+0.1×4＝8.4 だが、前の2日の安値 8 より上には置かない。
    # 5日目は安値が 10 に届いたので、それまでの最高値 14 に移って下向きになる。
    assert roundAll(p_result.sar) == toDecimals(None, 8, 8, 9, 14, 13.55)
    assert p_result.isRising.values == (None, True, True, True, False, False)


def test_006_AC_08_01_parabolic_turns_up_like_the_mirror_image(tmp_path):
    p_prices = [(10, 8, 9), (12, 9, 11), (14, 10, 13), (13, 11, 12), (12, 9.5, 10)]
    p_mirror = [(20 - low, 20 - high, 20 - close) for high, low, close in p_prices]

    p_result = calculate(tmp_path, buildDays(*p_mirror), SMALL)

    assert roundAll(p_result.sar) == toDecimals(None, 12, 12, 11, 6)
    assert p_result.isRising.values == (None, False, False, False, True)


def test_006_SPEC_08_parabolic_starts_again_after_a_missing_value(tmp_path):
    p_bars = builders.buildBars([1, 2, 3, 4, 5], x_width=0.5)
    p_bars[2] = replace(p_bars[2], low=None)

    p_result = calculate(tmp_path, p_bars, SMALL)

    assert p_result.isRising.values == (None, True, None, None, True)
    assert p_result.sar.startDate == p_bars[3].tradeDate


@pytest.mark.parametrize(
    ("x_closes", "x_peaks"),
    [
        ([1, 2, 5, 3, 4], (2,)),
        # 後の2日がそろうまで山としない。
        ([1, 2, 5, 3], ()),
        ([2, 5, 3, 4], ()),
        # 同じ値なら古い日。
        ([1, 2, 5, 5, 4, 3], (2,)),
        ([1, 5, 2, 5, 4, 3], ()),
        ([1, 2, 5, None, 4, 3], ()),
    ],
)
def test_006_SPEC_08_peak_needs_the_days_on_both_sides(tmp_path, x_closes, x_peaks):
    p_values = tuple(builders.toDecimal(close) for close in x_closes)

    assert indicators.findPeaks(p_values, 2) == x_peaks


def test_006_SPEC_08_peaks_of_the_closes_and_the_rsi(tmp_path):
    p_closes = [10, 9, 10, 9, 10, 11, 14, 11, 10, 9]

    p_result = calculate(tmp_path, builders.buildBars(p_closes), SMALL)

    assert p_result.closePeaks == (6,)
    assert p_result.rsiPeaks == (6,)
