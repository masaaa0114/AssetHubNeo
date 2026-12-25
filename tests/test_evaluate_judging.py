"""004: 判定（judging.py）。"""

from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

from assethub import db
from assethub.data import item_result, store
from assethub.evaluate import figures, judging, saved
from tests import evaluate_builders as builders

CODE = "80010"
YEAR = 2025
YEARS = (2021, 2022, 2023, 2024, 2025)
OPERATING_SECTION = "jppfs_cor:NetCashProvidedByUsedInOperatingActivities"
RULE_IDS = ["PL-1", "PL-2", "PL-4", "PL-5", "PL-6", "CF-3"]

# どの項目も目安を満たす値。
VALUES = {
    "net_sales": 1000,
    "gross_profit": 500,  # PL-1 は 0.5
    "sga_expenses": 100,  # PL-2 は 0.2
    "depreciation": 20,  # PL-4 は 0.04
    "operating_income": 300,
    "interest_expense": 30,  # PL-5 は 0.1
    "net_income": 250,  # PL-6 は 0.25
    "operating_cf": 300,  # CF-3 は 1.2
}


def buildYears(x_changesByYear=None, x_years=YEARS, x_values=VALUES):
    """{年度: 値}。x_changesByYear は {年度: 変える値}。値が None の項目は書かない。"""
    p_changesByYear = x_changesByYear or {}
    p_years = {}
    for year in x_years:
        p_values = {**x_values, **p_changesByYear.get(year, {})}
        p_years[year] = {
            key: value for key, value in p_values.items() if value is not None
        }
    return p_years


def judge(x_dataDir, x_valuesByYear, x_changes=None, x_rowsByYear=None):
    """保存して judgeCompany を呼び、{番号: Judgement} を返す。"""
    p_rowsByYear = x_rowsByYear or {}
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE)
        for year, values in x_valuesByYear.items():
            p_periodEnd = date(year + 1, 3, 31)
            p_rows = p_rowsByYear.get(year, ())
            builders.saveYear(p_conn, CODE, p_periodEnd, values, p_rows)
        builders.savePrices(p_conn, CODE, [builders.buildPrice(date(2026, 3, 31))])
    p_rules = builders.buildRules(x_dataDir, x_changes)
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        p_saved = saved.loadCompany(p_conn, store.load_companies(p_conn), CODE)
    with figures.exactContext():
        p_judgements = judging.judgeCompany(p_saved, p_rules, None)
    return {judgement.rule_id: judgement for judgement in p_judgements}


def buildCashRows(x_name):
    """各年度のキャッシュ・フロー計算書の、営業活動の区分の行。"""
    return {
        year: [
            builders.buildLine(
                "InterestExpensesOpeCF",
                30,
                builders.buildDocId(CODE, date(year + 1, 3, 31)),
                section=OPERATING_SECTION,
                row_name=x_name,
            )
        ]
        for year in YEARS
    }


def listReasonsAndNotes(x_judgement):
    p_figures = [figure for series in x_judgement.series for _, figure in series.points]
    return [
        *x_judgement.reasons,
        *x_judgement.notes,
        *(figure.reason for figure in p_figures if figure.reason),
    ]


def test_004_SPEC_09_judgements_are_listed_in_rule_order(tmp_path):
    p_results = judge(tmp_path, buildYears())

    assert list(p_results) == RULE_IDS
    assert [
        (result.label, result.mark, result.status, result.view)
        for result in p_results.values()
    ] == [
        ("粗利率", "○", item_result.HAS_VALUE, ("堀",)),
        ("販管費率", "○", item_result.HAS_VALUE, ("堀",)),
        ("減価償却費", "○", item_result.HAS_VALUE, ("堀",)),
        ("支払利息", "○", item_result.HAS_VALUE, ("安全", "堀")),
        ("純利益率", "○", item_result.HAS_VALUE, ("堀",)),
        ("利益の現金化", "○", item_result.HAS_VALUE, ("安全",)),
    ]


def test_004_SPEC_09_judgement_keeps_the_recent_series_and_inputs(tmp_path):
    p_years = buildYears(x_years=range(2019, 2026))

    p_results = judge(tmp_path, p_years)

    assert [result.inputs for result in p_results.values()] == [
        ("売上総利益", "売上高"),
        ("販売費及び一般管理費", "売上総利益"),
        ("減価償却費", "売上総利益"),
        ("支払利息", "営業利益"),
        ("当期純利益", "売上高"),
        ("営業CF", "当期純利益"),
    ]
    p_units = [figures.PERCENT] * 5 + [figures.TIMES]
    assert [result.series[0].unit for result in p_results.values()] == p_units
    for result in p_results.values():
        assert result.usedYears == YEARS
        assert tuple(year for year, _ in result.series[0].points) == YEARS
        assert result.result is None
        assert result.gaps == ()
    p_points = p_results["PL-1"].series[0].points
    assert [figure.value for _, figure in p_points] == [Decimal("0.5")] * 5


@pytest.mark.parametrize(
    ("x_ruleId", "x_item", "x_value", "x_mark"),
    [
        ("PL-1", "gross_profit", 400, "○"),
        ("PL-1", "gross_profit", 399, "×"),
        ("PL-2", "sga_expenses", 150, "×"),
        ("PL-2", "sga_expenses", 149, "○"),
        ("PL-4", "depreciation", 50, "×"),
        ("PL-4", "depreciation", 49, "○"),
        ("PL-5", "interest_expense", 45, "×"),
        ("PL-5", "interest_expense", 44, "○"),
        ("PL-6", "net_income", 200, "×"),
        ("PL-6", "net_income", 201, "○"),
        ("CF-3", "operating_cf", 225, "○"),
        ("CF-3", "operating_cf", 224, "×"),
    ],
)
def test_004_SPEC_09_boundaries_of_each_rule(
    tmp_path, x_ruleId, x_item, x_value, x_mark
):
    p_years = buildYears(x_values={**VALUES, x_item: x_value})

    p_results = judge(tmp_path, p_years)

    assert p_results[x_ruleId].mark == x_mark


def test_004_SPEC_09_boundary_is_compared_before_rounding(tmp_path):
    p_values = {**VALUES, "net_sales": 1_000_000, "gross_profit": 399_999}

    p_results = judge(tmp_path, buildYears(x_values=p_values))

    assert p_results["PL-1"].mark == "×"


def test_004_SPEC_09_threshold_and_years_come_from_the_rules(tmp_path):
    p_years = buildYears({2021: {"gross_profit": 700}, 2025: {"gross_profit": 700}})
    p_changes = {
        "PL-1": "{view: [堀], min: 0.60}",
        "judge_years": 3,
        "pass_years": 2,
        "border_years": 1,
    }

    p_results = judge(tmp_path, p_years, p_changes)

    # 直近3年で 60% 以上は 2025 の1年だけ。
    assert p_results["PL-1"].mark == "△"
    assert p_results["PL-1"].usedYears == (2023, 2024, 2025)


def test_004_AC_21_01_four_of_five_years_pass(tmp_path):
    p_years = buildYears({2023: {"gross_profit": 300}})

    p_results = judge(tmp_path, p_years)

    assert p_results["PL-1"].mark == "○"


def test_004_AC_21_02_three_years_are_border_and_exact_threshold_passes(tmp_path):
    p_low = {"gross_profit": 300}
    p_threeDir = tmp_path / "three"
    p_exactDir = tmp_path / "exact"
    p_threeDir.mkdir()
    p_exactDir.mkdir()

    p_three = judge(p_threeDir, buildYears({2022: p_low, 2024: p_low}))
    p_exact = judge(p_exactDir, buildYears(x_values={**VALUES, "gross_profit": 400}))

    assert p_three["PL-1"].mark == "△"
    assert p_exact["PL-1"].mark == "○"


def test_004_AC_21_03_older_years_are_not_counted(tmp_path):
    p_low = {"gross_profit": 300}
    p_years = buildYears(
        {2021: p_low, 2022: p_low, 2023: p_low}, x_years=range(2016, 2026)
    )

    p_results = judge(tmp_path, p_years)

    assert p_results["PL-1"].mark == "×"


def test_004_AC_22_16_cash_conversion_of_exactly_point_nine_in_four_years(tmp_path):
    p_values = {**VALUES, "net_income": 100, "operating_cf": 90}
    p_years = buildYears({2021: {"operating_cf": 50}}, x_values=p_values)

    p_results = judge(tmp_path, p_years)

    assert p_results["CF-3"].mark == "○"


def test_004_AC_22_17_cash_conversion_below_point_nine_in_three_years(tmp_path):
    p_values = {**VALUES, "net_income": 100, "operating_cf": 89}
    p_exact = {"operating_cf": 90}
    p_years = buildYears({2024: p_exact, 2025: p_exact}, x_values=p_values)

    p_results = judge(tmp_path, p_years)

    assert p_results["CF-3"].mark == "×"


def test_004_AC_24_01_one_missing_year_is_not_judged_as_passing(tmp_path):
    p_years = buildYears({2022: {"operating_cf": None}})

    p_results = judge(tmp_path, p_years)

    p_result = p_results["CF-3"]
    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert [(gap.label, gap.year, gap.period_end) for gap in p_result.gaps] == [
        ("営業CF", 2022, date(2023, 3, 31))
    ]
    assert p_results["PL-1"].mark == "○"


def test_004_SPEC_07_years_that_are_not_saved_are_missing(tmp_path):
    p_results = judge(tmp_path, buildYears(x_years=(2023, 2024, 2025)))

    for result in p_results.values():
        assert result.status == item_result.MISSING
        assert result.mark is None
        assert {(gap.year, gap.period_end) for gap in result.gaps} == {
            (2021, None),
            (2022, None),
        }


def test_004_AC_07_02_needs_review_value_is_neither_pass_nor_fail(tmp_path):
    p_review = item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある")
    p_years = buildYears({2023: {"net_sales": p_review}})

    p_results = judge(tmp_path, p_years)

    for ruleId in ("PL-1", "PL-6"):
        p_result = p_results[ruleId]
        assert p_result.status == item_result.NEEDS_REVIEW
        assert p_result.mark is None
        assert [(gap.label, gap.year, gap.reason) for gap in p_result.gaps] == [
            ("売上高", 2023, "候補が2つある")
        ]


def test_004_SPEC_07_missing_is_stronger_than_needs_review(tmp_path):
    p_review = item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある")
    p_years = buildYears({2022: {"net_sales": p_review}, 2024: {"net_sales": None}})

    p_results = judge(tmp_path, p_years)

    p_result = p_results["PL-1"]
    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert [(gap.year, gap.status) for gap in p_result.gaps] == [
        (2022, item_result.NEEDS_REVIEW),
        (2024, item_result.MISSING),
    ]


def test_004_AC_27_01_operating_losses_in_all_years_fail_with_reason(tmp_path):
    p_years = buildYears(x_values={**VALUES, "operating_income": -100})

    p_results = judge(tmp_path, p_years)

    p_result = p_results["PL-5"]
    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.reasons == tuple(f"{year}年度は分母が0以下" for year in YEARS)


def test_004_SPEC_10_one_year_without_positive_denominator_is_not_met(tmp_path):
    p_years = buildYears({2023: {"gross_profit": 0}})

    p_results = judge(tmp_path, p_years)

    p_result = p_results["PL-2"]
    assert p_result.mark == "○"
    assert p_result.reasons == ("2023年度は分母が0以下",)


def test_004_AC_27_03_positive_denominators_show_no_denominator_reason(tmp_path):
    p_results = judge(tmp_path, buildYears())

    for result in p_results.values():
        assert not any("分母が0以下" in text for text in listReasonsAndNotes(result))


def test_004_AC_28_01_interest_comes_from_the_cash_flow_row(tmp_path):
    p_years = buildYears(x_values={**VALUES, "interest_expense": None})

    p_results = judge(tmp_path, p_years, x_rowsByYear=buildCashRows("支払利息"))

    p_result = p_results["PL-5"]
    assert p_result.mark == "○"
    assert [figure.value for _, figure in p_result.series[0].points] == [
        Decimal("0.1")
    ] * 5


def test_004_AC_28_02_finance_costs_are_not_used_as_interest(tmp_path):
    p_years = buildYears(x_values={**VALUES, "interest_expense": None})

    p_results = judge(tmp_path, p_years, x_rowsByYear=buildCashRows("金融費用"))

    p_result = p_results["PL-5"]
    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert {gap.label for gap in p_result.gaps} == {"支払利息"}


@pytest.mark.parametrize(
    ("x_changes", "x_ruleId"),
    [
        ({"PL-1": "{view: [堀], min: '0.40'}"}, "PL-1"),
        ({"judge_years": "五"}, "common.judge_years"),
        ({"pass_years": "五"}, "common.pass_years"),
        ({"border_years": "五"}, "common.border_years"),
    ],
)
def test_004_SPEC_09_unreadable_rule_stops_the_judgement(tmp_path, x_changes, x_ruleId):
    p_results = judge(tmp_path, buildYears(), x_changes)

    p_result = p_results["PL-1"]
    assert p_result.status == figures.UNREADABLE_RULE
    assert p_result.mark is None
    assert p_result.reasons == (
        f"ルールを読み取れない（context/rules-params.yaml、{x_ruleId}）",
    )
    # 年数のルールが読めないときは、ほかの項目も止まる。番号のときはその項目だけ。
    p_expected = None if x_ruleId.startswith("common.") else "○"
    assert p_results["PL-6"].mark == p_expected
    if x_ruleId == "common.judge_years":
        assert p_result.usedYears == ()
        assert p_result.series[0].points == ()
        assert p_result.series[0].problem == p_result.reasons[0]
    else:
        assert len(p_result.series[0].points) == 5


def test_004_SPEC_09_undecided_rule_shows_only_numbers(tmp_path):
    p_changes = {"PL-1": "{view: [堀], min: 未定}"}

    p_results = judge(tmp_path, buildYears(), p_changes)

    p_result = p_results["PL-1"]
    assert p_result.status == figures.UNDECIDED
    assert p_result.mark is None
    assert p_result.gaps == ()
    assert len(p_result.series[0].points) == 5
    assert p_results["PL-6"].mark == "○"
