"""006: 買い時の区分（006-SPEC-10、006-SPEC-11、006-SPEC-23）。"""

import pytest

from assethub.timing import conditions, indicators, verdict
from tests import timing_builders as builders

AVOID_IDS = ["S-402", "S-403", "S-404", "S-405"]


@pytest.fixture
def rules(tmp_path):
    return builders.buildTimingRules(tmp_path)


def decide(x_rules, x_parts, x_margins=None, x_isOutOfPlan=False):
    """x_parts は (株価, 指標)。信用残高は、指定がなければ0.5倍。"""
    p_margins = builders.buildMargins() if x_margins is None else x_margins
    p_conditions = conditions.judgeAll(*x_parts, p_margins, x_isOutOfPlan, x_rules)
    return verdict.decide(p_conditions)


def listIds(x_verdict):
    return [each.ruleId for each in x_verdict.reasons]


def buildAvoid(x_ruleId):
    """x_ruleId の見送りの条件だけに当てはまる株価と指標。"""
    p_changes = {}
    p_columns = {}
    if x_ruleId == "S-402":
        # 判定日は戻っていて、25日線は割っていない。
        p_changes = {1: 90, 2: 90, 3: 90}
    elif x_ruleId == "S-403":
        # 25日線は、5日線より下にある。
        p_columns = {
            "short": builders.listLater(3, 85),
            "middle": builders.listLater(40, 80),
        }
    elif x_ruleId == "S-404":
        p_changes = {30: 110, 20: 104, 10: 120, 0: 103}
        p_columns = {"rsi": {30: 70, 10: 60}, "x_closePeaks": (30, 10)}
    else:
        p_changes = {1: 99, 0: 99}
        p_columns = {"short": builders.listLater(1, 95)}
    p_series = builders.buildPrices(p_changes)
    return p_series, builders.buildIndicators(p_series, **p_columns)


@pytest.mark.parametrize(
    "x_ruleId",
    [
        pytest.param("S-402", id="006_AC_09_01"),
        pytest.param("S-403", id="006_AC_09_02"),
        pytest.param("S-404", id="006_AC_09_03"),
        pytest.param("S-405", id="006_AC_09_04"),
    ],
)
def test_006_AC_09_01_to_04_one_avoid_condition_is_enough(rules, x_ruleId):
    p_verdict = decide(rules, buildAvoid(x_ruleId))

    # S-402 は急落の後にも当たるが、見送りが先。
    assert (p_verdict.kind, listIds(p_verdict)) == ("見送り", [x_ruleId])
    assert p_verdict.reasons[0].values


def test_006_AC_09_05_avoid_wins_over_the_buying_conditions(rules):
    p_parts = builders.buildCrossSeries(
        x_closes={0: 99}, short=builders.listLater(1, 95)
    )
    assert conditions.judgeCross(*p_parts, rules).status == "当てはまる"

    p_verdict = decide(rules, p_parts)

    assert (p_verdict.kind, listIds(p_verdict)) == ("見送り", ["S-405"])


def test_006_AC_09_06_avoid_is_decided_even_if_another_is_missing(rules):
    p_series = builders.buildPrices({0: 90, 1: 90, 2: 90}, x_count=70)

    p_verdict = decide(rules, (p_series, builders.buildIndicators(p_series)))

    assert (p_verdict.kind, listIds(p_verdict)) == ("見送り", ["S-402"])


def test_006_AC_10_01_all_avoid_conditions_are_known(rules):
    p_series = builders.buildPrices()

    p_verdict = decide(rules, (p_series, builders.buildIndicators(p_series)))

    assert p_verdict.kind == "待つ"


def test_006_AC_10_02_seventy_four_days_cannot_be_judged(rules):
    p_closes = [100 + day % 3 for day in range(74)]
    p_series = builders.bars.buildSeries(builders.buildBars(p_closes, x_width=1))
    p_parts = (p_series, indicators.calculate(p_series, rules))

    p_verdict = decide(rules, p_parts)

    assert p_verdict.kind == "判定できない"
    assert "S-403" in listIds(p_verdict)
    p_reasons = {each.ruleId: each.reason for each in p_verdict.reasons}
    assert "長期線（75日）：日数が足りない" in p_reasons["S-403"]


def test_006_AC_11_01_day_after_a_crash_waits(rules):
    p_series = builders.buildPrices({1: 96, 0: 96})

    p_verdict = decide(rules, (p_series, builders.buildIndicators(p_series)))

    assert (p_verdict.kind, listIds(p_verdict)) == ("待つ", ["S-401"])


@pytest.mark.parametrize(("x_back", "x_kind"), [(3, "待つ"), (4, "買い時")])
def test_006_AC_11_02_crash_stops_the_buying_for_three_days(rules, x_back, x_kind):
    p_parts = builders.buildCrossSeries(x_closes=builders.listLater(x_back, 96))

    assert decide(rules, p_parts).kind == x_kind


def test_006_AC_11_03_avoid_wins_over_the_crash(rules):
    p_series = builders.buildPrices({4: 90, 3: 90, 2: 90, 1: 84, 0: 84})

    p_verdict = decide(rules, (p_series, builders.buildIndicators(p_series)))

    assert (p_verdict.kind, listIds(p_verdict)) == ("見送り", ["S-402"])


def test_006_SPEC_10_unknown_crash_cannot_be_judged(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, {"S-401": "未定"})

    p_verdict = decide(p_rules, builders.buildCrossSeries())

    assert (p_verdict.kind, listIds(p_verdict)) == ("判定できない", ["S-401"])


def test_006_AC_12_01_margin_ratio_and_cross_are_a_buying_time(rules):
    p_verdict = decide(rules, builders.buildCrossSeries())

    assert (p_verdict.kind, listIds(p_verdict)) == ("買い時", ["S-302", "S-407"])


def test_006_AC_12_02_old_high_and_base_are_a_buying_time(rules):
    # 高値は判定日の200営業日前（6か月より前）。倍率は1倍以上。
    p_series, p_indicators = builders.buildBaseSeries(x_closes={200: 150})

    p_verdict = decide(rules, (p_series, p_indicators), builders.buildMargins(300, 100))

    assert (p_verdict.kind, listIds(p_verdict)) == ("買い時", ["S-302", "S-406"])
    assert p_verdict.reasons[0].label == "高値からの期間"


def test_006_AC_12_03_only_one_side_waits(rules):
    p_series = builders.buildPrices()
    p_onlySupply = decide(rules, (p_series, builders.buildIndicators(p_series)))
    p_onlyEntry = decide(
        rules, builders.buildCrossSeries(), builders.buildMargins(300, 100)
    )

    assert (p_onlySupply.kind, listIds(p_onlySupply)) == ("待つ", ["S-406", "S-407"])
    assert (p_onlyEntry.kind, listIds(p_onlyEntry)) == ("待つ", ["S-302"] * 3)
    assert "足りない条件" in p_onlySupply.note


def test_006_AC_13_01_out_of_plan_margin_does_not_stop_the_buying(rules):
    p_parts = builders.buildCrossSeries(x_closes={200: 150})

    p_verdict = decide(rules, p_parts, [], True)

    assert (p_verdict.kind, listIds(p_verdict)) == ("買い時", ["S-302", "S-407"])


def test_006_AC_13_03_supply_that_cannot_be_checked_waits(rules):
    p_series, p_indicators = builders.buildCrossSeries()
    p_series = builders.replace(p_series, days=p_series.days[-200:])
    p_cut = {
        name: builders.replace(column, values=column.values[-200:])
        for name in builders.NEUTRAL_COLUMNS
        if (column := getattr(p_indicators, name))
    }
    p_indicators = builders.replace(p_indicators, **p_cut, rsiPeaks=(179,))

    p_verdict = decide(rules, (p_series, p_indicators), [], True)

    assert (p_verdict.kind, listIds(p_verdict)) == ("待つ", ["S-302"] * 3)
    assert "需給を確かめられない" in p_verdict.note


def test_006_AC_28_01_undecided_cross_is_not_a_reason_to_buy(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, {"S-407": "{gap_days: 未定}"})

    p_verdict = decide(p_rules, builders.buildCrossSeries())

    assert p_verdict.kind == "待つ"
    assert [each.status for each in p_verdict.reasons][-1] == "未定"
    assert "確かめられない" in p_verdict.note


@pytest.mark.parametrize("x_removed", [(), ("S-402",)])
def test_006_AC_28_02_undecided_avoid_condition_cannot_be_judged(tmp_path, x_removed):
    p_changes = {} if x_removed else {"band_walk": "未定"}
    p_rules = builders.buildTimingRules(tmp_path, p_changes, x_removed)

    p_verdict = decide(p_rules, builders.buildCrossSeries())

    assert (p_verdict.kind, listIds(p_verdict)) == ("判定できない", ["S-402"])


def test_006_SPEC_11_all_conditions_are_listed(rules):
    p_series = builders.buildPrices()

    p_conditions = conditions.judgeAll(
        p_series, builders.buildIndicators(p_series), [], False, rules
    )

    assert [each.ruleId for each in p_conditions.supply] == ["S-302"] * 3
    assert p_conditions.crash.ruleId == "S-401"
    assert [each.ruleId for each in p_conditions.avoid] == AVOID_IDS
    assert [each.ruleId for each in p_conditions.entry] == ["S-406", "S-407"]
    assert [each.ruleId for each in p_conditions.exit] == ["S-503"] * 3
