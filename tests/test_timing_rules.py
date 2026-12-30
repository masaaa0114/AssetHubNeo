"""006: 数値と文のルールの読み取り（006-SPEC-19、22、23）。"""

from decimal import Decimal
from pathlib import Path

import pytest

from assethub.evaluate import rules as base
from assethub.timing import rules
from tests import timing_builders as builders

CONTEXT_DIR = Path(__file__).resolve().parents[1] / "context"


def test_006_SPEC_22_numbers_are_read_without_float(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path)

    assert p_rules.problems == ()
    assert p_rules.unsupported == ()
    assert p_rules.get("moving_average").values == {
        "short": 5,
        "middle": 25,
        "long": 75,
    }
    p_drop = p_rules.get("S-401").values
    assert p_drop["one_day_drop"] == Decimal("0.05")
    assert type(p_drop["one_day_drop"]) is Decimal
    assert p_rules.get("S-501").values == {"sigmas": (2, 3, 4)}
    assert p_rules.versions == {"rules-params.yaml": "3", "rules-sho.md": "3"}


def test_006_SPEC_22_repository_files_have_the_approved_values(tmp_path):
    p_real = rules.readTimingRules(CONTEXT_DIR)
    p_expected = builders.buildTimingRules(tmp_path)

    assert p_real.problems == ()
    assert p_real.unsupported == ()
    assert p_real.entries == p_expected.entries
    assert p_real.versions == {"rules-params.yaml": "3", "rules-sho.md": "3"}
    # evaluate は、足した項目を「未対応」に出さない。
    p_evaluateRules = base.readRules(CONTEXT_DIR)
    assert p_evaluateRules.unsupported == ()
    assert p_evaluateRules.problems == ()


def test_006_AC_27_02_removed_item_is_shown_with_its_rules_and_not_replaced(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, {"band_walk": None})

    [p_problem] = p_rules.problems
    assert p_problem.file == "rules-params.yaml"
    assert p_problem.rule_id == "S-402、S-406、S-503"
    assert p_problem.reason == "timing.band_walk: 必要な項目がない"
    assert p_rules.get("band_walk") == p_problem
    assert isinstance(p_rules.get("bollinger"), base.RuleValues)
    assert p_rules.findStop("S-402", "bollinger", "band_walk") == (
        "ルールを読み取れない",
        "ルールを読み取れない（context/rules-params.yaml、S-402）",
    )
    assert p_rules.findStop("S-403", "moving_average", "dead_cross") is None


def test_006_AC_28_01_undecided_value_is_told_apart(tmp_path):
    p_changes = {"S-407": "{gap_days: 未定}", "rsi": "未定"}
    p_rules = builders.buildTimingRules(tmp_path, p_changes)

    assert p_rules.problems == ()
    assert p_rules.get("S-407") == base.UNDECIDED
    assert p_rules.get("rsi") == base.UNDECIDED
    assert p_rules.findStop("S-407", "S-407") == ("未定", "S-407 の値が未定")
    assert p_rules.findStop("S-404", "rsi") == ("未定", "timing.rsi の値が未定")


@pytest.mark.parametrize(
    ("x_key", "x_line"),
    [
        ("moving_average", "{short: 25, middle: 25, long: 75}"),
        ("moving_average", "{short: 5, middle: 75, long: 75}"),
        ("moving_average", "{short: 0, middle: 25, long: 75}"),
        ("moving_average", "{short: 5.5, middle: 25, long: 75}"),
        ("macd", "{fast: 26, slow: 26, signal: 9}"),
        ("band_walk", "{window: 2, min_days: 3, sigma: 2, end_sigma: 1}"),
        ("band_walk", "{window: 5, min_days: 3, sigma: 0, end_sigma: 1}"),
        ("parabolic", "{step: 0.21, max: 0.20}"),
        ("parabolic", "{step: 0, max: 0.20}"),
        ("rsi", "{days: 多い}"),
        ("rsi", "14"),
        ("S-302", "{ratio_below: 0, high_months: 12, passed_months: 6}"),
        ("S-401", "{one_day_drop: 1.0, three_day_drop: 0.10, wait_days: 3}"),
        ("S-501", "{sigmas: []}"),
        ("S-501", "{sigmas: [2, 0]}"),
        ("S-501", "{sigmas: 2}"),
        ("S-505", "{short_loss: -0.08}"),
        ("S-505", "{}"),
    ],
)
def test_006_SPEC_22_value_out_of_range_is_unreadable(tmp_path, x_key, x_line):
    p_rules = builders.buildTimingRules(tmp_path, {x_key: x_line})

    assert isinstance(p_rules.get(x_key), base.RuleProblem)
    assert len(p_rules.problems) == 1


def test_006_SPEC_22_unknown_items_are_listed_and_the_rest_is_used(tmp_path):
    p_changes = {"rsi": "{days: 14, other: 1}", "S-505": "{short_loss: 0.08}\nX-1: 1"}
    builders.saveTimingContext(tmp_path, p_changes)
    p_path = tmp_path / "rules-params.yaml"
    p_text = p_path.read_text(encoding="utf-8")
    p_text = p_text.replace("  rsi:", "  adx: {days: 14}\n  rsi:")
    p_path.write_text(p_text, encoding="utf-8")

    p_rules = rules.readTimingRules(tmp_path)

    # 一番上の知らない項目（X-1）は、evaluate が「未対応」と出す。
    assert sorted(p_rules.unsupported) == ["timing.adx", "timing.rsi.other"]
    assert p_rules.problems == ()


@pytest.mark.parametrize("x_text", [None, "a: [", "- 1\n"])
def test_006_SPEC_22_unreadable_params_file_stops_every_item(tmp_path, x_text):
    builders.saveTimingContext(tmp_path)
    p_path = tmp_path / "rules-params.yaml"
    if x_text is None:
        p_path.unlink()
    else:
        p_path.write_text(x_text, encoding="utf-8")

    p_rules = rules.readTimingRules(tmp_path)

    p_shown = {(each.file, each.rule_id) for each in p_rules.problems}
    assert p_shown == {("rules-params.yaml", "全部"), ("rules-params.yaml", "version")}
    assert len(p_rules.problems) == 2
    assert all(isinstance(each, base.RuleProblem) for each in p_rules.entries.values())


def test_006_SPEC_22_rule_texts_are_read_from_the_document(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path)

    assert p_rules.getText("S-402") == "架空の文 S-402"


def test_006_SPEC_22_every_text_is_in_the_repository_document():
    p_rules = rules.readTimingRules(CONTEXT_DIR)

    assert p_rules.getText("S-004") == "年後半は今年の利益を守ることを最優先にする"
    assert all(p_rules.getText(ruleId) for ruleId in rules.TEXT_IDS)


def test_006_AC_27_02_removed_row_stops_only_that_rule(tmp_path):
    p_rules = builders.buildTimingRules(tmp_path, x_removed=("S-402", "S-004"))

    p_shown = [(each.file, each.rule_id, each.reason) for each in p_rules.problems]
    assert p_shown == [
        ("rules-sho.md", "S-004", "行がない"),
        ("rules-sho.md", "S-402", "行がない"),
    ]
    assert p_rules.getText("S-402") is None
    assert p_rules.findStop("S-402", "bollinger") == (
        "ルールを読み取れない",
        "ルールを読み取れない（context/rules-sho.md、S-402）",
    )
    assert p_rules.findStop("S-406", "bollinger") is None


@pytest.mark.parametrize(
    "x_row",
    ["| S-402 | 判定 |  |", "| S-402 | 判定 |", "| S-402 | 判定 | 文 |\n" * 2],
)
def test_006_SPEC_22_broken_row_is_unreadable(tmp_path, x_row):
    builders.saveTimingContext(tmp_path, x_removed=("S-402",))
    p_path = tmp_path / "rules-sho.md"
    p_path.write_text(p_path.read_text(encoding="utf-8") + x_row, encoding="utf-8")

    p_rules = rules.readTimingRules(tmp_path)

    assert [each.rule_id for each in p_rules.problems] == ["S-402"]


def test_006_SPEC_22_missing_document_is_one_problem(tmp_path):
    builders.saveTimingContext(tmp_path)
    (tmp_path / "rules-sho.md").unlink()

    p_rules = rules.readTimingRules(tmp_path)

    p_shown = [(each.file, each.rule_id) for each in p_rules.problems]
    assert p_shown == [("rules-sho.md", "全部")]
    assert p_rules.findStop("S-401", "S-401") is not None
