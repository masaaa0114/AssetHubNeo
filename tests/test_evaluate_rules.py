"""評価のルールの読み取り（004-SPEC-03）。一時フォルダの架空のルールのファイルで確かめる。"""

from decimal import Decimal
from pathlib import Path

import pytest

from assethub.evaluate import rules
from tests.judge_builders import JUDGE_RULE_LINES

REPOSITORY_CONTEXT_DIR = Path(__file__).resolve().parent.parent / "context"

# spec §3 の内容。利用者が本物のファイルを書き換えてもテストが変わらないように、ここに持つ。
PARAMS_TEXT = """\
version: 1
updated: 2026-12-25
common:
  judge_years: 5        # 数える直近の年数
  pass_years: 4         # ○になる年数
  border_years: 3       # △になる年数
  long_years: 10
  min_long_years: 5
  average_years: 3      # 伸びを測る平均の年数
  fallback_years: 3     # 比較の表で5年分がないときの年数
excluded_sectors:       # B-306
  names: [銀行業, 保険業]
rules:
  BS-1:  {view: [安全, 堀], min: 1.0}
  BS-2:  {view: [堀]}
  BS-3:  {view: [堀], max_gap: 0.05}
  BS-4:  {view: [安全]}
  BS-5:  {view: [堀, 安全], max: 1.0}
  BS-6:  {view: [配分], max_times: 1.5, min_asset_share: 0.05}
  BS-7:  {view: [堀]}
  BS-8:  {view: [安全]}
  BS-9:  {view: [安全, 堀], max: 4}
  BS-10: {view: [安全, 堀], below: 0.80}
  BS-11: {view: [安全, 配分]}
  BS-12: {view: [堀, 配分], max_decreases: 1}
  BS-13: {view: [配分], min: 0.005}
  BS-14: {view: [堀], roe_min: 0.15, debt_ratio_below: 0.80}
  PL-1:  {view: [堀], min: 0.40}
  PL-2:  {view: [堀], below: 0.30}
  PL-3:  {view: [堀]}
  PL-4:  {view: [堀], below: 0.10}
  PL-5:  {view: [安全, 堀], below: 0.15}
  PL-6:  {view: [堀], above: 0.20}
  PL-7:  {view: [堀]}
  PL-8:  {view: [配分], loss_share: 0.10, max_count: 2}
  CF-1:  {view: [堀], above: 0}
  CF-2:  {view: [堀], below: 0.50}
  CF-3:  {view: [安全], min: 0.9}
  CF-4:  {view: [配分], min: 1.0}
  CF-5:  {view: [配分]}
  CF-6:  {view: [配分]}
B-310: {pass_rate: 0.70, min_judged: 6}
B-501:
  base_years: 5
  forecast_years: 10
  conservative: {discount_rate: 0.10, bond_spread: 0.04, growth_cap: 0.10, terminal_growth: 0.00}
  standard:     {discount_rate: 0.08, bond_spread: 0.02, growth_cap: 0.10, terminal_growth: 0.02}
  tentative_ratio: 0.75   # 打診買い価格
  main_ratio: 0.67        # 本命価格
bond_yield: {value: , date: }   # 例: value: 0.02, date: 2026-12-25
"""

RULE_IDS = (
    [f"BS-{p_number}" for p_number in range(1, 15)]
    + [f"PL-{p_number}" for p_number in range(1, 9)]
    + [f"CF-{p_number}" for p_number in range(1, 7)]
)

COMMON_KEYS = (
    "judge_years",
    "pass_years",
    "border_years",
    "long_years",
    "min_long_years",
    "average_years",
    "fallback_years",
)

ALL_IDS = (
    RULE_IDS
    + [f"common.{p_key}" for p_key in COMMON_KEYS]
    + ["B-306", "B-310", "B-501", "bond_yield"]
)


def makeContext(x_dir, x_paramsText=PARAMS_TEXT):
    """3つのルールのファイルを置いたフォルダを作る。"""
    x_dir.mkdir(exist_ok=True)
    (x_dir / "buffett-analysis.md").write_text(
        "---\nid: rules-buffett\nversion: 4\nupdated: 2026-12-21\n---\n\n# 本文\n",
        encoding="utf-8",
    )
    (x_dir / "rules-comparison.md").write_text(
        "---\nid: rules-comparison\nversion: 2\n---\n\nversion: 99\n",
        encoding="utf-8",
    )
    (x_dir / "rules-params.yaml").write_text(x_paramsText, encoding="utf-8")
    return x_dir


def assertNoFloat(x_values):
    for value in x_values.values():
        assert type(value) in (Decimal, int)


def test_004_AC_04_04_complete_rule_files_have_no_problem(tmp_path):
    p_rules = rules.readRules(makeContext(tmp_path / "context"))

    assert p_rules.problems == ()
    assert p_rules.unsupported == ()
    for rule_id in ALL_IDS:
        assert isinstance(p_rules.get(rule_id), rules.RuleValues), rule_id


def test_004_AC_04_04_repository_rule_files_have_no_problem():
    # 値は利用者が書き換えるので、読めることだけを確かめる。
    p_rules = rules.readRules(REPOSITORY_CONTEXT_DIR)

    assert p_rules.problems == ()
    assert p_rules.unsupported == ()
    assert None not in p_rules.versions.values()
    for rule_id in ALL_IDS:
        assert isinstance(p_rules.get(rule_id), rules.RuleValues), rule_id


def test_004_AC_19_02_decimal_is_read_from_the_written_digits(tmp_path):
    # 浮動小数点数を通ると、下の桁が落ちる値。
    p_written = "0.1000000000000000000000000001"
    p_text = PARAMS_TEXT.replace("discount_rate: 0.10", f"discount_rate: {p_written}")

    p_rules = rules.readRules(makeContext(tmp_path / "context", p_text))

    p_values = p_rules.get("B-501").values
    assert p_values["conservative.discount_rate"] == Decimal(p_written)
    assert str(p_values["conservative.discount_rate"]) == p_written
    assert str(p_values["standard.discount_rate"]) == "0.08"
    for rule_id in ALL_IDS:
        assertNoFloat(p_rules.get(rule_id).values)


def test_004_SPEC_03_values_and_views_follow_the_file(tmp_path):
    p_rules = rules.readRules(makeContext(tmp_path / "context"))

    p_first = p_rules.get("BS-1")
    assert p_first.values == {"min": Decimal("1.0")}
    assert p_first.view == ("安全", "堀")
    assert p_rules.get("BS-2").values == {}
    assert p_rules.get("BS-9").values == {"max": 4}
    assert type(p_rules.get("BS-9").values["max"]) is int
    assert p_rules.get("BS-14").values == {
        "roe_min": Decimal("0.15"),
        "debt_ratio_below": Decimal("0.80"),
    }
    assert p_rules.get("common.judge_years").values == {"judge_years": 5}
    assert p_rules.get("common.fallback_years").values == {"fallback_years": 3}
    assert p_rules.get("B-310").values == {
        "pass_rate": Decimal("0.70"),
        "min_judged": 6,
    }


def test_004_SPEC_03_nested_keys_of_B_501_are_joined(tmp_path):
    p_rules = rules.readRules(makeContext(tmp_path / "context"))

    assert p_rules.get("B-501").values == {
        "base_years": 5,
        "forecast_years": 10,
        "conservative.discount_rate": Decimal("0.10"),
        "conservative.bond_spread": Decimal("0.04"),
        "conservative.growth_cap": Decimal("0.10"),
        "conservative.terminal_growth": Decimal("0.00"),
        "standard.discount_rate": Decimal("0.08"),
        "standard.bond_spread": Decimal("0.02"),
        "standard.growth_cap": Decimal("0.10"),
        "standard.terminal_growth": Decimal("0.02"),
        "tentative_ratio": Decimal("0.75"),
        "main_ratio": Decimal("0.67"),
    }


def test_004_SPEC_03_excluded_sectors_are_read_as_B_306(tmp_path):
    p_rules = rules.readRules(makeContext(tmp_path / "context"))

    assert p_rules.get("B-306").names == ("銀行業", "保険業")


def test_004_SPEC_03_blank_bond_yield_has_no_value_and_no_date(tmp_path):
    p_rules = rules.readRules(makeContext(tmp_path / "context"))

    p_bondYield = p_rules.get("bond_yield")
    assert p_bondYield.values == {}
    assert p_bondYield.date is None


def test_004_SPEC_03_written_bond_yield_keeps_the_date_text(tmp_path):
    p_text = PARAMS_TEXT.replace(
        "bond_yield: {value: , date: }",
        "bond_yield: {value: 0.021, date: 2026-12-25}",
    )

    p_rules = rules.readRules(makeContext(tmp_path / "context", p_text))

    p_bondYield = p_rules.get("bond_yield")
    assert p_bondYield.values == {"value": Decimal("0.021")}
    assert p_bondYield.date == "2026-12-25"


def test_004_SPEC_03_versions_and_full_text_are_kept(tmp_path):
    p_rules = rules.readRules(makeContext(tmp_path / "context"))

    assert p_rules.versions == {
        "buffett-analysis.md": "4",
        "rules-comparison.md": "2",
        "rules-params.yaml": "1",
    }
    assert p_rules.text == PARAMS_TEXT


def test_004_SPEC_03_files_are_read_again_on_every_call(tmp_path):
    p_contextDir = makeContext(tmp_path / "context")
    p_before = rules.readRules(p_contextDir)

    makeContext(p_contextDir, PARAMS_TEXT.replace("min: 0.40", "min: 0.45"))
    p_after = rules.readRules(p_contextDir)

    assert p_before.get("PL-1").values == {"min": Decimal("0.40")}
    assert p_after.get("PL-1").values == {"min": Decimal("0.45")}


# ここから、読めないときと未対応（004-SPEC-04、05、13、18）。

PARAMS_FILE = "rules-params.yaml"
COMMON_IDS = [f"common.{p_key}" for p_key in COMMON_KEYS]


def changeText(x_old, x_new, x_text=PARAMS_TEXT):
    """x_old を1か所だけ書き換える。見つからなければテストの誤り。"""
    assert x_old in x_text, x_old
    return x_text.replace(x_old, x_new, 1)


def readText(x_tmpPath, x_paramsText):
    return rules.readRules(makeContext(x_tmpPath / "context", x_paramsText))


def assertStopped(x_rules, x_ids, x_shownId=None):
    """x_ids だけが読めない。出す番号は x_shownId（省けば番号そのもの）。"""
    for rule_id in ALL_IDS:
        p_entry = x_rules.get(rule_id)
        if rule_id in x_ids:
            assert isinstance(p_entry, rules.RuleProblem), rule_id
            assert p_entry.file == PARAMS_FILE
            assert p_entry.rule_id == (x_shownId or rule_id)
            assert p_entry.reason
            assert p_entry in x_rules.problems or x_shownId
        else:
            assert not isinstance(p_entry, rules.RuleProblem), rule_id
    assert {p_problem.rule_id for p_problem in x_rules.problems} == (
        {x_shownId} if x_shownId else set(x_ids)
    )


def test_004_AC_04_01_missing_value_of_PL_1_stops_only_PL_1(tmp_path):
    p_text = changeText("PL-1:  {view: [堀], min: 0.40}", "PL-1:  {view: [堀]}")

    p_rules = readText(tmp_path, p_text)

    assertStopped(p_rules, ["PL-1"])
    assert len(p_rules.problems) == 1


def test_004_AC_04_01_missing_line_of_PL_1_stops_only_PL_1(tmp_path):
    p_text = changeText("  PL-1:  {view: [堀], min: 0.40}\n", "")

    assertStopped(readText(tmp_path, p_text), ["PL-1"])


def test_004_AC_04_02_text_discount_rate_stops_only_B_501(tmp_path):
    p_text = changeText("discount_rate: 0.10", "discount_rate: 高め")

    assertStopped(readText(tmp_path, p_text), ["B-501"])


def test_004_AC_04_03_missing_params_file_stops_everything(tmp_path):
    p_contextDir = makeContext(tmp_path / "context")
    (p_contextDir / PARAMS_FILE).unlink()

    p_rules = rules.readRules(p_contextDir)

    assertStopped(p_rules, ALL_IDS, "全部")
    assert len(p_rules.problems) == 1
    assert p_rules.text is None
    assert p_rules.versions[PARAMS_FILE] is None
    assert p_rules.versions["buffett-analysis.md"] == "4"
    assert p_rules.isBondYieldMissing is False


@pytest.mark.parametrize(
    "x_paramsText",
    [
        "version: 1\nrules: {BS-1: [\n",
        "",
        "- version\n- 1\n",
        "版: 1\n---\n版: 2\n",
    ],
)
def test_004_SPEC_04_file_that_is_not_a_yaml_map_stops_everything(
    tmp_path, x_paramsText
):
    p_rules = readText(tmp_path, x_paramsText)

    assertStopped(p_rules, ALL_IDS, "全部")
    assert p_rules.text == x_paramsText


def test_004_SPEC_04_file_that_is_not_utf8_stops_everything(tmp_path):
    p_contextDir = makeContext(tmp_path / "context")
    (p_contextDir / PARAMS_FILE).write_bytes("版: 1\n".encode("cp932"))

    p_rules = rules.readRules(p_contextDir)

    assertStopped(p_rules, ALL_IDS, "全部")
    assert p_rules.text is None


@pytest.mark.parametrize(
    ("x_old", "x_new", "x_stoppedId"),
    [
        # 引用符つき、指数表記、文字、並び、空
        ("min: 0.40", 'min: "0.40"', "PL-1"),
        ("min: 0.40", "min: '0.40'", "PL-1"),
        ("min: 0.40", "min: 1e-1", "PL-1"),
        ("min: 0.40", "min: .inf", "PL-1"),
        ("min: 0.40", "min: 1_000", "PL-1"),
        ("min: 0.40", "min: ０.４", "PL-1"),
        ("min: 0.40", "min: [0.40]", "PL-1"),
        ("min: 0.40", "min: ", "PL-1"),
        # 範囲
        ("min: 0.40", "min: -0.40", "PL-1"),
        ("max_count: 2", "max_count: 2.0", "PL-8"),
        ("max_decreases: 1", "max_decreases: -1", "BS-12"),
        ("min_judged: 6", "min_judged: 6.5", "B-310"),
        ("pass_rate: 0.70", "pass_rate: -0.70", "B-310"),
        ("base_years: 5", "base_years: 0", "B-501"),
        ("forecast_years: 10", "forecast_years: 0", "B-501"),
        ("main_ratio: 0.67", "main_ratio: -1", "B-501"),
        ("long_years: 10", "long_years: 10.0", "common.long_years"),
        ("min_long_years: 5", "min_long_years: -1", "common.min_long_years"),
        ("average_years: 3", "average_years: 0", "common.average_years"),
        ("fallback_years: 3", "fallback_years: 0", "common.fallback_years"),
        ("judge_years: 5", "judge_years: 五", "common.judge_years"),
        # 割引率と g2
        ("discount_rate: 0.08", "discount_rate: 0.02", "B-501"),
        ("discount_rate: 0.10", "discount_rate: 0.00", "B-501"),
        # ○と△の年数
        ("border_years: 3", "border_years: 4", "common.border_years"),
        ("border_years: 3", "border_years: 5", "common.border_years"),
        ("pass_years: 4", "pass_years: 6", "common.pass_years"),
        # 形
        ("view: [安全, 堀], min: 1.0", "view: [安全, 城], min: 1.0", "BS-1"),
        ("view: [安全, 堀], min: 1.0", "view: 安全, min: 1.0", "BS-1"),
        ("view: [安全, 堀], min: 1.0", "min: 1.0", "BS-1"),
        ("view: [安全, 堀], min: 1.0", "view: 未定, min: 1.0", "BS-1"),
        ("BS-2:  {view: [堀]}", "BS-2:  堀", "BS-2"),
        ("B-310: {pass_rate: 0.70, min_judged: 6}", "B-310: 0.70", "B-310"),
        ("  standard: ", "  standart: ", "B-501"),
        ("names: [銀行業, 保険業]", "names: 銀行業", "B-306"),
        ("names: [銀行業, 保険業]", "names: [[銀行業]]", "B-306"),
        ("names: [銀行業, 保険業]", "name: [銀行業]", "B-306"),
    ],
)
def test_004_SPEC_04_invalid_value_stops_only_its_number(
    tmp_path, x_old, x_new, x_stoppedId
):
    p_rules = readText(tmp_path, changeText(x_old, x_new))

    p_stopped = [
        p_id for p_id in ALL_IDS if isinstance(p_rules.get(p_id), rules.RuleProblem)
    ]
    assert p_stopped == [x_stoppedId]
    assert [p_problem.rule_id for p_problem in p_rules.problems] == [x_stoppedId]


@pytest.mark.parametrize(
    ("x_old", "x_new"),
    [
        ("min: 0.40", "min: 0"),
        ("min: 0.40", "min: +0.4"),
        ("min: 0.40", "min: .4"),
        ("border_years: 3", "border_years: 0"),
        ("pass_years: 4", "pass_years: 5"),
        ("discount_rate: 0.08", "discount_rate: 0.021"),
    ],
)
def test_004_SPEC_04_values_on_the_boundary_are_accepted(tmp_path, x_old, x_new):
    p_rules = readText(tmp_path, changeText(x_old, x_new))

    assert p_rules.problems == ()


@pytest.mark.parametrize(
    ("x_old", "x_new", "x_stoppedIds"),
    [
        # 同じ番号が2回
        (
            "  PL-2:  {view: [堀], below: 0.30}\n",
            "  PL-2:  {view: [堀], below: 0.30}\n  PL-1:  {view: [堀], min: 0.50}\n",
            ["PL-1"],
        ),
        # 同じ項目が2回
        ("min: 0.40", "min: 0.40, min: 0.50", ["PL-1"]),
        ("main_ratio: 0.67", "main_ratio: 0.67\n  base_years: 3", ["B-501"]),
        ("growth_cap: 0.10", "growth_cap: 0.10, growth_cap: 0.20", ["B-501"]),
        ("  pass_years: 4", "  pass_years: 4\n  pass_years: 3", ["common.pass_years"]),
        ("names: [銀行業, 保険業]", "names: [銀行業]\n  names: [保険業]", ["B-306"]),
        # 同じ区分が2回
        ("B-310:", "B-310: {pass_rate: 0.5, min_judged: 6}\nB-310:", ["B-310"]),
        ("rules:\n", "common: {}\nrules:\n", COMMON_IDS),
    ],
)
def test_004_SPEC_04_key_written_twice_stops_its_number(
    tmp_path, x_old, x_new, x_stoppedIds
):
    assertStopped(readText(tmp_path, changeText(x_old, x_new)), x_stoppedIds)


@pytest.mark.parametrize(
    ("x_old", "x_new", "x_stoppedIds"),
    [
        ("common:\n", "commons:\n", COMMON_IDS),
        ("rules:\n", "rule:\n", RULE_IDS),
        ("excluded_sectors:", "excluded_sector:", ["B-306"]),
        ("B-310:", "B-311:", ["B-310"]),
        ("B-501:", "B-500:", ["B-501"]),
    ],
)
def test_004_SPEC_04_missing_section_stops_its_numbers(
    tmp_path, x_old, x_new, x_stoppedIds
):
    assertStopped(readText(tmp_path, changeText(x_old, x_new)), x_stoppedIds)


def test_004_SPEC_13_unreadable_excluded_sectors_give_no_names(tmp_path):
    p_text = changeText("names: [銀行業, 保険業]", "names: 未定")

    p_rules = readText(tmp_path, p_text)

    assertStopped(p_rules, ["B-306"])


@pytest.mark.parametrize(
    ("x_old", "x_new", "x_stoppedId"),
    [
        ("judge_years: 5", "judge_years: 未定", "common.judge_years"),
        ("pass_rate: 0.70", "pass_rate: 未定", "B-310"),
        ("main_ratio: 0.67", "main_ratio: 未定", "B-501"),
    ],
)
def test_004_SPEC_05_undecided_outside_rules_is_unreadable(
    tmp_path, x_old, x_new, x_stoppedId
):
    assertStopped(readText(tmp_path, changeText(x_old, x_new)), [x_stoppedId])


@pytest.mark.parametrize(
    ("x_old", "x_new", "x_undecidedId"),
    [
        ("min: 0.40", "min: 未定", "PL-1"),
        ("roe_min: 0.15", "roe_min: 未定", "BS-14"),
    ],
)
def test_004_AC_05_01_undecided_standard_is_reported_as_undecided(
    tmp_path, x_old, x_new, x_undecidedId
):
    p_rules = readText(tmp_path, changeText(x_old, x_new))

    assert p_rules.get(x_undecidedId) == rules.UNDECIDED
    assert rules.UNDECIDED == "値が未定"
    assert p_rules.problems == ()
    assert p_rules.unsupported == ()


def test_004_SPEC_05_invalid_value_is_not_hidden_by_undecided(tmp_path):
    p_text = changeText(
        "roe_min: 0.15, debt_ratio_below: 0.80",
        "roe_min: 未定, debt_ratio_below: 高い",
    )

    assertStopped(readText(tmp_path, p_text), ["BS-14"])


def test_004_AC_05_02_unknown_number_is_listed_as_unsupported(tmp_path):
    p_text = changeText("B-310:", "  PL-99: {view: [堀], min: 0.1}\nB-310:")

    p_rules = readText(tmp_path, p_text)

    assert p_rules.unsupported == ("PL-99",)
    assert p_rules.problems == ()
    for rule_id in ALL_IDS:
        assert isinstance(p_rules.get(rule_id), rules.RuleValues), rule_id


def test_004_SPEC_05_unknown_items_are_listed_and_the_rest_is_used(tmp_path):
    p_text = changeText("min: 0.40", "min: 0.40, max: 0.90")
    p_text = changeText("main_ratio: 0.67", "main_ratio: 0.67\n  mid: 1", p_text)
    p_text = changeText("bond_spread: 0.02,", "bond_spread: 0.02, cap: 1,", p_text)
    p_text = changeText("  judge_years: 5", "  other: 1\n  judge_years: 5", p_text)
    p_text = changeText("bond_yield:", "B-999: {min: 1}\nbond_yield:", p_text)

    p_rules = readText(tmp_path, p_text)

    assert sorted(p_rules.unsupported) == [
        "B-501.mid",
        "B-501.standard.cap",
        "B-999",
        "PL-1.max",
        "common.other",
    ]
    assert p_rules.problems == ()
    assert p_rules.get("PL-1").values == {"min": Decimal("0.40")}
    assert "mid" not in p_rules.get("B-501").values


@pytest.mark.parametrize("x_isBroken", [False, True])
def test_005_AC_26_02_items_of_the_judgement_are_left_to_judge(tmp_path, x_isBroken):
    p_lines = (
        dict.fromkeys(JUDGE_RULE_LINES, "壊れた値")
        if x_isBroken
        else (JUDGE_RULE_LINES)
    )
    p_items = "".join(f"{p_id}: {p_line}\n" for p_id, p_line in p_lines.items())

    p_rules = readText(tmp_path, PARAMS_TEXT + p_items)

    # 005-SPEC-18: 「未対応」に出さず、読み取りの失敗を評価の問題に数えない。
    assert p_rules.unsupported == ()
    assert p_rules.problems == ()


def test_006_SPEC_22_items_of_the_timing_are_left_to_timing(tmp_path):
    p_items = "".join(
        f"{key}: 壊れた値\n"
        for key in ("timing", "S-302", "S-401", "S-406", "S-407", "S-501", "S-505")
    )

    p_before = readText(tmp_path, PARAMS_TEXT)
    p_rules = readText(tmp_path, PARAMS_TEXT + p_items)

    assert p_rules.unsupported == ()
    assert p_rules.problems == ()
    assert p_rules.entries == p_before.entries


@pytest.mark.parametrize("x_value", ["低い", '"0.02"', "2e-2", "未定", "[0.02]"])
def test_004_AC_29_04_bond_yield_that_is_not_a_number_is_B_501(tmp_path, x_value):
    p_text = changeText("{value: ,", "{value: " + x_value + ",")

    p_rules = readText(tmp_path, p_text)

    assertStopped(p_rules, ["bond_yield"], "B-501")
    assert p_rules.isBondYieldMissing is False


# 004-SPEC-18 の補足（amendments.md）。マイナスの利回りも数値として使う。
@pytest.mark.parametrize("x_value", ["-0.001", "-0.01", "-1"])
def test_004_AC_29_04_negative_bond_yield_is_a_number(tmp_path, x_value):
    p_text = changeText("{value: ,", "{value: " + x_value + ",")

    p_rules = readText(tmp_path, p_text)

    assert p_rules.problems == ()
    assert p_rules.get("bond_yield").values == {"value": Decimal(x_value)}
    assert p_rules.isBondYieldMissing is False


@pytest.mark.parametrize(
    ("x_old", "x_new"),
    [
        ("bond_yield:", "bond_yields:"),
        ("{value: , date: }", "{date: }"),
        ("{value: , date: }", "0.02"),
    ],
)
def test_004_SPEC_18_missing_bond_yield_item_is_B_501(tmp_path, x_old, x_new):
    p_rules = readText(tmp_path, changeText(x_old, x_new))

    assertStopped(p_rules, ["bond_yield"], "B-501")
    assert p_rules.isBondYieldMissing is False


@pytest.mark.parametrize("x_value", ["", "~", "null"])
def test_004_SPEC_18_blank_bond_yield_is_missing_not_unreadable(tmp_path, x_value):
    p_text = changeText("{value: ,", "{value: " + x_value + ",")

    p_rules = readText(tmp_path, p_text)

    assert p_rules.isBondYieldMissing is True
    assert p_rules.problems == ()
    assert p_rules.get("bond_yield").values == {}


def test_004_SPEC_18_written_bond_yield_is_not_missing(tmp_path):
    p_text = changeText("{value: ,", "{value: 0.02,")

    assert readText(tmp_path, p_text).isBondYieldMissing is False


@pytest.mark.parametrize("x_file", ["buffett-analysis.md", "rules-comparison.md"])
@pytest.mark.parametrize(
    "x_content",
    [
        None,
        b"# no front matter\n",
        b"---\nid: x\n---\n\nversion: 3\n",
        b"---\nversion:\n---\n",
        "---\nversion: 3\n---\n版\n".encode("cp932"),
    ],
)
def test_004_SPEC_04_unreadable_document_version_is_a_problem(
    tmp_path, x_file, x_content
):
    p_contextDir = makeContext(tmp_path / "context")
    if x_content is None:
        (p_contextDir / x_file).unlink()
    else:
        (p_contextDir / x_file).write_bytes(x_content)

    p_rules = rules.readRules(p_contextDir)

    assert p_rules.versions[x_file] is None
    assert p_rules.problems == (rules.RuleProblem(x_file, "全部", "版を読み取れない"),)
    # 文章のルールの問題は、versions で見分ける。数値の読み取りは変えない。
    for rule_id in ALL_IDS:
        assert isinstance(p_rules.get(rule_id), rules.RuleValues), rule_id


@pytest.mark.parametrize("x_new", ["revision: 1\n", "version:\n", "version: [1]\n"])
def test_004_SPEC_04_unreadable_params_version_is_a_problem(tmp_path, x_new):
    p_rules = readText(tmp_path, changeText("version: 1\n", x_new))

    assert p_rules.versions[PARAMS_FILE] is None
    assert p_rules.problems == (
        rules.RuleProblem(PARAMS_FILE, "version", "版を読み取れない"),
    )
    for rule_id in ALL_IDS:
        assert isinstance(p_rules.get(rule_id), rules.RuleValues), rule_id
