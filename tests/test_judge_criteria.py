"""005: 区分、買収基準、合図のルールの読み取りと、会社の買収基準。"""

from decimal import Decimal
from pathlib import Path

import pytest

from assethub.evaluate import rules as evaluate_rules
from assethub.judge import criteria, rules
from tests.judge_builders import JUDGE_RULE_LINES, buildEvaluation

REPOSITORY_CONTEXT_DIR = Path(__file__).resolve().parent.parent / "context"

SAFETY_TEXT = "安全域は予測のしやすさで調整する。架空の文"
SAFETY_ROW = f"| B-507 | 確認 | {SAFETY_TEXT} |"

PARAMS_FILE = "rules-params.yaml"
BUFFETT_FILE = "buffett-analysis.md"
ITEM_IDS = tuple(JUDGE_RULE_LINES)
ALL_IDS = (*ITEM_IDS, "B-507")


def makeContext(x_dir, x_changes=None, x_safetyRow=SAFETY_ROW):
    """2つのルールのファイルを置く。x_changes は {番号: 書く文字 か None（行なし）}。"""
    x_dir.mkdir(exist_ok=True)
    p_lines = {**JUDGE_RULE_LINES, **(x_changes or {})}
    p_params = "".join(
        f"{ruleId}: {line}\n" for ruleId, line in p_lines.items() if line is not None
    )
    (x_dir / PARAMS_FILE).write_text(f"version: 2\n{p_params}", encoding="utf-8")
    (x_dir / BUFFETT_FILE).write_text(
        "---\nversion: 4\n---\n\n| ID | 区分 | ルール |\n| --- | --- | --- |\n"
        f"{x_safetyRow}\n",
        encoding="utf-8",
    )
    return x_dir


def assertStopped(x_rules, x_stoppedIds, x_file=PARAMS_FILE):
    """x_stoppedIds だけが、ファイル名と番号を持つ読めない結果になる。"""
    for ruleId in ALL_IDS:
        p_entry = x_rules.get(ruleId)
        if ruleId in x_stoppedIds:
            assert isinstance(p_entry, evaluate_rules.RuleProblem), ruleId
            assert (p_entry.file, p_entry.rule_id) == (x_file, ruleId)
            assert p_entry.reason
        else:
            assert isinstance(p_entry, evaluate_rules.RuleValues), ruleId


def test_005_SPEC_18_all_items_are_read_as_written(tmp_path):
    p_rules = rules.readJudgeRules(makeContext(tmp_path / "context"))

    assertStopped(p_rules, [])
    assert p_rules.get("C-201").names == ("S", "A")
    assert p_rules.get("C-201").values == {"unmet_total_as": "B"}
    assert p_rules.get("C-203").names == ("B", "C", "D")
    assert p_rules.get("B-450").values == {"income_drop": Decimal("0.30")}
    assert p_rules.get("B-451").names == ("BS-14", "BS-9", "BS-10")
    assert p_rules.get("B-704").values == {
        "repay_years_over": 4,
        "debt_ratio_over": Decimal("0.80"),
        "rising_times": 3,
    }
    assert p_rules.get("B-705").values == {"consecutive_periods": 2}
    assert p_rules.get("B-706").values == {"below": Decimal("1.0")}
    assert p_rules.get("B-507").values == {"text": SAFETY_TEXT}


@pytest.mark.parametrize("x_ruleId", ITEM_IDS)
def test_005_AC_26_02_a_missing_item_stops_only_its_number(tmp_path, x_ruleId):
    p_contextDir = makeContext(tmp_path / "context", {x_ruleId: None})

    assertStopped(rules.readJudgeRules(p_contextDir), [x_ruleId])


@pytest.mark.parametrize(
    ("x_ruleId", "x_line"),
    [
        ("C-201", "{grades: [S, A]}"),
        ("C-201", "{grades: [], unmet_total_as: B}"),
        ("C-201", "{grades: [S, E], unmet_total_as: B}"),
        ("C-201", "{grades: [S, A], unmet_total_as: E}"),
        ("C-203", "{grades: B}"),
        ("B-450", "{income_drop: '0.30'}"),
        ("B-450", "{income_drop: -0.30}"),
        ("B-450", "{income_drop: 未定}"),
        ("B-451", "{required: []}"),
        ("B-451", "{required: [BS-99]}"),
        ("B-704", "{repay_years_over: 4, debt_ratio_over: 0.80}"),
        ("B-704", "{repay_years_over: 4, debt_ratio_over: 0.80, rising_times: 0}"),
        ("B-705", "{consecutive_periods: 1.5}"),
        ("B-706", "1.0"),
        ("B-706", "{below: 1.0, below: 2.0}"),
    ],
)
def test_005_AC_26_02_an_invalid_item_stops_only_its_number(tmp_path, x_ruleId, x_line):
    p_contextDir = makeContext(tmp_path / "context", {x_ruleId: x_line})

    assertStopped(rules.readJudgeRules(p_contextDir), [x_ruleId])


def test_005_AC_26_02_an_item_written_twice_is_not_used(tmp_path):
    p_contextDir = makeContext(tmp_path / "context")
    p_path = p_contextDir / PARAMS_FILE
    p_text = p_path.read_text(encoding="utf-8")
    p_path.write_text(f"{p_text}B-706: {{below: 2.0}}\n", encoding="utf-8")

    assertStopped(rules.readJudgeRules(p_contextDir), ["B-706"])


@pytest.mark.parametrize("x_content", [None, "C-201: [\n", "- 1\n"])
def test_005_AC_26_02_an_unreadable_params_file_stops_every_item(tmp_path, x_content):
    p_contextDir = makeContext(tmp_path / "context")
    if x_content is None:
        (p_contextDir / PARAMS_FILE).unlink()
    else:
        (p_contextDir / PARAMS_FILE).write_text(x_content, encoding="utf-8")

    assertStopped(rules.readJudgeRules(p_contextDir), ITEM_IDS)


@pytest.mark.parametrize(
    "x_row",
    [
        "",
        "本文に B-507 と書いてあるだけ",
        "| B-508 | 確認 | 別の文 |",
        "| B-507 | 確認 |  |",
        f"{SAFETY_ROW}\n{SAFETY_ROW}",
    ],
)
def test_005_SPEC_24_without_one_row_of_B_507_it_is_unreadable(tmp_path, x_row):
    p_contextDir = makeContext(tmp_path / "context", x_safetyRow=x_row)

    assertStopped(rules.readJudgeRules(p_contextDir), ["B-507"], BUFFETT_FILE)


def test_005_SPEC_24_without_the_document_B_507_is_unreadable(tmp_path):
    p_contextDir = makeContext(tmp_path / "context")
    (p_contextDir / BUFFETT_FILE).unlink()

    assertStopped(rules.readJudgeRules(p_contextDir), ["B-507"], BUFFETT_FILE)


def test_005_SPEC_18_the_repository_rule_files_have_every_item():
    # 値は利用者が書き換えるので、読めることと版だけを確かめる。
    assertStopped(rules.readJudgeRules(REPOSITORY_CONTEXT_DIR), [])
    p_versions = evaluate_rules.readRules(REPOSITORY_CONTEXT_DIR).versions
    assert p_versions[PARAMS_FILE] == "2"


# 買収基準（005-SPEC-21）。金額は百万円単位で書く。
TEN_YEARS = tuple(range(2016, 2026))


def buildProfits(x_operating=None, x_netIncome=None, x_years=TEN_YEARS):
    """{年度: 項目}。指定のない年度は、営業利益1000、当期純利益500。"""
    p_operating = {**dict.fromkeys(x_years, 1000), **(x_operating or {})}
    p_netIncome = {**dict.fromkeys(x_years, 500), **(x_netIncome or {})}
    return {
        year: {
            "operating_income": p_operating[year] * 1_000_000,
            "net_income": p_netIncome[year] * 1_000_000,
        }
        for year in x_years
    }


def judgeStability(x_dir, x_years, x_judgeChanges=None, **x_evaluation):
    p_evaluation, p_rules = buildEvaluation(x_dir / "data", x_years, **x_evaluation)
    p_contextDir = makeContext(x_dir / "judge-context", x_judgeChanges)
    p_judgeRules = rules.readJudgeRules(p_contextDir)
    return criteria.judgeStability(p_evaluation, p_rules, p_judgeRules)


def test_005_AC_32_01_no_loss_and_a_drop_of_29_9_percent_is_met(tmp_path):
    p_finding = judgeStability(tmp_path, buildProfits({2020: 701}))

    assert (p_finding.ruleId, p_finding.label) == ("#2", "安定した収益力")
    assert p_finding.status == "該当"
    assert "年で計算" not in p_finding.basis
    assert p_finding.isDraft is False


def test_005_AC_32_02_a_drop_of_exactly_30_percent_is_not_met(tmp_path):
    p_finding = judgeStability(tmp_path, buildProfits({2020: 700}))

    assert p_finding.status == "該当しない"
    assert "2020年度（30.0％減）" in p_finding.basis


def test_005_AC_32_03_a_loss_year_is_not_met(tmp_path):
    p_years = buildProfits(x_netIncome={2019: -100})

    p_finding = judgeStability(tmp_path, p_years)

    assert p_finding.status == "該当しない"
    assert "赤字の年度：2019年度（-100百万円）" in p_finding.basis


@pytest.mark.parametrize("x_oldest", [0, -10])
def test_005_AC_32_08_a_previous_year_of_zero_or_less_is_not_met(tmp_path, x_oldest):
    p_finding = judgeStability(tmp_path, buildProfits({2016: x_oldest}))

    assert p_finding.status == "該当しない"
    assert "前の年の営業利益が0以下：2016年度" in p_finding.basis


def test_005_SPEC_21_a_latest_profit_of_zero_is_a_drop_but_not_a_base(tmp_path):
    p_finding = judgeStability(tmp_path, buildProfits({2025: 0}))

    assert p_finding.status == "該当しない"
    assert "2025年度（100.0％減）" in p_finding.basis
    assert "0以下" not in p_finding.basis


def test_005_SPEC_21_only_consecutive_years_are_compared(tmp_path):
    p_years = buildProfits({2018: 1000, 2020: 100, 2021: 100, 2022: 100})
    p_years.update(buildProfits({}, x_years=(2023, 2024, 2025)))
    del p_years[2019]

    p_finding = judgeStability(tmp_path, p_years)

    assert p_finding.status == "該当"
    assert p_finding.basis.startswith("9年で計算")


@pytest.mark.parametrize(
    ("x_count", "x_status", "x_text"),
    [
        (5, "該当", "5年で計算"),
        (4, "データ不足", "値のある年度が5未満"),
    ],
)
def test_005_SPEC_21_the_number_of_years_with_values(
    tmp_path, x_count, x_status, x_text
):
    p_finding = judgeStability(tmp_path, buildProfits(x_years=TEN_YEARS[-x_count:]))

    assert p_finding.status == x_status
    assert x_text in p_finding.basis


def test_005_SPEC_21_a_year_without_net_income_is_not_counted(tmp_path):
    p_years = buildProfits(x_years=TEN_YEARS[-5:])
    del p_years[2021]["net_income"]

    assert judgeStability(tmp_path, p_years).status == "データ不足"


def test_005_SPEC_21_an_excluded_sector_is_out_of_scope(tmp_path):
    p_finding = judgeStability(tmp_path, buildProfits(), x_sector="銀行業")

    assert p_finding.status == "対象外"
    assert p_finding.basis


@pytest.mark.parametrize(
    ("x_judgeChanges", "x_ruleChanges", "x_ruleId"),
    [
        ({"B-450": None}, None, "B-450"),
        (None, {"excluded_sectors": "未定義"}, "B-306"),
        (None, {"long_years": "x"}, "common.long_years"),
        (None, {"min_long_years": "x"}, "common.min_long_years"),
    ],
)
def test_005_SPEC_21_an_unreadable_rule_is_shown(
    tmp_path, x_judgeChanges, x_ruleChanges, x_ruleId
):
    p_finding = judgeStability(
        tmp_path, buildProfits(), x_judgeChanges, x_ruleChanges=x_ruleChanges
    )

    assert p_finding.status == "ルールを読み取れない"
    assert f"context/{PARAMS_FILE}、{x_ruleId}" in p_finding.basis


@pytest.mark.parametrize(
    ("x_latest", "x_sector", "x_text"),
    [
        ({"income_before_tax": 12_345_000_000}, "卸売業", "12,345百万円"),
        ({"income_before_tax": -5_000_000}, "銀行業", "-5百万円"),
        ({}, "卸売業", "データ不足"),
    ],
)
def test_005_AC_32_05_the_size_of_profit_is_a_number_without_a_judgement(
    tmp_path, x_latest, x_sector, x_text
):
    p_years = {2024: {"income_before_tax": 1_000_000}, 2025: x_latest}
    p_evaluation, _ = buildEvaluation(tmp_path / "data", p_years, x_sector=x_sector)

    p_finding = criteria.judgeScale(p_evaluation)

    assert (p_finding.ruleId, p_finding.label) == ("#1", "利益の規模")
    assert p_finding.status == "判定なし"
    assert p_finding.basis.startswith("2025年度の税引前利益：")
    assert x_text in p_finding.basis
