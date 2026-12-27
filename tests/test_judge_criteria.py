"""005: 区分、買収基準、合図のルールの読み取りと、会社の買収基準。"""

from decimal import Decimal
from pathlib import Path

import pytest

from assethub.evaluate import rules as evaluate_rules
from assethub.judge import rules
from tests.judge_builders import JUDGE_RULE_LINES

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
