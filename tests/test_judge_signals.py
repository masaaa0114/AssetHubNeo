"""005: 会社の決算の合図。"""

import pytest

from assethub.data import item_result
from assethub.judge import signals
from tests.judge_builders import buildEvaluation, buildJudgeRules

# 借金の合図が見る直近4年。
FOUR_YEARS = (2022, 2023, 2024, 2025)


def buildDebts(
    x_longDebt=1000,
    x_netIncome=500,
    x_liabilities=(1000, 1000, 1000, 1000),
    x_latest=None,
    x_changes=None,
):
    """{年度: 項目}。純資産は2000、自己株式は0で、負債の割合は負債÷2000。

    x_liabilities は FOUR_YEARS の負債。x_latest は直近の年の差し替え、
    x_changes は {年度: 差し替える項目}。
    """
    p_years = {
        year: {
            "net_income": x_netIncome,
            "total_liabilities": liabilities,
            "net_assets": 2000,
            "treasury_shares": 0,
            "long_term_borrowings": x_longDebt,
            "short_term_borrowings": 0,
            "commercial_papers": 0,
            "current_portion_of_long_term_borrowings": 0,
            "bonds": 0,
            "lease_obligations": 0,
        }
        for year, liabilities in zip(FOUR_YEARS, x_liabilities, strict=True)
    }
    p_years[2025].update(x_latest or {})
    for year, values in (x_changes or {}).items():
        p_years[year].update(values)
    return p_years


def judgeDebt(x_dir, x_years, x_judgeChanges=None, **x_evaluation):
    p_evaluation, p_rules = buildEvaluation(x_dir / "data", x_years, **x_evaluation)
    p_judgeRules = buildJudgeRules(x_dir / "judge-context", x_judgeChanges)
    return signals.judgeDebt(p_evaluation, p_rules, p_judgeRules)


@pytest.mark.parametrize(
    ("x_longDebt", "x_status", "x_text"),
    [(2000, "該当しない", "4.00年"), (2050, "該当", "4.10年")],
)
def test_005_AC_33_01_repayment_years_of_exactly_4_are_not_over(
    tmp_path, x_longDebt, x_status, x_text
):
    p_finding = judgeDebt(tmp_path, buildDebts(x_longDebt))

    assert (p_finding.ruleId, p_finding.label) == ("B-704", "借金")
    assert p_finding.status == x_status
    assert x_text in p_finding.basis
    assert p_finding.isDraft is False


def test_005_AC_33_02_a_ratio_rising_for_4_years_to_81_percent_applies(tmp_path):
    p_years = buildDebts(x_liabilities=(1580, 1600, 1610, 1620))

    p_finding = judgeDebt(tmp_path, p_years)

    assert p_finding.status == "該当"
    assert "81.0％" in p_finding.basis
    assert "2022年度 79.0％" in p_finding.basis


def test_005_AC_33_03_a_high_ratio_that_does_not_move_does_not_apply(tmp_path):
    p_years = buildDebts(x_liabilities=(1800, 1800, 1800, 1800))

    assert judgeDebt(tmp_path, p_years).status == "該当しない"


@pytest.mark.parametrize(
    ("x_liabilities", "x_status"),
    [
        ((1640, 1660, 1680, 1700), "該当"),
        ((1700, 1660, 1680, 1700), "該当しない"),
    ],
)
def test_005_AC_33_08_only_three_rises_in_a_row_apply(
    tmp_path, x_liabilities, x_status
):
    p_years = buildDebts(x_liabilities=x_liabilities)

    assert judgeDebt(tmp_path, p_years).status == x_status


@pytest.mark.parametrize("x_netIncome", [-100, 0])
def test_005_AC_33_09_debt_with_no_profit_is_over_4_years(tmp_path, x_netIncome):
    p_finding = judgeDebt(tmp_path, buildDebts(x_latest={"net_income": x_netIncome}))

    assert p_finding.status == "該当"
    assert "4年を超える" in p_finding.basis


@pytest.mark.parametrize(
    "x_netIncome", [-100, item_result.notWritten()], ids=["loss", "missing"]
)
def test_005_SPEC_22_no_long_term_debt_is_0_years(tmp_path, x_netIncome):
    p_years = buildDebts(0, x_latest={"net_income": x_netIncome})

    p_finding = judgeDebt(tmp_path, p_years)

    assert p_finding.status == "該当しない"
    assert "0.00年" in p_finding.basis


def test_005_SPEC_22_a_ratio_of_exactly_80_percent_is_not_over(tmp_path):
    p_years = buildDebts(x_liabilities=(1540, 1560, 1580, 1600))

    assert judgeDebt(tmp_path, p_years).status == "該当しない"


# 純資産＋自己株式の額が0以下の年度。
NO_CAPITAL = {"net_assets": -100, "treasury_shares": 0}


@pytest.mark.parametrize("x_year", FOUR_YEARS)
def test_005_AC_33_11_a_year_without_capital_leaves_the_rise_unknown(tmp_path, x_year):
    p_years = buildDebts(
        x_liabilities=(1640, 1660, 1680, 1700), x_changes={x_year: NO_CAPITAL}
    )

    p_finding = judgeDebt(tmp_path, p_years)

    assert p_finding.status == "データ不足"
    assert f"{x_year}年度 0.80を超える" in p_finding.basis


def test_005_SPEC_22_repayment_years_still_decide_without_capital(tmp_path):
    p_years = buildDebts(2050, x_changes={2025: NO_CAPITAL})

    assert judgeDebt(tmp_path, p_years).status == "該当"


def test_005_SPEC_22_a_low_latest_ratio_does_not_need_the_rise(tmp_path):
    p_changes = {2022: {"net_assets": item_result.notWritten()}, 2023: NO_CAPITAL}
    p_years = buildDebts(x_changes=p_changes)

    assert judgeDebt(tmp_path, p_years).status == "該当しない"


@pytest.mark.parametrize(
    "x_changes",
    [
        {2025: {"long_term_borrowings": item_result.notWritten()}},
        {2025: {"net_income": item_result.notWritten()}},
        {2025: {"net_assets": item_result.notWritten()}},
    ],
    ids=["long_debt", "net_income", "latest_ratio"],
)
def test_005_SPEC_22_missing_data_is_not_read_as_not_applying(tmp_path, x_changes):
    p_finding = judgeDebt(tmp_path, buildDebts(x_changes=x_changes))

    assert p_finding.status == "データ不足"
    assert "分からない" in p_finding.basis


def test_005_SPEC_22_a_missing_year_leaves_the_rise_unknown(tmp_path):
    p_years = buildDebts(x_liabilities=(1640, 1660, 1680, 1700))
    del p_years[2022]

    assert judgeDebt(tmp_path, p_years).status == "データ不足"


def test_005_SPEC_22_the_rise_still_decides_without_repayment_years(tmp_path):
    p_years = buildDebts(
        x_liabilities=(1640, 1660, 1680, 1700),
        x_latest={"long_term_borrowings": item_result.notWritten()},
    )

    assert judgeDebt(tmp_path, p_years).status == "該当"


def test_005_SPEC_22_only_values_to_review_are_shown_as_to_review(tmp_path):
    p_toReview = item_result.ItemResult(None, item_result.NEEDS_REVIEW)
    p_years = buildDebts(x_latest={"net_income": p_toReview})

    assert judgeDebt(tmp_path, p_years).status == "要確認"


def test_005_SPEC_22_an_excluded_sector_is_out_of_scope(tmp_path):
    p_finding = judgeDebt(tmp_path, buildDebts(2050), x_sector="銀行業")

    assert p_finding.status == "対象外"
    assert p_finding.basis


@pytest.mark.parametrize(
    ("x_judgeChanges", "x_ruleChanges", "x_ruleId"),
    [
        ({"B-704": None}, None, "B-704"),
        (None, {"excluded_sectors": "未定義"}, "B-306"),
    ],
)
def test_005_SPEC_22_an_unreadable_rule_is_shown(
    tmp_path, x_judgeChanges, x_ruleChanges, x_ruleId
):
    p_finding = judgeDebt(
        tmp_path, buildDebts(2050), x_judgeChanges, x_ruleChanges=x_ruleChanges
    )

    assert p_finding.status == "ルールを読み取れない"
    assert f"context/rules-params.yaml、{x_ruleId}" in p_finding.basis


@pytest.mark.parametrize(
    "x_line",
    [
        "{repay_years_over: 1, debt_ratio_over: 0.80, rising_times: 3}",
        "{repay_years_over: 4, debt_ratio_over: 0.40, rising_times: 1}",
    ],
    ids=["repayment_years", "ratio"],
)
def test_005_SPEC_22_the_lines_are_read_from_the_rule(tmp_path, x_line):
    # 返済年数は2年。負債の割合は、最後の1回だけ上がって50%。
    p_years = buildDebts(x_liabilities=(1000, 1000, 990, 1000))

    p_finding = judgeDebt(tmp_path, p_years, {"B-704": x_line})

    assert p_finding.status == "該当"
