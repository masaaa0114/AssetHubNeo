"""006: 買い方、利確、撤退の目安と S-004（006-SPEC-12、13、15〜17、19）。"""

from datetime import date
from decimal import Decimal

import pytest

from assethub.data import store
from assethub.evaluate import evaluation, saved
from assethub.timing import guides
from tests import evaluate_builders, judge_builders
from tests import timing_builders as builders


@pytest.fixture
def rules(tmp_path):
    return builders.buildTimingRules(tmp_path / "context")


# 買い方


def buildPriceGuide(x_dir, x_sector="卸売業", x_ruleChanges=None):
    """(evaluate の結果, 買い方の目安)。"""
    p_rules = evaluate_builders.buildRules(x_dir, x_ruleChanges)
    with evaluate_builders.openSavedDb(x_dir) as p_conn:
        judge_builders.savePricedCompany(p_conn, "8035", x_sector)
        p_saved = saved.loadCompany(p_conn, store.load_companies(p_conn), "8035")
    p_evaluation = evaluation.evaluateCompany(p_saved, p_rules, None)
    return p_evaluation.valuation, guides.buildPriceGuide(p_saved, p_rules)


def test_006_AC_15_01_prices_are_the_same_as_evaluate(tmp_path):
    p_valuation, p_guide = buildPriceGuide(tmp_path)

    assert [(each.label, each.ruleId, each.figure) for each in p_guide.prices] == [
        ("本命価格", "B-502", p_valuation.main),
        ("打診買い価格", "B-504", p_valuation.tentative),
        ("適正価格", "B-501", p_valuation.fair),
    ]
    assert p_valuation.main.value > 0
    assert (p_guide.zone, p_guide.zoneRule) == (p_valuation.zone, p_valuation.zoneRule)
    assert p_guide.zoneReason is None


def test_006_AC_15_02_bank_is_excluded(tmp_path):
    p_valuation, p_guide = buildPriceGuide(tmp_path, "銀行業")

    assert [each.figure.status for each in p_guide.prices] == ["対象外"] * 3
    assert (p_guide.zone, p_guide.zoneReason) == (None, p_valuation.zoneReason)


def test_006_SPEC_12_unreadable_price_rule_is_shown(tmp_path):
    p_valuation, p_guide = buildPriceGuide(tmp_path, x_ruleChanges={"B-501": "壊れた"})

    assert [each.figure for each in p_guide.prices][0] == p_valuation.main
    assert "B-501" in p_guide.zoneReason


def test_006_SPEC_12_company_without_financials_shows_the_reason():
    p_guide = guides.buildMissingPriceGuide(("年次の財務がない",))

    assert p_guide.prices == ()
    assert p_guide.zoneReason == "年次の財務がない"


# 利確


def buildTargets(x_rules, x_series, **x_columns):
    p_indicators = builders.buildIndicators(x_series, **x_columns)
    return guides.buildTargets(x_series, p_indicators, x_rules)


def test_006_AC_16_01_targets_are_listed_from_the_lowest(rules):
    p_series = builders.buildPrices(x_highs={50: 118})

    p_targets = buildTargets(rules, p_series)

    assert [(each.label, each.price) for each in p_targets] == [
        ("雲の下限", 80),
        ("25日線", 100),
        ("+2σ", 110),
        ("+3σ", 115),
        ("直近1年の高値", 118),
        ("+4σ", 120),
        ("雲の上限", 120),
    ]
    assert {each.ruleId for each in p_targets} == {"S-501"}
    # 終値は 102。
    assert [each.isPassed for each in p_targets] == [True] * 2 + [False] * 5
    assert p_targets[2].gap == Decimal(110) / 102 - 1


def test_006_SPEC_13_target_at_the_close_is_already_passed(rules):
    p_targets = buildTargets(rules, builders.buildPrices({0: 110}))

    assert next(each for each in p_targets if each.label == "+2σ").isPassed


def test_006_AC_16_02_target_without_enough_days_shows_the_reason(rules):
    p_targets = buildTargets(rules, builders.buildPrices(x_count=76))

    p_byLabel = {each.label: each for each in p_targets}
    assert p_byLabel["25日線"].price == 100
    for label in ("雲の上限", "雲の下限"):
        assert p_byLabel[label].price is None
        assert p_byLabel[label].reason == (
            "データ不足（日数が足りない（要る日数77日、ある日数76日））"
        )
    assert "1年分ない" in p_byLabel["直近1年の高値"].reason
    # 価格がない目安は後ろに置く。
    assert [each.price is None for each in p_targets] == [False] * 4 + [True] * 3


def test_006_AC_16_03_only_the_high_of_the_latest_year_is_a_target(rules):
    p_series = builders.buildPrices(x_count=500, x_highs={400: 3500, 100: 3000})

    p_targets = buildTargets(rules, p_series)

    p_highs = [each.price for each in p_targets if "高値" in each.label]
    assert p_highs == [3000]
    assert 3500 not in [each.price for each in p_targets]


def test_006_SPEC_13_unreadable_rule_stops_only_its_target(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, {"ichimoku": None, "S-501": "未定"})

    p_targets = buildTargets(p_rules, builders.buildPrices())

    p_reasons = {each.label: each.reason for each in p_targets}
    assert p_reasons["25日線"] is None
    assert p_reasons["直近1年の高値"] is None
    assert p_reasons["雲"] == "ルールを読み取れない（context/rules-params.yaml、S-501）"
    assert p_reasons["+Nσ"] == "S-501 の値が未定"


# 撤退


def buildExit(x_rules, x_close=1000, **x_position):
    p_position = {
        name: value if name == "term" else builders.toDecimal(value)
        for name, value in x_position.items()
    }
    return guides.buildExitGuide(
        "8035", guides.Position(**p_position), Decimal(x_close), x_rules
    )


def test_006_AC_18_01_short_term_exit_line_is_eight_percent_below(rules):
    p_guide = buildExit(rules, buyPrice=1000, term="短期")

    [p_line] = p_guide.lines
    assert (p_line.ruleId, p_line.price, p_line.isBelow) == ("S-505", 920, False)
    assert p_guide.messages == ()


@pytest.mark.parametrize(("x_close", "x_isBelow"), [(920, False), (919, True)])
def test_006_AC_18_02_close_below_the_line(rules, x_close, x_isBelow):
    p_guide = buildExit(rules, x_close, buyPrice=1000, term="短期")

    assert p_guide.lines[0].isBelow is x_isBelow


def test_006_AC_18_03_changed_share_is_used(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, {"S-505": "{short_loss: 0.10}"})

    assert buildExit(p_rules, buyPrice=1000, term="短期").lines[0].price == 900


def test_006_AC_19_01_line_of_the_basis_is_shown_together(rules):
    p_guide = buildExit(rules, 930, buyPrice=1000, term="短期", linePrice=950)

    assert [(each.price, each.isBelow) for each in p_guide.lines] == [
        (920, False),
        (950, True),
    ]


def test_006_AC_19_02_only_the_exit_line_without_the_basis(rules):
    p_guide = buildExit(rules, buyPrice=1000, term="短期")

    assert [each.price for each in p_guide.lines] == [920]


def test_006_AC_20_01_long_term_has_no_price(rules):
    p_guide = buildExit(rules, buyPrice=1000, term="長期")

    assert p_guide.lines == ()
    assert p_guide.messages == ("長期は割合の撤退ラインなし（S-504：架空の文 S-504）",)


def test_006_AC_20_02_long_term_does_not_use_the_basis(rules):
    p_guide = buildExit(rules, buyPrice=1000, term="長期", linePrice=950)

    assert p_guide.lines == ()
    assert "割合の撤退ラインなし" in p_guide.messages[0]
    assert "--line" in p_guide.messages[1]


BUY = "買値の指定がない（--buy 8035=<価格>）"
TERM = "短期か長期の指定がない（--term 8035=短期 か --term 8035=長期）"


@pytest.mark.parametrize(
    ("x_position", "x_messages"),
    [
        pytest.param({}, (BUY, TERM), id="006_AC_21_01"),
        pytest.param({"buyPrice": 1000}, (TERM,), id="006_AC_21_02_buy"),
        pytest.param({"term": "短期"}, (BUY,), id="006_AC_21_02_term"),
        pytest.param({"linePrice": 950}, (BUY, TERM), id="line"),
    ],
)
def test_006_AC_21_01_and_02_missing_option_is_named(rules, x_position, x_messages):
    p_guide = buildExit(rules, **x_position)

    assert p_guide.lines == ()
    assert p_guide.messages == x_messages


@pytest.mark.parametrize(
    ("x_line", "x_text"),
    [
        ("{short_loss: 未定}", "S-505 の値が未定"),
        (None, "ルールを読み取れない（context/rules-params.yaml、S-505）"),
    ],
)
def test_006_AC_21_03_undecided_share_shows_the_rule(tmp_path, x_line, x_text):
    p_rules = builders.buildTimingRules(tmp_path, {"S-505": x_line})

    p_guide = buildExit(p_rules, buyPrice=1000, term="短期", linePrice=950)

    assert p_guide.messages == (x_text,)
    assert [each.price for each in p_guide.lines] == [950]


# S-004


@pytest.mark.parametrize(
    ("x_today", "x_isShown"),
    [
        pytest.param(date(2026, 10, 1), True, id="006_AC_24_01"),
        pytest.param(date(2026, 6, 30), False, id="006_AC_24_02_a"),
        pytest.param(date(2026, 7, 1), True, id="006_AC_24_02_b"),
        pytest.param(date(2026, 12, 31), True, id="006_AC_24_02_c"),
        pytest.param(date(2027, 1, 1), False, id="006_AC_24_02_d"),
        pytest.param(date(2026, 3, 1), False, id="006_AC_24_03"),
    ],
)
def test_006_AC_24_01_to_03_note_of_the_second_half(rules, x_today, x_isShown):
    p_note = guides.buildSeasonNote(x_today, rules)

    assert p_note == ("S-004：架空の文 S-004" if x_isShown else None)


def test_006_SPEC_19_unreadable_note_is_shown(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, x_removed=("S-004",))

    p_note = guides.buildSeasonNote(date(2026, 10, 1), p_rules)

    assert p_note == "ルールを読み取れない（context/rules-sho.md、S-004）"
    assert guides.buildSeasonNote(date(2026, 3, 1), p_rules) is None
