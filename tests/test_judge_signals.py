"""005: 会社の決算の合図。"""

from datetime import date

import pytest

from assethub.data import item_result
from assethub.judge import qualitative, signals
from tests import evaluate_builders
from tests.judge_builders import buildAssessment, buildEvaluation, buildJudgeRules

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


# 1ドル・テストが使う5年。
FIVE_YEARS = (2021, 2022, 2023, 2024, 2025)


def judgeAll(x_dir, x_years, x_assessment=None, x_judgeChanges=None, **x_evaluation):
    """{番号: Finding}。"""
    p_evaluation, p_rules = buildEvaluation(x_dir / "data", x_years, **x_evaluation)
    p_judgeRules = buildJudgeRules(x_dir / "judge-context", x_judgeChanges)
    p_findings = signals.judgeSignals(p_evaluation, x_assessment, p_rules, p_judgeRules)
    return {each.ruleId: each for each in p_findings}


def buildRetained(x_retained, x_dividends=-100, x_changes=None):
    """{年度: 項目}。x_retained は、2025年度で終わる利益剰余金の並び。"""
    p_first = 2026 - len(x_retained)
    p_years = {
        year: {"retained_earnings": retained, "dividends_paid": x_dividends}
        for year, retained in enumerate(x_retained, start=p_first)
    }
    for year, values in (x_changes or {}).items():
        p_years[year].update(values)
    return p_years


def judgeDollar(x_dir, x_lastClose, x_netIncome=1100, x_years=FIVE_YEARS, **x_others):
    """外の株数は100、年度末の終値は最後の年だけ x_lastClose（ほかは100円）。

    内部留保は毎年、当期純利益−配当100。5年なら、古い年を除く4年分を足す。
    """
    p_values = {
        "shares_issued": 110,
        "treasury_share_count": 10,
        "net_income": x_netIncome,
        "dividends_paid": -100,
    }
    p_years = {year: dict(p_values) for year in x_years}
    p_closes = ["100"] * (len(x_years) - 1) + [x_lastClose]
    p_prices = [
        evaluate_builders.buildPrice(date(year + 1, 3, 31), close)
        for year, close in zip(x_years, p_closes, strict=True)
    ]
    return judgeAll(x_dir, p_years, x_prices=p_prices, **x_others)["B-706"]


def buildSavedAssessment(x_confirmed=None, x_draft=None):
    return qualitative.Assessment(
        code="1001",
        name="架空商事",
        status="draft" if x_confirmed is None else "confirmed",
        updatedAt="",
        confirmedAt="",
        confirmedPeriodEnd="",
        draft=x_draft,
        confirmed=x_confirmed,
    )


def test_005_SPEC_22_the_five_signals_are_in_order(tmp_path):
    p_findings = judgeAll(tmp_path, buildRetained((1000, 1100, 1200)))

    assert list(p_findings) == ["B-703", "B-704", "B-705", "B-706", "B-707"]
    assert all(each.label and each.basis for each in p_findings.values())


def test_005_AC_19_02_signals_without_numbers_are_not_read_as_not_applying(tmp_path):
    p_findings = judgeAll(tmp_path, {2025: {}})

    for ruleId in ("B-704", "B-705", "B-706"):
        assert p_findings[ruleId].status == "データ不足"


@pytest.mark.parametrize(
    ("x_lastClose", "x_status", "x_text"),
    [("139.6", "該当", "0.99倍"), ("140", "該当しない", "1.00倍")],
)
def test_005_AC_33_04_a_dollar_test_under_1_applies(
    tmp_path, x_lastClose, x_status, x_text
):
    p_finding = judgeDollar(tmp_path, x_lastClose)

    assert p_finding.status == x_status
    assert f"{x_text}（5年）" in p_finding.basis
    assert p_finding.isDraft is False


def test_005_AC_33_05_growing_retained_earnings_do_not_apply(tmp_path):
    p_finding = judgeAll(tmp_path, buildRetained((1000, 1100, 1200, 1300)))["B-705"]

    assert p_finding.status == "該当しない"
    assert "2025年度" in p_finding.basis
    assert "2024年度" in p_finding.basis


def test_005_AC_33_06_two_drops_larger_than_dividends_apply(tmp_path):
    p_years = buildRetained((1_000_000_000, 800_000_000, 600_000_000), -100_000_000)

    p_finding = judgeAll(tmp_path, p_years)["B-705"]

    assert p_finding.status == "該当"
    assert "利益剰余金の減少額 200百万円" in p_finding.basis
    assert "配当の支払額 100百万円" in p_finding.basis


@pytest.mark.parametrize(
    "x_retained", [(1000, 900, 700), (1000, 800, 700)], ids=["older", "latest"]
)
def test_005_AC_33_07_a_drop_equal_to_the_dividends_does_not_count(
    tmp_path, x_retained
):
    p_findings = judgeAll(tmp_path, buildRetained(x_retained))

    assert p_findings["B-705"].status == "該当しない"


def test_005_SPEC_22_only_drops_up_to_the_latest_year_count(tmp_path):
    p_findings = judgeAll(tmp_path, buildRetained((1000, 800, 600, 700)))

    assert p_findings["B-705"].status == "該当しない"


@pytest.mark.parametrize(("x_periods", "x_status"), [(1, "該当"), (3, "該当しない")])
def test_005_SPEC_22_the_periods_are_read_from_the_rule(tmp_path, x_periods, x_status):
    p_changes = {"B-705": f"{{consecutive_periods: {x_periods}}}"}
    p_years = buildRetained((1000, 1100, 900, 700) if x_periods == 3 else (900, 700))

    p_findings = judgeAll(tmp_path, p_years, x_judgeChanges=p_changes)

    assert p_findings["B-705"].status == x_status


@pytest.mark.parametrize(
    ("x_changes", "x_status"),
    [
        ({2023: {"retained_earnings": item_result.notWritten()}}, "データ不足"),
        ({2025: {"dividends_paid": item_result.notWritten()}}, "データ不足"),
        (
            {
                2025: {
                    "dividends_paid": item_result.ItemResult(
                        None, item_result.NEEDS_REVIEW
                    )
                }
            },
            "要確認",
        ),
    ],
    ids=["retained", "dividends", "review"],
)
def test_005_SPEC_22_an_unknown_drop_is_not_read_as_not_applying(
    tmp_path, x_changes, x_status
):
    p_years = buildRetained((1000, 800, 600), x_changes=x_changes)

    assert judgeAll(tmp_path, p_years)["B-705"].status == x_status


@pytest.mark.parametrize(
    "x_changes",
    [
        # もう片方の年が「減った年」でないと分かる。
        {2023: {"retained_earnings": item_result.notWritten()}, 2025: {}},
        # 増えた年は、配当が分からなくても「減った年」ではない。
        {2025: {"dividends_paid": item_result.notWritten()}},
    ],
    ids=["other_year", "increase"],
)
def test_005_SPEC_22_a_known_year_without_a_drop_decides(tmp_path, x_changes):
    p_years = buildRetained((1000, 800, 900), x_changes=x_changes)

    assert judgeAll(tmp_path, p_years)["B-705"].status == "該当しない"


@pytest.mark.parametrize("x_netIncome", [100, -100], ids=["zero", "negative"])
def test_005_AC_33_10_no_retained_profit_is_uncomputable(tmp_path, x_netIncome):
    p_finding = judgeDollar(tmp_path, "200", x_netIncome)

    assert p_finding.status == "計算できない"


def test_005_SPEC_22_a_dollar_test_of_under_5_years_is_missing(tmp_path):
    p_finding = judgeDollar(tmp_path, "100", x_years=FIVE_YEARS[1:])

    assert p_finding.status == "データ不足"


def test_005_SPEC_22_the_dollar_line_is_read_from_the_rule(tmp_path):
    p_changes = {"B-706": "{below: 2.0}"}

    p_finding = judgeDollar(tmp_path, "140", x_judgeChanges=p_changes)

    assert p_finding.status == "該当"


@pytest.mark.parametrize(
    ("x_judgeChanges", "x_ruleChanges", "x_ruleId"),
    [
        ({"B-706": None}, None, "B-706"),
        (None, {"CF-4": "{view: [配分]}"}, "CF-4"),
    ],
)
def test_005_SPEC_22_an_unreadable_dollar_rule_is_shown(
    tmp_path, x_judgeChanges, x_ruleChanges, x_ruleId
):
    p_finding = judgeDollar(
        tmp_path, "100", x_judgeChanges=x_judgeChanges, x_ruleChanges=x_ruleChanges
    )

    assert p_finding.status == "ルールを読み取れない"
    assert x_ruleId in p_finding.basis


def test_005_SPEC_22_an_unreadable_retained_rule_stops_only_that_signal(tmp_path):
    p_years = buildRetained((1000, 800, 600))

    p_findings = judgeAll(tmp_path, p_years, x_judgeChanges={"B-705": None})

    assert p_findings["B-705"].status == "ルールを読み取れない"
    assert "B-705" in p_findings["B-705"].basis
    assert p_findings["B-704"].status != "ルールを読み取れない"


def test_005_SPEC_22_an_excluded_sector_has_no_number_signals(tmp_path):
    p_assessment = buildSavedAssessment(buildAssessment())

    p_findings = judgeAll(
        tmp_path, buildRetained((1000, 800, 600)), p_assessment, x_sector="銀行業"
    )

    for ruleId in ("B-704", "B-705", "B-706"):
        assert p_findings[ruleId].status == "対象外"
    assert p_findings["B-703"].status == "該当しない"
    assert p_findings["B-707"].status == "該当"


def test_005_SPEC_22_the_confirmed_content_is_shown(tmp_path):
    p_confirmed = buildAssessment()
    p_confirmed["signals"]["B-703"] = {"applies": "該当", "basis": "確定の根拠"}
    p_assessment = buildSavedAssessment(p_confirmed, buildAssessment())

    p_finding = judgeAll(tmp_path, {2025: {}}, p_assessment)["B-703"]

    assert (p_finding.status, p_finding.basis) == ("該当", "確定の根拠")
    assert p_finding.isDraft is False


def test_005_SPEC_22_an_unconfirmed_draft_is_marked(tmp_path):
    p_assessment = buildSavedAssessment(x_draft=buildAssessment())

    p_findings = judgeAll(tmp_path, {2025: {}}, p_assessment)

    assert p_findings["B-703"].status == "該当しない"
    assert p_findings["B-707"].status == "該当"
    for ruleId in ("B-703", "B-707"):
        assert p_findings[ruleId].basis == "架空の根拠"
        assert p_findings[ruleId].isDraft is True


@pytest.mark.parametrize(
    "x_assessment",
    [
        None,
        buildSavedAssessment(),
        buildSavedAssessment(x_draft={"signals": {"B-703": {"applies": "不明"}}}),
    ],
    ids=["no_file", "no_draft", "broken_draft"],
)
def test_005_SPEC_22_without_a_draft_it_says_so(tmp_path, x_assessment):
    p_findings = judgeAll(tmp_path, {2025: {}}, x_assessment)

    for ruleId in ("B-703", "B-707"):
        assert p_findings[ruleId].status == "下書きなし"
        assert p_findings[ruleId].isDraft is False
