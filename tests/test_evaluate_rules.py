"""評価のルールの読み取り（004-SPEC-03）。一時フォルダの架空のルールのファイルで確かめる。"""

from decimal import Decimal
from pathlib import Path

from assethub.evaluate import rules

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
