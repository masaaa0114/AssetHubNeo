"""006: 条件の判定（006-SPEC-09、006-SPEC-14）。"""

from datetime import date
from decimal import Decimal

import pytest

from assethub.timing import conditions
from tests import timing_builders as builders

MET = "当てはまる"
NOT_MET = "当てはまらない"
MISSING = "データ不足"


@pytest.fixture
def rules(tmp_path):
    return builders.buildTimingRules(tmp_path)


def getValues(x_finding):
    return {each.name: each.value for each in x_finding.values}


# S-302


@pytest.mark.parametrize(("x_long", "x_status"), [(99, MET), (100, NOT_MET)])
def test_006_AC_08_05_margin_ratio_below_one(rules, x_long, x_status):
    p_finding = conditions.judgeMargin(
        builders.LAST_DAY, builders.buildMargins(x_long, 100), False, rules
    )

    assert (p_finding.ruleId, p_finding.status) == ("S-302", x_status)
    assert getValues(p_finding)["制度信用倍率"] == Decimal(x_long) / 100
    assert getValues(p_finding)["信用残高の時点"] == builders.LAST_DAY


def test_006_AC_08_06_ratio_without_short_balance_is_not_computable(rules):
    p_finding = conditions.judgeMargin(
        builders.LAST_DAY, builders.buildMargins(100, 0), False, rules
    )

    assert p_finding.status == "計算できない"
    assert "売り残が0" in p_finding.reason
    assert "制度信用倍率" not in getValues(p_finding)


def test_006_SPEC_09_margin_balance_after_the_judge_date_is_not_used(rules):
    p_rows = [
        *builders.buildMargins(50, 100, date(2026, 12, 18)),
        *builders.buildMargins(300, 100, date(2026, 12, 25)),
    ]

    p_finding = conditions.judgeMargin(builders.LAST_DAY, p_rows, False, rules)

    assert p_finding.status == MET
    assert getValues(p_finding)["信用残高の時点"] == date(2026, 12, 18)


def test_006_SPEC_09_out_of_plan_margin_is_missing(rules):
    p_finding = conditions.judgeMargin(
        builders.LAST_DAY, builders.buildMargins(), True, rules
    )

    assert (p_finding.status, p_finding.reason) == (MISSING, "契約外")


@pytest.mark.parametrize("x_rows", [[], builders.buildMargins(None, 100)])
def test_006_SPEC_09_missing_margin_balance(rules, x_rows):
    p_finding = conditions.judgeMargin(builders.LAST_DAY, x_rows, False, rules)

    assert p_finding.status == MISSING
    assert p_finding.reason


def test_006_AC_13_02_lending_alert_has_no_source(rules):
    p_finding = conditions.judgeLending(rules)

    assert (p_finding.ruleId, p_finding.status) == ("S-302", MISSING)
    assert p_finding.reason == "取得元がない"


def buildHighs(x_judgeDate, x_highs, x_count=400):
    """x_highs は {日付: 高値}。ほかの日の高値は 102。"""
    p_bars = builders.buildBars([102] * x_count, x_last=x_judgeDate)
    return builders.bars.buildSeries(
        [
            builders.replace(
                bar, high=builders.toDecimal(x_highs.get(bar.tradeDate, 102))
            )
            for bar in p_bars
        ]
    )


@pytest.mark.parametrize(
    ("x_judgeDate", "x_highDate", "x_status"),
    [
        (date(2026, 12, 24), date(2026, 6, 24), MET),
        (date(2026, 12, 23), date(2026, 6, 24), NOT_MET),
        # 6か月後の同じ日がない月は月末（8月31日の6か月後は2月28日）。
        (date(2025, 2, 28), date(2024, 8, 30), MET),
        (date(2026, 2, 27), date(2025, 8, 29), NOT_MET),
        (date(2026, 3, 2), date(2025, 8, 29), MET),
    ],
)
def test_006_AC_12_04_six_months_from_the_high(
    rules, x_judgeDate, x_highDate, x_status
):
    p_series = buildHighs(x_judgeDate, {x_highDate: 200})

    p_finding = conditions.judgeHighPassed(p_series, rules)

    assert p_finding.status == x_status
    p_values = getValues(p_finding)
    assert (p_values["直近1年の高値"], p_values["高値の日"]) == (200, x_highDate)


def test_006_SPEC_09_newest_day_of_the_same_high_is_used(rules):
    p_series = buildHighs(
        date(2026, 12, 24), {date(2026, 3, 2): 200, date(2026, 11, 2): 200}
    )

    p_finding = conditions.judgeHighPassed(p_series, rules)

    assert p_finding.status == NOT_MET
    assert getValues(p_finding)["高値の日"] == date(2026, 11, 2)


def test_006_SPEC_09_high_older_than_a_year_is_not_used(rules):
    p_judgeDate = date(2026, 12, 24)
    # 判定日の1年前の同じ日は入らず、その翌日から入る。
    p_highs = {date(2025, 12, 24): 300, date(2025, 12, 25): 200}

    p_finding = conditions.judgeHighPassed(buildHighs(p_judgeDate, p_highs), rules)

    assert getValues(p_finding)["直近1年の高値"] == 200


def test_006_SPEC_09_prices_shorter_than_a_year_are_missing(rules):
    p_finding = conditions.judgeHighPassed(builders.buildPrices(x_count=200), rules)

    assert p_finding.status == MISSING
    assert "1年分" in p_finding.reason


def test_006_SPEC_09_day_without_a_high_in_the_year_is_missing(rules):
    p_series = builders.buildPrices(x_highs={10: None})

    p_finding = conditions.judgeHighPassed(p_series, rules)

    assert p_finding.status == MISSING
    assert p_series.days[-11].date.isoformat() in p_finding.reason


def test_006_AC_27_02_condition_without_its_rule_is_not_judged(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, {"S-302": "未定"}, ("S-401",))

    p_high = conditions.judgeHighPassed(builders.buildPrices(), p_rules)

    assert (p_high.status, p_high.reason) == ("未定", "S-302 の値が未定")
    # 数値を使わない条件は止めない。
    assert conditions.judgeLending(p_rules).reason == "取得元がない"


# S-401、S-402、S-403、S-405


def test_006_AC_08_02_drop_just_below_five_percent_is_not_a_crash(rules):
    p_changes = {1: 1000, 2: 1000, 3: 1000, 4: 1000, 5: 1000, 6: 1000}

    p_series = builders.buildPrices({**p_changes, 0: 951}, x_count=7)
    assert conditions.judgeCrash(p_series, rules).status == NOT_MET

    p_series = builders.buildPrices({**p_changes, 0: 950}, x_count=7)
    p_finding = conditions.judgeCrash(p_series, rules)
    assert (p_finding.ruleId, p_finding.status) == ("S-401", MET)
    assert getValues(p_finding) == {
        "急落の日": builders.LAST_DAY,
        "前の日からの下落": Decimal("0.05"),
    }


@pytest.mark.parametrize(("x_close", "x_status"), [("901", NOT_MET), ("900", MET)])
def test_006_SPEC_09_three_day_drop_of_ten_percent(rules, x_close, x_status):
    p_changes = {3: 1000, 2: 965, 1: 930, 0: x_close, 4: 1000, 5: 1000, 6: 1000}

    p_series = builders.buildPrices(p_changes, x_count=7)
    p_finding = conditions.judgeCrash(p_series, rules)

    assert p_finding.status == x_status
    if x_status == MET:
        assert getValues(p_finding)["3日前からの下落"] == Decimal("0.1")


@pytest.mark.parametrize(("x_back", "x_status"), [(3, MET), (4, NOT_MET)])
def test_006_SPEC_09_three_days_after_the_crash(rules, x_back, x_status):
    # 102 から 96 へ1日で −5.9%。3日で見ると −10% に届かない。
    p_changes = {back: 96 for back in range(x_back + 1)}

    p_finding = conditions.judgeCrash(builders.buildPrices(p_changes), rules)

    assert p_finding.status == x_status


def test_006_AC_08_07_split_day_is_not_a_crash(rules):
    p_bars = builders.buildBars([1000] * 10 + [500] * 2, x_factors={10: "0.5"})

    p_finding = conditions.judgeCrash(builders.bars.buildSeries(p_bars), rules)

    assert p_finding.status == NOT_MET


def test_006_SPEC_09_crash_with_too_few_days_is_missing(rules):
    p_finding = conditions.judgeCrash(builders.buildPrices(x_count=6), rules)

    assert p_finding.status == MISSING
    assert p_finding.reason == "日数が足りない（要る日数7日、ある日数6日）"

    # 足りなくても、急落の日が見つかれば当てはまる。
    p_series = builders.buildPrices({0: 50}, x_count=6)
    assert conditions.judgeCrash(p_series, rules).status == MET


def judgeWalk(x_rules, x_changes, **x_columns):
    p_series = builders.buildPrices(x_changes)
    p_indicators = builders.buildIndicators(p_series, **x_columns)
    return conditions.judgeBandWalk(p_series, p_indicators, x_rules)


def test_006_AC_08_03_three_of_five_days_on_the_lower_band(rules):
    # −2σ は 90。ちょうど 90 も「以下」に入る。
    p_two = judgeWalk(rules, {1: 90, 4: 90})
    p_three = judgeWalk(rules, {1: 90, 3: 85, 4: 90})
    p_outside = judgeWalk(rules, {1: 90, 3: 85, 5: 90})

    assert (p_two.status, getValues(p_two)["−2σ以下の日"]) == (NOT_MET, 2)
    assert (p_three.status, getValues(p_three)["−2σ以下の日"]) == (MET, 3)
    assert p_outside.status == NOT_MET
    assert p_three.ruleId == "S-402"
    assert getValues(p_three)["−2σ"] == 90


def test_006_SPEC_09_band_walk_without_the_band_is_missing(rules):
    p_finding = judgeWalk(rules, {}, sigma={4: None})

    assert p_finding.status == MISSING


@pytest.mark.parametrize(("x_back", "x_status"), [(25, MET), (26, NOT_MET)])
def test_006_AC_08_04_dead_cross_25_days_ago(rules, x_back, x_status):
    p_series = builders.buildPrices()
    p_shorts = {back: 80 for back in range(x_back + 1)}

    p_finding = conditions.judgeLongCross(
        p_series, builders.buildIndicators(p_series, short=p_shorts), rules
    )

    assert (p_finding.ruleId, p_finding.status) == ("S-403", x_status)
    if x_status == MET:
        p_date = p_series.days[-1 - x_back].date
        assert getValues(p_finding)["交差した日"] == p_date


@pytest.mark.parametrize(
    ("x_shorts", "x_status"),
    [
        # 判定日は上に戻っている。
        ({3: 80, 2: 80, 1: 80}, NOT_MET),
        ({3: 80, 2: 80, 1: 80, 0: 90}, NOT_MET),
        # 前の日に等しければ「以上」。
        ({1: 90, 0: 89}, MET),
    ],
)
def test_006_SPEC_09_dead_cross_continues_on_the_judge_date(rules, x_shorts, x_status):
    p_series = builders.buildPrices()
    p_indicators = builders.buildIndicators(p_series, short=x_shorts)

    p_finding = conditions.judgeLongCross(p_series, p_indicators, rules)

    assert p_finding.status == x_status


def test_006_SPEC_09_cross_with_short_history_is_missing(rules):
    p_series = builders.buildPrices(x_count=80)
    p_below = {back: 80 for back in range(80)}

    p_finding = conditions.judgeLongCross(
        p_series, builders.buildIndicators(p_series, short=p_below), rules
    )

    # ある日数の中で交差が見つからないだけで、なかったとは言えない。
    assert p_finding.status == MISSING
    assert p_finding.reason == (
        "長期線（75日）：日数が足りない（要る日数101日、ある日数80日）"
    )

    # 判定日に下回っていなければ、日数に関係なく当てはまらない。
    p_above = builders.buildIndicators(p_series)
    p_finding = conditions.judgeLongCross(p_series, p_above, rules)
    assert p_finding.status == NOT_MET


@pytest.mark.parametrize(
    ("x_close", "x_shorts", "x_status"),
    [
        (99, {1: 95, 0: 95}, MET),
        (100, {1: 95, 0: 95}, NOT_MET),
        (99, {}, NOT_MET),
    ],
)
def test_006_SPEC_09_below_the_middle_line_and_its_dead_cross(
    rules, x_close, x_shorts, x_status
):
    p_series = builders.buildPrices({0: x_close})
    p_indicators = builders.buildIndicators(p_series, short=x_shorts)

    p_finding = conditions.judgeMiddleCross(p_series, p_indicators, rules)

    assert (p_finding.ruleId, p_finding.status) == ("S-405", x_status)
    assert getValues(p_finding)["25日線"] == 100


def test_006_AC_28_01_undecided_band_walk_is_not_judged(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, {"band_walk": "未定"})

    p_finding = judgeWalk(p_rules, {1: 80, 2: 80, 3: 80})

    assert (p_finding.status, p_finding.reason) == (
        "未定",
        "timing.band_walk の値が未定",
    )
