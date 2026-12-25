"""004: 同じ業種の比較（comparison.py）。"""

from contextlib import closing
from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext

from assethub import db
from assethub.data import item_result, store
from assethub.evaluate import comparison, evaluation, figures, saved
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
    x_dataDir, x_companies, x_closes=None, x_ruleChanges=None, x_years=None
):
    """x_companies の順の Evaluation の組と、Rules。

    x_companies は {証券コード: {年度: BASE_VALUES から変える値}}。
    x_closes は {証券コード: 最新の終値}、x_years は {証券コード: 保存する年度}。
    """
    with builders.openSavedDb(x_dataDir) as p_conn:
        for code, byYear in x_companies.items():
            builders.saveCompany(p_conn, code, x_sector=SECTOR)
            for year in (x_years or {}).get(code, YEARS):
                p_values = {**BASE_VALUES, **byYear.get(year, {})}
                builders.saveYear(p_conn, code, date(year + 1, 3, 31), p_values)
            p_close = (x_closes or {}).get(code, "1000")
            p_price = builders.buildPrice(LATEST_DAY, p_close)
            builders.savePrices(p_conn, code, [p_price])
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
