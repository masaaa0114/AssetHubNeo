"""006: 「今が買い時か」の判定と、利確・撤退の目安。"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from assethub.evaluate import figures
from assethub.integrations import jquants
from assethub.timing import judging, report, rules, saved
from tests import timing_builders

TODAY = date(2026, 12, 25)
DAYS = 400


def judge(x_rules, x_closes, x_purchase=None, x_today=TODAY, **x_options):
    p_data = timing_builders.buildData(x_closes, **x_options)
    return judging.judgeTiming(p_data, x_rules, x_today, x_purchase)


def findFinding(x_findings, x_ruleId, x_index=0):
    return [each for each in x_findings if each.ruleId == x_ruleId][x_index]


def buildMargins(x_long, x_short):
    p_row = jquants.MarginRow(date(2026, 12, 18), x_long, x_short)
    return {
        "margins": (p_row,),
        "states": {saved.MARGINS: saved.FetchState("", timing_builders.NOW)},
    }


@pytest.fixture
def timingRules(tmp_path):
    return timing_builders.readRules(tmp_path / "context")


def test_006_SPEC_05_the_repository_rule_files_have_every_item(timingRules):
    assert timingRules.problems == ()
    assert timingRules.version is not None
    for ruleId in (*rules.RULE_FIELDS, "S-408", "S-502", "S-506", "S-703"):
        assert "読み取れない" not in timingRules.text(ruleId), ruleId


def test_006_SPEC_05_a_broken_rule_stops_only_its_own_judgement(tmp_path):
    p_rules = timing_builders.readRules(
        tmp_path / "context", {"day_drop: 0.05": "day_drop: 壊れた値"}
    )

    p_timing = judge(p_rules, timing_builders.listClimb(DAYS))

    p_plunge = findFinding(p_timing.entries, "S-401")
    assert p_plunge.status == figures.UNREADABLE_RULE
    assert "S-401" in p_plunge.basis
    assert findFinding(p_timing.entries, "S-402").status == judging.NOT_MET
    # 見送りか待つかを確かめられないので、買ってよいとは言わない。
    assert p_timing.result == judging.UNDETERMINABLE
    assert [each.rule_id for each in p_rules.problems] == ["S-401"]


def test_006_SPEC_05_ranges_written_the_other_way_are_unreadable(tmp_path):
    p_rules = timing_builders.readRules(
        tmp_path / "context",
        {"from_month: 7, to_month: 12": "from_month: 12, to_month: 7"},
    )

    p_timing = judge(p_rules, timing_builders.listWaves(DAYS))

    assert "確かめられない" in p_timing.protectNote


@pytest.mark.parametrize(
    "p_old, p_new, p_ids",
    [
        ("long_days: 75", "long_days: 20", ["timing.middle_days", "timing.long_days"]),
        ("day_drop: 0.05", "day_drop: 1", ["S-401"]),
    ],
)
def test_006_SPEC_05_values_out_of_range_are_unreadable(p_old, p_new, p_ids, tmp_path):
    p_rules = timing_builders.readRules(tmp_path / "context", {p_old: p_new})

    assert [each.rule_id for each in p_rules.problems] == p_ids


def test_006_SPEC_05_missing_files_stop_every_judgement(tmp_path):
    p_rules = rules.readTimingRules(tmp_path)

    p_timing = judge(p_rules, timing_builders.listWaves(DAYS))

    assert p_timing.result == judging.UNDETERMINABLE
    assert {each.status for each in p_timing.entries} == {figures.UNREADABLE_RULE}
    assert p_rules.problems


def test_006_SPEC_07_calm_prices_without_supply_wait(timingRules):
    p_timing = judge(timingRules, timing_builders.listClimb(150))
    # 株価が1年分なく、信用残高もないので、需給の3条件のどれも分からない。
    assert p_timing.result == judging.WAIT
    assert p_timing.reasons[0] == judging.NO_SUPPLY
    assert {each.status for each in p_timing.entries} == {judging.NOT_MET}


def test_006_SPEC_07_the_missing_side_is_the_reason(timingRules):
    p_climb = timing_builders.listClimb(DAYS)

    p_timing = judge(timingRules, p_climb, **buildMargins(Decimal(80), Decimal(100)))

    assert p_timing.result == judging.WAIT
    assert p_timing.reasons[0] == "買いのサインが足りない"
    assert [each[:5] for each in p_timing.reasons[1:]] == ["S-406", "S-407"]


def test_006_SPEC_07_no_price_is_undeterminable(timingRules):
    p_timing = judge(timingRules, [])

    assert p_timing.result == judging.UNDETERMINABLE
    assert p_timing.priceDate is None
    assert p_timing.close.status == figures.MISSING


def test_006_SPEC_07_short_history_is_undeterminable_with_the_days(timingRules):
    p_timing = judge(timingRules, timing_builders.listClimb(64))

    assert p_timing.result == judging.UNDETERMINABLE
    assert "株価が64日分しかない（要る日数：75）" in "".join(p_timing.reasons)


@pytest.mark.parametrize(
    "p_elapsed, p_status", [(0, "該当"), (3, "該当"), (4, "該当しない")]
)
@pytest.mark.parametrize("p_drops", [[950], [968, 936, 900]])
def test_006_SPEC_09_plunge_waits_three_business_days(
    timingRules, p_elapsed, p_status, p_drops
):
    """1日で5%の下げか、3日で10%の下げ。境目の値も急落に入れる。"""
    p_closes = [*[1000] * DAYS, *p_drops, *[p_drops[-1]] * p_elapsed]

    p_plunge = findFinding(judge(timingRules, p_closes).entries, "S-401")

    # 3日前との比べ方では、下げた後の日も急落の日になることがある。
    assert p_plunge.status == p_status, p_plunge.basis


@pytest.mark.parametrize("p_drops", [[951], [968, 936, 901]])
def test_006_SPEC_09_a_smaller_fall_is_not_a_plunge(timingRules, p_drops):
    p_closes = [*[1000] * DAYS, *p_drops]

    p_plunge = findFinding(judge(timingRules, p_closes).entries, "S-401")

    assert p_plunge.status == judging.NOT_MET


def decide(**x_statuses):
    """書かない条件は「該当しない」。S402 の形で番号を書く。"""
    p_ids = ("S-401", *judging.SKIP_IDS, *judging.BUY_IDS)
    p_supply, *p_entries = (
        judging.Finding(
            ruleId,
            "名前",
            x_statuses.get(ruleId.replace("-", ""), "該当しない"),
            "根拠",
        )
        for ruleId in ("S-302", *p_ids)
    )
    return judging.decideResult((p_supply,), tuple(p_entries))[0]


@pytest.mark.parametrize(
    "p_statuses, p_result",
    [
        ({}, "待つ"),
        ({"S302": "該当"}, "待つ"),
        ({"S407": "該当"}, "待つ"),
        ({"S302": "該当", "S406": "該当"}, "買い時"),
        ({"S302": "該当", "S407": "該当"}, "買い時"),
        ({"S302": "該当", "S407": "該当", "S406": "データ不足"}, "買い時"),
        ({"S302": "データ不足", "S407": "該当"}, "待つ"),
        ({"S302": "該当", "S407": "該当", "S401": "該当"}, "待つ"),
        ({"S302": "該当", "S407": "該当", "S401": "データ不足"}, "判定できない"),
        ({"S401": "該当", "S403": "データ不足"}, "判定できない"),
        ({"S302": "該当", "S407": "該当", "S403": "未定"}, "判定できない"),
        ({"S402": "該当", "S403": "データ不足", "S401": "該当"}, "見送り"),
    ],
)
def test_006_SPEC_07_the_first_matching_row_is_the_result(p_statuses, p_result):
    assert decide(**p_statuses) == p_result


def test_006_SPEC_09_steady_fall_is_a_walk_and_dead_crosses(timingRules):
    p_fall = [1000 - 2 * step * step for step in range(1, 7)]
    p_closes = [*timing_builders.listWaves(DAYS), *p_fall]

    p_timing = judge(timingRules, p_closes)

    assert p_timing.result == judging.SKIP
    for ruleId in ("S-402", "S-403", "S-405"):
        assert findFinding(p_timing.entries, ruleId).status == judging.MET, ruleId


def test_006_SPEC_09_an_old_dead_cross_is_not_a_new_sign(timingRules):
    p_closes = [*timing_builders.listWaves(DAYS), *timing_builders.listWaves(60, 950)]

    p_cross = findFinding(judge(timingRules, p_closes).entries, "S-403")

    assert p_cross.status == judging.NOT_MET
    assert "25日前以降に抜けた日はない" in p_cross.basis


def test_006_SPEC_09_recovery_needs_the_four_steps(timingRules):
    p_fall = [1000 - 2 * step * step for step in range(1, 9)]
    p_calm = [874, 876, 875, 877, 876, 880, 878, 881, 880, 882, 881, 884]
    p_rise = [886, 889, 893, 898, 904, 910, 917, 918, 919, 920, 921]
    p_base = [*timing_builders.listWaves(DAYS), *p_fall, *p_calm]

    def find(x_count):
        p_timing = judge(timingRules, [*p_base, *p_rise[:x_count]])
        return findFinding(p_timing.entries, "S-406")

    for count, text in (
        (0, "日柄調整（10日）が済んでいない"),
        (2, "安値を更新した"),
        (4, "終値が25日線まで戻っていない"),
    ):
        assert find(count).status == judging.NOT_MET
        assert text in find(count).basis
    # 25日線に戻った日から5日目まで。
    assert [find(count).status for count in (6, 10)] == [judging.MET] * 2
    assert "直近5日より前に戻っている" in find(11).basis


def test_006_SPEC_09_sudden_expansion_alone_is_not_a_sign(timingRules):
    p_quiet = [2200 + Decimal(index) / 10 for index in range(60)]
    p_closes = [*timing_builders.listClimb(DAYS), *p_quiet, 2210, 2216]

    p_sign = findFinding(judge(timingRules, p_closes).entries, "S-407")

    assert p_sign.status == judging.NOT_MET
    # バンド幅は、数字だけを添える。
    assert "バンド幅（−2σから+2σ、中央線比）" in p_sign.basis


def test_006_SPEC_09_strong_sign_lasts_five_days_with_its_first_day(timingRules):
    p_closes = timing_builders.listWaves(300)
    for index in range(40):
        p_closes.append(p_closes[-1] + (-6 if index % 12 < 8 else 3))
    p_margins = buildMargins(Decimal(80), Decimal(100))

    p_timings = []
    for _day in range(8):
        p_closes.append(p_closes[-1] + 6)
        p_timings.append(judge(timingRules, p_closes, **p_margins))

    p_signs = [findFinding(each.entries, "S-407").status for each in p_timings]
    # 2日目に、2つのサインがそろう。
    assert p_signs == [judging.NOT_MET, *[judging.MET] * 5, *[judging.NOT_MET] * 2]
    # 需給もそろっているので「買い時」。サインが古くなれば「待つ」。
    assert [each.result for each in p_timings] == [
        judging.WAIT,
        *[judging.BUY] * 5,
        *[judging.WAIT] * 2,
    ]


def test_006_SPEC_09_divergence_needs_the_break_of_the_line_between_the_peaks(
    timingRules,
):
    p_closes = [
        *timing_builders.listWaves(DAYS),
        *[1000 + 10 * step for step in range(1, 13)],
        *[1120 - 8 * step for step in range(1, 9)],
        *[1056 + 6 * step for step in range(1, 13)],
        *[1128 - 7 * step for step in range(1, 11)],
    ]

    p_timing = judge(timingRules, p_closes)
    p_broken = judge(timingRules, [*p_closes, 1051])
    p_old = judge(timingRules, [*p_closes, *[1051] * 6])

    assert findFinding(p_timing.entries, "S-404").status == judging.NOT_MET
    assert "下値ライン 1,056円" in findFinding(p_timing.entries, "S-404").basis
    for each in (p_broken, p_old):
        assert findFinding(each.entries, "S-404").status == judging.MET
    # トレンド終了のサインは、初めて下回った日から5日目まで。
    p_statuses = [
        findFinding(each.endings, "S-503").status for each in (p_broken, p_old)
    ]
    assert p_statuses == [judging.MET, judging.NOT_MET]


def test_006_SPEC_08_margin_ratio_out_of_the_plan_is_a_gap_and_not_a_stop(timingRules):
    p_states = {
        saved.MARGINS: saved.FetchState(jquants.OUT_OF_PLAN_REASON, timing_builders.NOW)
    }

    p_timing = judge(timingRules, timing_builders.listClimb(DAYS), states=p_states)

    assert p_timing.marginRatio.status == "データ不足（契約外）"
    assert p_timing.result == judging.WAIT


def test_006_SPEC_08_margin_ratio_is_the_long_over_the_short(timingRules):
    p_waves = timing_builders.listWaves(DAYS)

    p_low = judge(timingRules, p_waves, **buildMargins(Decimal(80), Decimal(100)))
    p_even = judge(timingRules, p_waves, **buildMargins(Decimal(100), Decimal(100)))
    p_zero = judge(timingRules, p_waves, **buildMargins(Decimal(80), Decimal(0)))
    p_empty = judge(timingRules, p_waves, **buildMargins(None, Decimal(100)))

    assert p_low.marginRatio.value == Decimal("0.8")
    assert p_low.supply[0].status == judging.MET
    # 線と同じ値は「未満」ではない。
    assert p_even.supply[0].status == judging.NOT_MET
    assert p_zero.marginRatio.status == figures.UNCOMPUTABLE
    assert p_empty.marginRatio.status == figures.MISSING
    assert p_low.marginDate == date(2026, 12, 18)


def test_006_SPEC_08_general_and_total_ratios_do_not_change_the_result(timingRules):
    p_waves = timing_builders.listWaves(DAYS)
    p_options = buildMargins(Decimal(80), Decimal(100))
    p_row = replace(
        p_options["margins"][0],
        neg_long=Decimal(40),
        neg_short=Decimal(0),
        total_long=Decimal(120),
        total_short=Decimal(100),
    )

    p_former = judge(timingRules, p_waves, **p_options)
    p_timing = judge(timingRules, p_waves, **{**p_options, "margins": (p_row,)})

    assert p_timing.totalMarginRatio.value == Decimal("1.2")
    assert p_timing.generalMarginRatio.status == figures.UNCOMPUTABLE
    assert p_former.generalMarginRatio.status == figures.MISSING
    assert "まだ取得していない" in p_former.totalMarginRatio.reason
    assert p_timing.supply == p_former.supply
    assert p_timing.result == p_former.result


def test_006_SPEC_08_margins_after_the_last_price_are_not_used(timingRules):
    p_waves = timing_builders.listWaves(DAYS)
    p_late = jquants.MarginRow(date(2026, 12, 25), Decimal(1), Decimal(2))

    p_timing = judge(timingRules, p_waves, margins=(p_late,))

    assert p_timing.marginRatio.status == figures.MISSING


def test_006_SPEC_08_half_a_year_is_counted_from_the_newest_high(timingRules):
    p_waves = timing_builders.listWaves(DAYS)
    p_old, p_new = list(p_waves), list(p_waves)
    p_old[200] = p_new[200] = p_new[-20] = 1100

    p_statuses = [
        judge(timingRules, closes).supply[1].status for closes in (p_old, p_new)
    ]

    assert p_statuses == [judging.MET, judging.NOT_MET]
    p_short = judge(timingRules, timing_builders.listWaves(200)).supply[1]
    assert "株価が1年分ない" in p_short.basis


def test_006_SPEC_08_add_months_stops_at_the_end_of_the_month():
    assert judging.addMonths(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert judging.addMonths(date(2026, 1, 31), -2) == date(2025, 11, 30)


def test_006_SPEC_10_levels_are_in_the_order_of_the_price(timingRules):
    p_levels = judge(timingRules, timing_builders.listWaves(DAYS)).levels

    assert {each.label for each in p_levels} == {
        "25日線",
        "一目の雲の下限",
        "一目の雲の上限",
        "+2σ",
        "+3σ",
        "+4σ",
        "直近1年の高値",
    }
    p_prices = [each.price.value for each in p_levels]
    assert p_prices == sorted(p_prices)
    p_high = next(each for each in p_levels if "高値" in each.label)
    assert p_high.price.value == 1012
    assert round(p_high.gap, 4) == Decimal("0.0171")
    # 終値995円がもう届いている目安。
    assert p_levels[0].isPassed == (p_levels[0].price.value <= 995)


def test_006_SPEC_10_a_passed_level_is_told(timingRules):
    p_timing = judge(timingRules, timing_builders.listClimb(DAYS))

    p_rows = report.buildLevels(p_timing)

    p_row = next(row for row in p_rows if "25日線" in row)
    assert "すでに超えている" in p_row


def test_006_SPEC_10_cloud_without_highs_and_lows_is_a_gap(timingRules):
    p_bars = timing_builders.buildBars(timing_builders.listWaves(DAYS), x_gap=None)

    p_timing = judging.judgeTiming(
        saved.TimingData(bars=p_bars), timingRules, TODAY, None
    )

    p_cloud = next(each for each in p_timing.levels if "雲の下限" in each.label)
    assert p_cloud.price.status == figures.MISSING
    assert "timing fetch" in p_cloud.price.reason
    assert p_cloud.gap is None
    # 価格がない目安は最後。
    assert p_cloud in p_timing.levels[-3:]


def test_006_SPEC_11_the_end_of_an_upper_walk_is_a_sign(timingRules):
    p_rise = [1000 + 2 * step * step for step in range(1, 9)]
    p_closes = [*timing_builders.listWaves(DAYS), *p_rise]

    def find(*x_tail):
        p_timing = judge(timingRules, [*p_closes, *x_tail])
        return findFinding(p_timing.endings, "S-503", 2)

    assert find().status == judging.NOT_MET
    assert "続いている" in find().basis
    # 終値が+1σを初めて下回った日から、5日目まで。
    assert find(1030).status == judging.MET
    assert "+1σを初めて下回った" in find(1030).basis
    assert find(*[1030] * 5).status == judging.MET
    assert find(*[1030] * 6).status == judging.NOT_MET


def test_006_SPEC_11_the_middle_break_is_a_sign_only_when_it_is_new(timingRules):
    p_fall = [1000 - 2 * step * step for step in range(1, 9)]

    def find(x_count):
        p_closes = [*timing_builders.listClimb(DAYS, 201, 2), *p_fall[:x_count]]
        return findFinding(judge(timingRules, p_closes).endings, "S-503", 1).status

    assert find(1) == judging.NOT_MET
    p_statuses = [find(count) for count in range(1, 9)]
    assert judging.MET in p_statuses


def test_006_SPEC_12_exit_line_needs_the_purchase_and_the_rule(tmp_path, timingRules):
    p_waves = timing_builders.listWaves(DAYS)
    p_short = judging.Purchase(Decimal(1000), judging.SHORT_TERM, Decimal(996))
    p_decided = timing_builders.readRules(
        tmp_path / "decided", {"loss_rate: 未定": "loss_rate: 0.08"}
    )

    p_none = judge(timingRules, p_waves).exitPlan
    p_undecided = judge(timingRules, p_waves, p_short).exitPlan
    p_plan = judge(p_decided, p_waves, p_short).exitPlan

    assert p_none.lines == ()
    assert p_none.messages == ("買値の指定がない",)
    assert p_undecided.lines[0].price.status == figures.UNDECIDED
    assert "S-505" in p_undecided.lines[0].price.reason
    # 終値は995円。
    assert [(each.price.value, each.isBelow) for each in p_plan.lines] == [
        (920, False),
        (996, True),
    ]
    assert "撤退の目安に当たる" in p_plan.messages[0]


def test_006_SPEC_12_no_purchase_price_tells_what_is_missing(timingRules):
    p_purchase = judging.Purchase(line=Decimal(900))

    p_plan = judge(timingRules, timing_builders.listWaves(DAYS), p_purchase).exitPlan

    assert (p_plan.lines, p_plan.messages) == ((), ("買値の指定がない",))
    assert p_plan.goal is None


def test_006_SPEC_12_the_same_price_as_the_line_is_not_below(tmp_path):
    p_rules = timing_builders.readRules(
        tmp_path / "context", {"loss_rate: 未定": "loss_rate: 0.5"}
    )
    p_purchase = judging.Purchase(Decimal(1990), judging.SHORT_TERM)

    p_plan = judge(p_rules, timing_builders.listWaves(DAYS), p_purchase).exitPlan

    assert (p_plan.lines[0].price.value, p_plan.lines[0].isBelow) == (995, False)


@pytest.mark.parametrize("p_term", [None, judging.SHORT_TERM, judging.LONG_TERM])
def test_006_SPEC_23_the_lines_do_not_depend_on_the_term(p_term, tmp_path):
    p_rules = timing_builders.readRules(
        tmp_path / "context", {"loss_rate: 未定": "loss_rate: 0.08"}
    )
    p_fall = [1000 - 2 * step * step for step in range(1, 7)]
    p_closes = [*timing_builders.listClimb(DAYS, 201, 2), *p_fall]

    p_timing = judge(p_rules, p_closes, judging.Purchase(Decimal(1000), p_term))

    p_plan = p_timing.exitPlan
    # 終値は928円。終わりのサインが出ていても、撤退ラインに届くまでは撤退と言わない。
    assert [(each.price.value, each.isBelow) for each in p_plan.lines] == [(920, False)]
    assert p_plan.goal.price.value == 1140
    assert judging.MET in {each.status for each in p_timing.endings}
    assert "即撤退" not in "".join(p_plan.messages)
    assert "S-906" in "".join(p_plan.messages)


def test_006_SPEC_12_the_note_is_for_the_second_half_of_the_year(timingRules):
    p_waves = timing_builders.listWaves(DAYS)

    assert judge(timingRules, p_waves, x_today=date(2026, 6, 30)).protectNote is None
    p_note = judge(timingRules, p_waves, x_today=date(2026, 7, 1)).protectNote
    assert p_note == timingRules.text("S-004")
