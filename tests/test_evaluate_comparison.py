"""004: 同じ業種の比較（comparison.py）。"""

from contextlib import closing
from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext

import pytest

from assethub import db
from assethub.data import item_result, store
from assethub.data.items import ITEMS
from assethub.evaluate import comparison, evaluation, figures, rules, saved
from tests import evaluate_builders as builders

SECTOR = "非鉄金属"
CODES = ("58010", "58020", "58030", "50160")
OKU = 100_000_000
# 2016〜2025年度。
YEARS = tuple(range(2016, 2026))
RECENT_YEARS = YEARS[-5:]
LATEST_DAY = date(2026, 12, 24)

# 毎年の値。ROE 10%、粗利率 40%、営業利益率 20%、純利益率 10%。
BASE_VALUES = {
    "net_sales": 1000 * OKU,
    "gross_profit": 400 * OKU,
    "operating_income": 200 * OKU,
    "net_income": 100 * OKU,
    "dividends_paid": 0,
    "equity": 1000 * OKU,
    "net_assets": 1000 * OKU,
    "treasury_shares": 0,
    "total_liabilities": 500 * OKU,
    "cash_and_deposits": 150 * OKU,
    "securities": 50 * OKU,
    "short_term_borrowings": 100 * OKU,
    "commercial_papers": 0,
    "current_portion_of_long_term_borrowings": 0,
    "long_term_borrowings": 0,
    "bonds": 0,
    "lease_obligations": 0,
    "shares_issued": 100_000_000,
    "treasury_share_count": 0,
    "operating_cf": 150 * OKU,
    "investing_cf": -30 * OKU,
}

LABELS = (
    "ROE",
    "粗利率",
    "営業利益率",
    "純利益率",
    "負債の重さ",
    "利益の伸び",
    "利益の安定",
    "現金を生む力",
    "割安度",
)


def everyYear(x_values):
    """全部の年度で BASE_VALUES から x_values に変える。"""
    return {year: x_values for year in YEARS}


def unchanged(x_codes):
    """どの値も BASE_VALUES のままの会社。"""
    return {code: {} for code in x_codes}


def evaluateSector(
    x_dataDir,
    x_companies,
    x_closes=None,
    x_ruleChanges=None,
    x_years=None,
    x_standards=None,
    x_decemberCodes=(),
    x_priceDays=None,
    x_hasYearEndPrices=False,
):
    """x_companies の順の Evaluation の組と、Rules。

    x_companies は {証券コード: {年度: BASE_VALUES から変える値}}。
    x_closes は {証券コード: 最新の終値}、x_years は {証券コード: 保存する年度}。
    x_standards は {証券コード: 会計基準}、x_priceDays は {証券コード: 最新の取引日}。
    x_decemberCodes の会社は12月決算、ほかは3月決算。
    x_hasYearEndPrices なら、毎年の3月末にも終値 1,000円の株価を保存する。
    """
    with builders.openSavedDb(x_dataDir) as p_conn:
        for code, byYear in x_companies.items():
            builders.saveCompany(p_conn, code, x_sector=SECTOR)
            p_standard = (x_standards or {}).get(code, "日本基準")
            for year in (x_years or {}).get(code, YEARS):
                p_values = {**BASE_VALUES, **byYear.get(year, {})}
                p_periodEnd = date(year + 1, 3, 31)
                if code in x_decemberCodes:
                    p_periodEnd = date(year, 12, 31)
                builders.saveYear(
                    p_conn, code, p_periodEnd, p_values, x_standard=p_standard
                )
            p_close = (x_closes or {}).get(code, "1000")
            p_day = (x_priceDays or {}).get(code, LATEST_DAY)
            p_prices = [builders.buildPrice(p_day, p_close)]
            if x_hasYearEndPrices:
                p_prices += [
                    builders.buildPrice(date(year + 1, 3, 31)) for year in YEARS
                ]
            builders.savePrices(p_conn, code, p_prices)
    builders.writeComparisonDocument(x_dataDir)
    p_rules = builders.buildRules(x_dataDir, x_ruleChanges)
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        p_list = store.load_companies(p_conn)
        p_saved = [saved.loadCompany(p_conn, p_list, code) for code in x_companies]
    p_evaluations = tuple(
        evaluation.evaluateCompany(company, p_rules, None) for company in p_saved
    )
    return p_evaluations, p_rules


def compare(x_dataDir, x_companies, **x_options):
    p_evaluations, p_rules = evaluateSector(x_dataDir, x_companies, **x_options)
    return comparison.compareSector(p_evaluations, {}, p_rules)


def getColumn(x_comparison, x_label):
    return next(column for column in x_comparison.columns if column.label == x_label)


def getValues(x_figures):
    """{証券コード: 値}。全部に値があること。"""
    for figure in x_figures.values():
        assert figure.status == item_result.HAS_VALUE
        assert type(figure.value) is Decimal
    return {code: figure.value for code, figure in x_figures.items()}


def byCode(*x_values):
    """CODES の順の値から {証券コード: 値}。"""
    return dict(zip(CODES, x_values, strict=False))


def withFairPrice(x_evaluation, x_price):
    p_fair = figures.Figure(Decimal(x_price), item_result.HAS_VALUE)
    p_valuation = replace(x_evaluation.valuation, fair=p_fair)
    return replace(x_evaluation, valuation=p_valuation)


def makeRoeCompanies(*x_profits):
    """自己資本が 1000億円で、毎年の当期純利益（億円）が x_profits の会社。"""
    return {
        code: everyYear({"net_income": profit * OKU})
        for code, profit in zip(CODES, x_profits, strict=False)
    }


def test_004_AC_13_01_median_rank_and_difference_of_four_companies(tmp_path):
    p_result = compare(tmp_path, makeRoeCompanies(100, 200, 300, 400))

    p_column = getColumn(p_result, "ROE")
    assert p_result.sector == SECTOR
    assert p_column.problem is None
    assert p_column.median.value == Decimal("0.25")
    assert p_column.ranks == byCode(4, 3, 2, 1)
    assert getValues(p_column.differences) == byCode(
        Decimal("-0.15"), Decimal("-0.05"), Decimal("0.05"), Decimal("0.15")
    )


def test_004_AC_13_03_two_companies_are_ranked_around_their_mean(tmp_path):
    p_result = compare(tmp_path, makeRoeCompanies(100, 200))

    p_column = getColumn(p_result, "ROE")
    assert p_column.ranks == byCode(1 + 1, 1)
    assert p_column.median.value == Decimal("0.15")


def test_004_AC_30_01_cheaper_price_ranks_higher(tmp_path):
    p_evaluations, p_rules = evaluateSector(
        tmp_path,
        unchanged(CODES),
        x_closes=byCode("500", "800", "1000", "1200"),
    )
    p_evaluations = tuple(withFairPrice(each, "1000") for each in p_evaluations)

    p_column = getColumn(comparison.compareSector(p_evaluations, {}, p_rules), "割安度")

    assert getValues(p_column.values) == byCode(
        Decimal("0.5"), Decimal("0.2"), Decimal(0), Decimal("-0.2")
    )
    assert p_column.ranks == byCode(1, 2, 3, 4)
    assert p_column.median.value == Decimal("0.1")


def test_004_AC_30_02_company_without_the_discount_is_left_out(tmp_path):
    p_noSecurities = {YEARS[-1]: {"securities": item_result.notWritten()}}
    p_evaluations, p_rules = evaluateSector(
        tmp_path,
        {**unchanged(CODES), CODES[3]: p_noSecurities},
        x_closes=byCode("500", "800", "1200", "100"),
    )
    p_evaluations = (
        *(withFairPrice(each, "1000") for each in p_evaluations[:3]),
        p_evaluations[3],
    )

    p_column = getColumn(comparison.compareSector(p_evaluations, {}, p_rules), "割安度")

    p_left = p_column.values[CODES[3]]
    assert p_left.status == item_result.MISSING
    assert p_left.reason
    assert [gap.label for gap in p_left.gaps] == ["有価証券"]
    assert p_column.ranks == byCode(1, 2, 3)
    assert p_column.median.value == Decimal("0.2")
    assert CODES[3] not in p_column.differences


def test_004_SPEC_30_values_of_every_column(tmp_path):
    # 直近5年の外の年度は、平均に使わない。
    p_byYear = {year: {"gross_profit": 900 * OKU} for year in YEARS[:5]}
    p_byYear |= {
        year: {"gross_profit": share * OKU}
        for year, share in zip(RECENT_YEARS, (100, 200, 300, 400, 500), strict=True)
    }
    p_evaluations, p_rules = evaluateSector(
        tmp_path, {CODES[0]: p_byYear, CODES[1]: {}}
    )

    p_result = comparison.compareSector(p_evaluations, {}, p_rules)

    assert tuple(column.label for column in p_result.columns) == LABELS
    assert tuple(column.unit for column in p_result.columns) == (
        *[figures.PERCENT] * 6,
        figures.COUNT,
        *[figures.PERCENT] * 2,
    )
    p_values = {
        column.label: column.values[CODES[0]].value for column in p_result.columns
    }
    p_fair = p_evaluations[0].valuation.fair.value
    with figures.exactContext():
        p_discount = (p_fair - 1000) / p_fair
    assert p_values == {
        "ROE": Decimal("0.1"),
        "粗利率": Decimal("0.3"),
        "営業利益率": Decimal("0.2"),
        "純利益率": Decimal("0.1"),
        "負債の重さ": Decimal("0.5"),
        "利益の伸び": Decimal(0),
        "利益の安定": Decimal(0),
        "現金を生む力": Decimal("0.12"),
        "割安度": p_discount,
    }


def test_004_SPEC_30_same_values_share_the_rank_and_the_next_is_skipped(tmp_path):
    p_result = compare(tmp_path, makeRoeCompanies(400, 300, 300, 100))

    assert getColumn(p_result, "ROE").ranks == byCode(1, 2, 2, 4)


def test_004_SPEC_30_lighter_debt_and_fewer_losses_rank_higher(tmp_path):
    p_companies = {
        CODES[0]: {
            **everyYear({"total_liabilities": 900 * OKU}),
            YEARS[0]: {"net_income": -1 * OKU},
            YEARS[1]: {"net_income": -1 * OKU},
        },
        CODES[1]: everyYear({"total_liabilities": 300 * OKU}),
        # 利益が0の年度は、赤字に数えない。
        CODES[2]: {
            **everyYear({"total_liabilities": 600 * OKU}),
            YEARS[0]: {"net_income": -1 * OKU},
            YEARS[1]: {"net_income": 0},
        },
    }

    p_result = compare(tmp_path, p_companies)

    p_debt = getColumn(p_result, "負債の重さ")
    assert p_debt.ranks == byCode(3, 1, 2)
    p_losses = getColumn(p_result, "利益の安定")
    assert getValues(p_losses.values) == byCode(Decimal(2), Decimal(0), Decimal(1))
    assert p_losses.ranks == byCode(3, 1, 2)


def test_004_SPEC_30_denominator_not_positive_leaves_the_column(tmp_path):
    p_companies = makeRoeCompanies(100, 200, 300)
    p_companies[CODES[2]] = {
        **p_companies[CODES[2]],
        2023: {"equity": 0},
    }

    p_column = getColumn(compare(tmp_path, p_companies), "ROE")

    p_left = p_column.values[CODES[2]]
    assert p_left.status == figures.UNCOMPUTABLE
    assert p_left.reason == "2023年度は分母が0以下"
    assert p_column.ranks == byCode(2, 1)
    assert p_column.median.value == Decimal("0.15")


def test_004_SPEC_30_company_without_growth_leaves_the_column(tmp_path):
    p_losses = {year: {"net_income": -10 * OKU} for year in YEARS[:3]}

    p_column = getColumn(
        compare(tmp_path, {CODES[0]: {}, CODES[1]: {}, CODES[2]: p_losses}),
        "利益の伸び",
    )

    p_left = p_column.values[CODES[2]]
    assert p_left.status == figures.UNCOMPUTABLE
    assert p_left.reason == "3年の平均が0以下"
    assert p_column.ranks == byCode(1, 1)


def test_004_SPEC_30_column_with_one_value_has_nothing_to_compare(tmp_path):
    p_noSales = everyYear({"net_sales": item_result.notWritten()})

    p_column = getColumn(
        compare(tmp_path, {CODES[0]: {}, CODES[1]: p_noSales}), "純利益率"
    )

    assert p_column.problem == "比べる相手がない"
    assert p_column.ranks == {}
    assert p_column.differences == {}
    assert p_column.median.value is None
    assert p_column.median.reason == "比べる相手がない"
    assert p_column.values[CODES[0]].value == Decimal("0.1")
    assert p_column.values[CODES[1]].status == item_result.MISSING


def test_004_SPEC_30_losses_are_counted_in_the_saved_long_years(tmp_path):
    p_companies = {code: {} for code in CODES[:3]}
    p_years = {CODES[1]: YEARS[-7:], CODES[2]: YEARS[-4:]}

    p_column = getColumn(compare(tmp_path, p_companies, x_years=p_years), "利益の安定")

    assert p_column.values[CODES[0]].notes == ()
    assert p_column.values[CODES[1]].notes == ("7年で計算",)
    p_left = p_column.values[CODES[2]]
    assert p_left.status == item_result.MISSING
    assert p_left.reason == "値のある年度が5未満"
    assert {gap.year for gap in p_left.gaps} == set(YEARS[:-4])
    assert p_column.ranks == byCode(1, 1)


def test_004_SPEC_30_no_year_to_average_is_missing(tmp_path):
    # border_years は pass_years より小さくできないので、判定のルールは読めない。
    p_changes = {"judge_years": "0", "pass_years": "0", "border_years": "0"}

    p_result = compare(tmp_path, makeRoeCompanies(100, 200), x_ruleChanges=p_changes)

    p_column = getColumn(p_result, "ROE")
    assert p_column.values[CODES[0]].status == item_result.MISSING
    assert p_column.problem == "比べる相手がない"


def test_004_SPEC_30_company_without_a_price_rule_has_no_discount(tmp_path):
    p_result = compare(tmp_path, unchanged(CODES[:2]), x_ruleChanges={"B-501": "{}"})

    p_column = getColumn(p_result, "割安度")
    assert p_column.values[CODES[0]].status == figures.UNREADABLE_RULE
    assert p_column.ranks == {}


def test_004_SPEC_30_values_are_calculated_with_34_digits(tmp_path):
    p_evaluations, p_rules = evaluateSector(tmp_path, makeRoeCompanies(100, 200))
    p_evaluations = (
        p_evaluations[0],
        withFairPrice(p_evaluations[1], "3000"),
    )

    with localcontext(prec=5):
        p_result = comparison.compareSector(p_evaluations, {}, p_rules)

    p_discount = getColumn(p_result, "割安度").values[CODES[1]].value
    assert p_discount == Decimal("0." + "6" * 33 + "7")


# 直近5年の平均を使う列。
AVERAGED_LABELS = ("ROE", "粗利率", "営業利益率", "純利益率", "現金を生む力")
# 会計基準の印がある会社に「そのまま比べられない」を付ける列。
STANDARD_LABELS = ("ROE", "粗利率", "営業利益率")


def getColumnMarks(x_comparison):
    """{列の名前: 印}。印のある列だけ。"""
    return {
        column.label: column.marks for column in x_comparison.columns if column.marks
    }


def makeShortCompanies(x_count):
    """CODES の4社と、CODES[3] だけ直近 x_count 年度を保存する指定。"""
    return unchanged(CODES), {CODES[3]: YEARS[-x_count:]}


def assertNotRanked(x_column, x_reason):
    """列の全体で、順位、中央値、差を出していない。"""
    assert x_column.problem == x_reason
    assert x_column.ranks == {}
    assert x_column.differences == {}
    assert x_column.median.value is None
    assert x_column.median.status == figures.UNREADABLE_RULE
    assert x_column.median.reason == x_reason


def test_004_AC_14_01_different_accounting_standard_is_marked(tmp_path):
    p_result = compare(tmp_path, unchanged(CODES), x_standards={CODES[3]: "IFRS"})

    assert p_result.marks == {CODES[3]: ("会計基準が違う",)}
    assert getColumnMarks(p_result) == {
        label: {CODES[3]: ("そのまま比べられない",)} for label in STANDARD_LABELS
    }
    # 注意を付けても、順位は出す。
    for label in STANDARD_LABELS:
        assert getColumn(p_result, label).ranks == byCode(1, 1, 1, 1)


def test_004_AC_14_02_same_standard_and_month_have_no_mark(tmp_path):
    p_result = compare(tmp_path, unchanged(CODES))

    assert p_result.marks == {}
    assert getColumnMarks(p_result) == {}


def test_004_AC_14_03_different_fiscal_month_is_marked(tmp_path):
    p_result = compare(tmp_path, unchanged(CODES), x_decemberCodes=(CODES[1],))

    assert p_result.marks == {CODES[1]: ("決算月が違う",)}
    assert getColumnMarks(p_result) == {}


def test_004_SPEC_32_every_company_is_marked_when_the_numbers_are_equal(tmp_path):
    p_result = compare(
        tmp_path,
        unchanged(CODES),
        x_standards={CODES[0]: "IFRS", CODES[1]: "IFRS"},
        x_decemberCodes=(CODES[0], CODES[2]),
    )

    assert p_result.marks == byCode(*[("会計基準が違う", "決算月が違う")] * 4)
    assert getColumn(p_result, "ROE").marks == byCode(*[("そのまま比べられない",)] * 4)


def test_004_AC_15_01_same_price_day_lists_the_included_companies(tmp_path):
    p_result = compare(tmp_path, unchanged(CODES))

    assert p_result.included == CODES
    assert p_result.dropped == {}
    assert p_result.marks == {}


def test_004_AC_15_02_older_price_is_marked_with_its_date(tmp_path):
    p_result = compare(
        tmp_path, unchanged(CODES), x_priceDays={CODES[2]: date(2026, 12, 21)}
    )

    assert p_result.marks == {CODES[2]: ("株価の日付が古い（2026-12-21）",)}
    # 印を付けても、順位には入れる。
    assert CODES[2] in getColumn(p_result, "割安度").ranks


def test_004_AC_15_03_failed_company_is_listed_with_the_reason(tmp_path):
    p_evaluations, p_rules = evaluateSector(tmp_path, unchanged(CODES[:2]))
    p_dropped = {CODES[2]: "保存した財務がない"}

    p_result = comparison.compareSector(p_evaluations, p_dropped, p_rules)

    assert p_result.included == CODES[:2]
    assert p_result.dropped == p_dropped
    assert getColumn(p_result, "ROE").ranks == byCode(1, 1)


def test_004_AC_30_03_three_years_are_ranked_by_the_average_of_three(tmp_path):
    p_companies, p_years = makeShortCompanies(3)
    p_companies[CODES[3]] = {
        year: {"net_income": profit * OKU}
        for year, profit in zip(YEARS[-3:], (100, 200, 600), strict=True)
    }

    p_result = compare(tmp_path, p_companies, x_years=p_years)

    for label in AVERAGED_LABELS:
        p_column = getColumn(p_result, label)
        assert p_column.values[CODES[3]].notes == ("3年の値",)
        assert p_column.values[CODES[0]].notes == ()
        assert CODES[3] in p_column.ranks
        assert CODES[3] in p_column.differences
    p_returns = getColumn(p_result, "ROE")
    assert p_returns.values[CODES[3]].value == Decimal("0.3")
    assert p_returns.ranks == byCode(2, 2, 2, 1)


def test_004_AC_30_04_three_years_do_not_change_the_company_result(tmp_path):
    p_companies, p_years = makeShortCompanies(3)
    p_evaluations, p_rules = evaluateSector(tmp_path, p_companies, x_years=p_years)

    p_result = comparison.compareSector(p_evaluations, {}, p_rules)

    p_short = p_evaluations[3]
    p_judgements = {each.rule_id: each for each in p_short.judgements}
    assert p_judgements["PL-1"].status == item_result.MISSING
    p_prices = (p_short.valuation.fair, p_short.valuation.tentative)
    for price in (*p_prices, p_short.valuation.main):
        assert price.status == item_result.MISSING
    for label in ("利益の伸び", "利益の安定", "割安度"):
        p_column = getColumn(p_result, label)
        assert CODES[3] not in p_column.ranks
        assert p_column.values[CODES[3]].reason
        assert CODES[0] in p_column.ranks


def test_004_AC_30_05_two_years_leave_the_averaged_columns(tmp_path):
    p_companies, p_years = makeShortCompanies(2)

    p_result = compare(tmp_path, p_companies, x_years=p_years)

    for label in AVERAGED_LABELS:
        p_column = getColumn(p_result, label)
        p_left = p_column.values[CODES[3]]
        assert p_left.status == item_result.MISSING
        assert p_left.reason == "3年分の値がない"
        assert {gap.year for gap in p_left.gaps} == {YEARS[-3]}
        assert p_column.ranks == byCode(1, 1, 1)


def test_004_SPEC_31_denominator_not_positive_in_three_years_leaves(tmp_path):
    p_companies, p_years = makeShortCompanies(3)
    p_companies[CODES[3]] = {YEARS[-1]: {"equity": 0}}

    p_column = getColumn(compare(tmp_path, p_companies, x_years=p_years), "ROE")

    p_left = p_column.values[CODES[3]]
    assert p_left.status == figures.UNCOMPUTABLE
    assert p_left.reason == "2025年度は分母が0以下"
    assert CODES[3] not in p_column.ranks


def test_004_SPEC_31_unreadable_fallback_years_stops_only_the_substitute(tmp_path):
    p_companies, p_years = makeShortCompanies(3)

    p_result = compare(
        tmp_path,
        p_companies,
        x_years=p_years,
        x_ruleChanges={"fallback_years": "0"},
    )

    p_column = getColumn(p_result, "ROE")
    p_left = p_column.values[CODES[3]]
    assert p_left.status == figures.UNREADABLE_RULE
    assert p_left.reason == (
        "ルールを読み取れない（context/rules-params.yaml、common.fallback_years）"
    )
    assert p_column.problem is None
    assert p_column.ranks == byCode(1, 1, 1)


@pytest.mark.parametrize(
    ("x_changes", "x_ruleId", "x_labels"),
    [
        ({"judge_years": "x"}, "common.judge_years", AVERAGED_LABELS),
        (
            {"long_years": "x"},
            "common.long_years",
            ("利益の伸び", "利益の安定", "割安度"),
        ),
        (
            {"min_long_years": "x"},
            "common.min_long_years",
            ("利益の伸び", "利益の安定", "割安度"),
        ),
        ({"average_years": "0"}, "common.average_years", ("利益の伸び", "割安度")),
        ({"excluded_sectors": "{}"}, "B-306", LABELS),
        ({"B-501": "{}"}, "B-501", ("割安度",)),
        ({"bond_yield": "{value: x, date: }"}, "B-501", ("割安度",)),
    ],
)
def test_004_SPEC_31_unreadable_rule_stops_the_ranking_in_its_range(
    tmp_path, x_changes, x_ruleId, x_labels
):
    p_result = compare(tmp_path, unchanged(CODES[:2]), x_ruleChanges=x_changes)

    p_reason = f"ルールを読み取れない（context/rules-params.yaml、{x_ruleId}）"
    for column in p_result.columns:
        if column.label in x_labels:
            assertNotRanked(column, p_reason)
        else:
            assert column.problem is None
            assert column.ranks == byCode(1, 1)
    assert p_result.included == CODES[:2]


def test_004_SPEC_33_unreadable_comparison_version_stops_every_ranking(tmp_path):
    evaluateSector(tmp_path, unchanged(CODES[:2]))
    (tmp_path / rules.COMPARISON_FILE).write_text("---\n---\n", encoding="utf-8")
    p_rules = rules.readRules(tmp_path)
    with closing(db.connectReadOnly(tmp_path / "assethub.db")) as p_conn:
        p_list = store.load_companies(p_conn)
        p_evaluations = tuple(
            evaluation.evaluateCompany(
                saved.loadCompany(p_conn, p_list, code), p_rules, None
            )
            for code in CODES[:2]
        )

    p_result = comparison.compareSector(p_evaluations, {}, p_rules)

    for column in p_result.columns:
        assertNotRanked(column, "版を読み取れない（context/rules-comparison.md）")
        assert column.values[CODES[0]].status == item_result.HAS_VALUE
    # 財務の判定と価格は止めない。
    for each in p_evaluations:
        assert each.valuation.fair.status == item_result.HAS_VALUE
        assert all(
            judgement.status != figures.UNREADABLE_RULE for judgement in each.judgements
        )


# BASE_VALUES と合わせると、45項目の全部に値がある。
FULL_VALUES = {
    **dict.fromkeys(ITEMS, 10 * OKU),
    **BASE_VALUES,
    "eps": Decimal(100),
    "has_preferred_shares": "なし",
    "has_subordinated_bonds": "なし",
}


def evaluateFull(x_dataDir, x_byYear=None, **x_options):
    """全部の項目に値がある、同じ業種の2社の Evaluation と、Rules。

    x_byYear は、1社目の {年度: FULL_VALUES から変える値}。
    """
    p_changed = x_byYear or {}
    p_companies = {
        CODES[0]: {year: {**FULL_VALUES, **p_changed.get(year, {})} for year in YEARS},
        CODES[1]: everyYear(FULL_VALUES),
    }
    return evaluateSector(x_dataDir, p_companies, x_hasYearEndPrices=True, **x_options)


def listFirstImpacts(x_evaluations, x_rules):
    """1社目の、比較の列も含めた影響の一覧。"""
    p_comparison = comparison.compareSector(x_evaluations, {}, x_rules)
    return comparison.listImpacts(x_evaluations[0], p_comparison)


def buildImpact(x_label, x_year, x_affected, x_reason=item_result.NOT_WRITTEN):
    """3月決算の会社の、保存がある年度の Impact。"""
    p_periodEnd = date(x_year + 1, 3, 31)
    return comparison.Impact(x_label, x_year, p_periodEnd, x_reason, x_affected)


def test_004_AC_32_01_missing_research_expense_is_paired_with_its_rule(tmp_path):
    p_missing = {"rd_expenses": item_result.notWritten()}

    p_impacts = listFirstImpacts(*evaluateFull(tmp_path, everyYear(p_missing)))

    assert p_impacts == [
        buildImpact("研究開発費", year, ("PL-3",)) for year in RECENT_YEARS
    ]


def test_004_AC_32_02_company_without_missing_data_has_no_impact(tmp_path):
    p_evaluations, p_rules = evaluateFull(tmp_path)

    assert listFirstImpacts(p_evaluations, p_rules) == []


def test_004_SPEC_35_rule_price_and_column_are_listed_for_one_item(tmp_path):
    p_byYear = {YEARS[-1]: {"securities": item_result.notWritten()}}

    p_impacts = listFirstImpacts(*evaluateFull(tmp_path, p_byYear))

    assert p_impacts == [
        buildImpact("有価証券", YEARS[-1], ("BS-1", "価格", "比較：割安度"))
    ]


def test_004_SPEC_35_column_left_out_of_the_ranking_is_listed(tmp_path):
    p_byYear = {YEARS[-1]: {"investing_cf": item_result.notWritten()}}

    p_impacts = listFirstImpacts(*evaluateFull(tmp_path, p_byYear))

    assert p_impacts == [buildImpact("投資CF", YEARS[-1], ("比較：現金を生む力",))]


def test_004_SPEC_35_column_is_not_listed_without_a_comparison(tmp_path):
    p_byYear = {YEARS[-1]: {"investing_cf": item_result.notWritten()}}
    p_evaluations, _ = evaluateFull(tmp_path, p_byYear)

    assert comparison.listImpacts(p_evaluations[0], None) == []


def test_004_SPEC_35_column_ranked_by_three_years_is_not_listed(tmp_path):
    p_companies, p_years = makeShortCompanies(3)

    p_evaluations, p_rules = evaluateSector(tmp_path, p_companies, x_years=p_years)
    p_comparison = comparison.compareSector(p_evaluations, {}, p_rules)
    p_impacts = comparison.listImpacts(p_evaluations[3], p_comparison)

    p_affected = {(each.label, each.year): each.affected for each in p_impacts}
    assert "比較：利益の伸び" in p_affected[("当期純利益", 2021)]
    assert all("比較：ROE" not in affected for affected in p_affected.values())
    # 項目と年度の組は1行で、項目と年度の順。影響は重ならない。
    assert list(p_affected) == sorted(p_affected)
    assert len(p_affected) == len(p_impacts)
    assert all(len(set(each)) == len(each) for each in p_affected.values())
    # 保存がない年度は、決算期の終了日がない。
    assert {each.period_end for each in p_impacts if each.year == 2021} == {None}


def test_004_SPEC_35_value_to_review_is_not_listed(tmp_path):
    p_review = item_result.ItemResult(
        None, item_result.NEEDS_REVIEW, "数値として読めない：x"
    )
    p_byYear = {
        YEARS[-2]: {"rd_expenses": item_result.notWritten()},
        YEARS[-1]: {"rd_expenses": p_review},
    }

    p_impacts = listFirstImpacts(*evaluateFull(tmp_path, p_byYear))

    assert p_impacts == [buildImpact("研究開発費", YEARS[-2], ("PL-3",))]


def test_004_SPEC_35_items_judged_with_fewer_years_are_not_listed(tmp_path):
    p_years = dict.fromkeys(CODES[:2], YEARS[-8:])

    p_evaluations, p_rules = evaluateFull(tmp_path, x_years=p_years)

    assert listFirstImpacts(p_evaluations, p_rules) == []
