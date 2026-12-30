"""006: 株価のそろえ方と、指標の計算（006-SPEC-07、006-SPEC-08）。"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from assethub.timing import bars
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


def test_006_SPEC_08_later_prices_do_not_change_the_series_of_an_older_date():
    p_bars = builders.buildBars([100, 90, 80])

    p_series = bars.buildSeries(p_bars, p_bars[1].tradeDate)

    assert p_series == bars.buildSeries(p_bars[:2])
