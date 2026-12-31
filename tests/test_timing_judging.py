"""006: 「今が買い時か」の判定と、利確・撤退の目安。"""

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
        tmp_path / "context", {"S-401: {drop: 0.10,": "S-401: {drop: 壊れた値,"}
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


def test_006_SPEC_05_missing_files_stop_every_judgement(tmp_path):
    p_rules = rules.readTimingRules(tmp_path)

    p_timing = judge(p_rules, timing_builders.listWaves(DAYS))

    assert p_timing.result == judging.UNDETERMINABLE
    assert {each.status for each in p_timing.entries} == {figures.UNREADABLE_RULE}
    assert p_rules.problems


def test_006_SPEC_07_calm_prices_have_no_sign(timingRules):
    p_timing = judge(timingRules, timing_builders.listClimb(DAYS))

    assert p_timing.result == judging.WATCH
    assert {each.status for each in p_timing.entries} == {judging.NOT_MET}


def test_006_SPEC_07_no_price_is_undeterminable(timingRules):
    p_timing = judge(timingRules, [])

    assert p_timing.result == judging.UNDETERMINABLE
    assert p_timing.priceDate is None
    assert p_timing.close.status == figures.MISSING


def test_006_SPEC_07_short_history_is_undeterminable_with_the_days(timingRules):
    p_timing = judge(timingRules, timing_builders.listWaves(100))

    assert p_timing.result == judging.UNDETERMINABLE
    assert "株価が100日分しかない（要る日数：200）" in "".join(p_timing.reasons)


@pytest.mark.parametrize(
    "p_elapsed, p_status", [(0, "該当"), (3, "該当"), (4, "該当しない")]
)
def test_006_SPEC_09_plunge_waits_three_business_days(timingRules, p_elapsed, p_status):
    p_closes = [*timing_builders.listWaves(DAYS), *[895] * (p_elapsed + 1)]

    p_timing = judge(timingRules, p_closes)

    p_plunge = findFinding(p_timing.entries, "S-401")
    assert p_plunge.status == p_status
    assert f"{p_elapsed}営業日たった" in p_plunge.basis


def test_006_SPEC_07_plunge_alone_means_wait():
    p_findings = (
        judging.Finding("S-401", "急落", judging.MET, "根拠"),
        judging.Finding("S-403", "線", judging.NOT_MET, "根拠"),
        judging.Finding("S-407", "買い", judging.MET, "根拠"),
    )

    assert judging.decideResult(p_findings)[0] == judging.WAIT


def test_006_SPEC_07_buy_sign_needs_every_skip_sign_to_be_checked():
    p_buy = judging.Finding("S-407", "買い", judging.MET, "根拠")
    p_clear = judging.Finding("S-403", "線", judging.NOT_MET, "根拠")
    p_unknown = judging.Finding("S-403", "線", figures.MISSING, "日数")
    p_skip = judging.Finding("S-405", "割れ", judging.MET, "根拠")

    assert judging.decideResult((p_clear, p_buy))[0] == judging.BUY_SIGN
    assert judging.decideResult((p_unknown, p_buy))[0] == judging.UNDETERMINABLE
    # 1つでも見送りのサインがあれば、ほかが分からなくても見送り。
    assert judging.decideResult((p_unknown, p_skip, p_buy))[0] == judging.SKIP


def test_006_SPEC_09_steady_fall_is_a_walk_and_dead_crosses(timingRules):
    p_fall = [1000 - 2 * step * step for step in range(1, 9)]
    p_closes = [*timing_builders.listWaves(DAYS), *p_fall]

    p_timing = judge(timingRules, p_closes)

    assert p_timing.result == judging.SKIP
    for ruleId in ("S-402", "S-403", "S-405"):
        assert findFinding(p_timing.entries, ruleId).status == judging.MET, ruleId
    assert findFinding(p_timing.endings, "S-503", 1).status == judging.MET


def test_006_SPEC_09_an_old_dead_cross_is_not_a_new_sign(timingRules):
    p_closes = [*timing_builders.listWaves(DAYS), *timing_builders.listWaves(60, 950)]

    p_cross = findFinding(judge(timingRules, p_closes).entries, "S-403")

    assert p_cross.status == judging.NOT_MET
    assert "直近の期間に抜けた日はない" in p_cross.basis


def test_006_SPEC_09_recovery_lists_the_steps_that_are_done(timingRules):
    p_fall = [1000 - 2 * step * step for step in range(1, 9)]
    p_calm = [874, 876, 875, 877, 876, 880]
    p_rise = [890, 905, 920, 935, 950, 965, 975]

    p_middle = judge(timingRules, [*timing_builders.listWaves(DAYS), *p_fall, *p_calm])
    p_end = judge(
        timingRules, [*timing_builders.listWaves(DAYS), *p_fall, *p_calm, *p_rise]
    )

    p_before = findFinding(p_middle.entries, "S-406")
    assert p_before.status == judging.NOT_MET
    assert "25日線まで戻る" in p_before.basis.split("まだ：")[1]
    p_after = findFinding(p_end.entries, "S-406")
    assert p_after.status == judging.MET, p_after.basis


def test_006_SPEC_09_sudden_expansion_of_a_narrow_band_is_a_buy_sign(timingRules):
    p_quiet = [2200 + Decimal(index) / 10 for index in range(60)]
    p_closes = [*timing_builders.listClimb(DAYS), *p_quiet, 2210, 2216]

    p_sign = findFinding(judge(timingRules, p_closes).entries, "S-407")

    assert p_sign.status == judging.MET
    assert "広がった" in p_sign.basis


def test_006_SPEC_09_strong_sign_expires_after_five_business_days(timingRules):
    p_closes = timing_builders.listWaves(DAYS)
    for index in range(40):
        p_closes.append(p_closes[-1] + (-6 if index % 8 < 5 else 3))

    p_signs = []
    for _day in range(7):
        p_closes.append(p_closes[-1] + 5)
        p_signs.append(findFinding(judge(timingRules, p_closes).entries, "S-407"))

    assert [each.status for each in p_signs] == [judging.MET] * 5 + [
        judging.NOT_MET
    ] * 2
    assert "出てから1営業日" in p_signs[0].basis
    assert "出てから5営業日" in p_signs[4].basis


def test_006_SPEC_08_margin_ratio_out_of_the_plan_is_a_gap_and_not_a_stop(timingRules):
    p_states = {
        saved.MARGINS: saved.FetchState(jquants.OUT_OF_PLAN_REASON, timing_builders.NOW)
    }

    p_timing = judge(timingRules, timing_builders.listClimb(DAYS), states=p_states)

    assert p_timing.marginRatio.status == "データ不足（契約外）"
    assert p_timing.result == judging.WATCH


def test_006_SPEC_08_margin_ratio_is_the_long_over_the_short(timingRules):
    p_waves = timing_builders.listWaves(DAYS)

    p_low = judge(timingRules, p_waves, **buildMargins(Decimal(80), Decimal(100)))
    p_even = judge(timingRules, p_waves, **buildMargins(Decimal(100), Decimal(100)))
    p_zero = judge(timingRules, p_waves, **buildMargins(Decimal(80), Decimal(0)))
    p_empty = judge(timingRules, p_waves, **buildMargins(None, Decimal(100)))

    assert p_low.marginRatio.value == Decimal("0.8")
    assert p_low.supply[1].status == judging.MET
    # 線と同じ値は「未満」ではない。
    assert p_even.supply[1].status == judging.NOT_MET
    assert p_zero.marginRatio.status == figures.UNCOMPUTABLE
    assert p_empty.marginRatio.status == figures.MISSING
    assert p_low.marginDate == date(2026, 12, 18)


def test_006_SPEC_08_target_is_not_claimed_without_the_loan_notice(timingRules):
    # 高値は400営業日の初めの山ではなく、同じ高さの最後の山なので、半年は経っていない。
    p_waves = timing_builders.listWaves(DAYS)
    p_waves[200] = 1100

    p_timing = judge(timingRules, p_waves, **buildMargins(Decimal(1), Decimal(2)))

    assert [each.status for each in p_timing.supply] == [
        figures.MISSING,
        judging.MET,
        judging.MET,
        figures.MISSING,
    ]
    assert "貸株注意喚起" in p_timing.supply[0].basis


def test_006_SPEC_08_repayment_is_six_months_after_the_high(timingRules):
    p_waves = timing_builders.listWaves(DAYS)
    p_waves[-20] = 1200
    p_data = timing_builders.buildData(p_waves)
    p_day = p_data.bars[-20].day

    p_text = judging.describeRepayment(p_data, timingRules).value

    assert f"{p_day.month}月高値（{p_day}）" in p_text
    assert str(judging.addMonths(p_day, 6)) in p_text


def test_006_SPEC_08_add_months_stops_at_the_end_of_the_month():
    assert judging.addMonths(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert judging.addMonths(date(2026, 1, 31), -2) == date(2025, 11, 30)


def test_006_SPEC_10_levels_are_the_lines_and_the_next_round_price(timingRules):
    p_levels = {
        each.label: each
        for each in judge(timingRules, timing_builders.listWaves(DAYS)).levels
    }

    assert set(p_levels) == {
        "25日線",
        "一目の雲の下限",
        "一目の雲の上限",
        "+2σ",
        "+3σ",
        "+4σ",
        "節目の価格",
        "直近の高値",
    }
    # 終値995円の次の節目は、100円の桁の半分の50円ごと。
    assert p_levels["節目の価格"].price.value == 1000
    assert p_levels["直近の高値"].price.value == 1012
    assert p_levels["+2σ"].isAbove


def test_006_SPEC_10_cloud_without_highs_and_lows_is_a_gap(timingRules):
    p_bars = timing_builders.buildBars(timing_builders.listWaves(DAYS), x_gap=None)

    p_timing = judging.judgeTiming(
        saved.TimingData(bars=p_bars), timingRules, TODAY, None
    )

    p_cloud = next(each for each in p_timing.levels if "雲の下限" in each.label)
    assert p_cloud.price.status == figures.MISSING
    assert "timing fetch" in p_cloud.price.reason
    assert p_cloud.isAbove is None


def test_006_SPEC_11_the_end_of_an_upper_walk_is_a_sign(timingRules):
    p_rise = [1000 + 2 * step * step for step in range(1, 9)]
    p_closes = [*timing_builders.listWaves(DAYS), *p_rise]

    p_going = findFinding(judge(timingRules, p_closes).endings, "S-503", 2)
    p_ended = findFinding(
        judge(timingRules, [*p_closes, *[1100] * 6]).endings, "S-503", 2
    )

    assert p_going.status == judging.NOT_MET
    assert "続いている" in p_going.basis
    assert p_ended.status == judging.MET


def test_006_SPEC_12_exit_line_needs_the_purchase_and_the_rule(tmp_path, timingRules):
    p_waves = timing_builders.listWaves(DAYS)
    p_short = judging.Purchase(Decimal(1000), judging.SHORT_TERM)
    p_decided = timing_builders.readRules(
        tmp_path / "decided", {"short_loss: 未定": "short_loss: 0.08"}
    )

    p_none = judge(timingRules, p_waves).exitPlan
    p_undecided = judge(timingRules, p_waves, p_short).exitPlan
    p_plan = judge(p_decided, p_waves, p_short).exitPlan

    assert "買値の指定がない" in p_none.line.reason
    assert p_none.advice is None
    assert p_undecided.line.status == figures.UNDECIDED
    assert "S-505" in p_undecided.line.reason
    assert p_plan.line.value == 920
    assert "株価は撤退ラインより上" in p_plan.advice


def test_006_SPEC_12_price_under_the_line_is_told(tmp_path):
    p_rules = timing_builders.readRules(
        tmp_path / "context", {"short_loss: 未定": "short_loss: 0.08"}
    )
    p_purchase = judging.Purchase(Decimal(1200), judging.SHORT_TERM)

    p_plan = judge(p_rules, timing_builders.listWaves(DAYS), p_purchase).exitPlan

    assert "株価が撤退ライン以下" in p_plan.advice


def test_006_SPEC_12_long_term_has_no_ratio_line(timingRules):
    p_purchase = judging.Purchase(Decimal(1000), judging.LONG_TERM)

    p_plan = judge(timingRules, timing_builders.listWaves(DAYS), p_purchase).exitPlan

    assert p_plan.line.value is None
    assert "S-504" in p_plan.line.reason
    assert p_plan.advice.startswith("長期は")
    assert [label for label, _price, _broken in p_plan.bases] == [
        "25日線（終値で割ったら）",
        "200日線（終値で割ったら）",
    ]


def test_006_SPEC_12_a_line_above_the_price_is_marked_as_broken(timingRules):
    p_closes = [*timing_builders.listClimb(DAYS), 1500]

    p_plan = judge(timingRules, p_closes).exitPlan

    assert p_plan.bases[0][1].value > 1500
    assert [isBroken for _label, _price, isBroken in p_plan.bases] == [True, True]
    assert all(
        report.ALREADY_BROKEN in text
        for label, text in report.listExitLines(p_plan)
        if "候補" in label
    )


def test_006_SPEC_12_the_note_is_for_the_second_half_of_the_year(timingRules):
    p_waves = timing_builders.listWaves(DAYS)

    assert judge(timingRules, p_waves, x_today=date(2026, 6, 30)).protectNote is None
    p_note = judge(timingRules, p_waves, x_today=date(2026, 7, 1)).protectNote
    assert p_note == timingRules.text("S-004")
