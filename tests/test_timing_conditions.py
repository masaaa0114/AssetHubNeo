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
