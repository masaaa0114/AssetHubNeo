"""004: 年度ごとの比率（indicators.py）。"""

from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

from assethub import db
from assethub.data import item_result, store
from assethub.evaluate import figures, indicators, saved
from tests import evaluate_builders as builders

CODE = "80010"
YEAR = 2025
PERIOD_END = date(2026, 3, 31)
OPERATING_SECTION = "jppfs_cor:NetCashProvidedByUsedInOperatingActivities"

VALUES = {
    "net_sales": 2000,
    "gross_profit": 800,
    "operating_income": 300,
    "net_income": 200,
    "equity": 1000,
    "operating_cf": 500,
    "investing_cf": -150,
    "total_liabilities": 600,
    "net_assets": 1000,
    "treasury_shares": -200,
}


def saveValues(x_dataDir, x_values, x_periodEnd=PERIOD_END, x_rows=()):
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE)
        builders.saveYear(p_conn, CODE, x_periodEnd, x_values, x_rows)
        builders.savePrices(p_conn, CODE, [builders.buildPrice(PERIOD_END)])


def loadSaved(x_dataDir):
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        return saved.loadCompany(p_conn, store.load_companies(p_conn), CODE)


def calculate(x_dataDir, x_function, x_values):
    """x_values の1年度を保存して、x_function を呼ぶ。"""
    saveValues(x_dataDir, x_values)
    p_saved = loadSaved(x_dataDir)
    with figures.exactContext():
        return x_function(p_saved, YEAR)


def test_004_AC_28_01_return_on_equity_divides_by_year_end_equity(tmp_path):
    p_docId = builders.buildDocId(CODE, PERIOD_END)
    p_interestRow = builders.buildLine(
        "InterestExpensesOpeCF",
        30,
        p_docId,
        section=OPERATING_SECTION,
        row_name="支払利息",
    )
    # 期首（前の年度末）の自己資本は 400、期末は 1000。
    saveValues(tmp_path, {**VALUES, "equity": 400}, date(2025, 3, 31))
    saveValues(tmp_path, VALUES, x_rows=[p_interestRow])
    p_saved = loadSaved(tmp_path)

    with figures.exactContext():
        p_returnOnEquity = indicators.returnOnEquity(p_saved, YEAR)
        p_interest = saved.interestExpense(p_saved, YEAR)

    assert p_returnOnEquity.status == item_result.HAS_VALUE
    assert p_returnOnEquity.value == Decimal("0.2")
    assert p_interest.value == Decimal(30)


@pytest.mark.parametrize(
    ("x_name", "x_expected"),
    [
        ("grossMargin", "0.4"),
        ("operatingMargin", "0.15"),
        ("netMargin", "0.1"),
        ("cashConversion", "2.5"),
        # 600 ÷（1000 ＋ 自己株式の大きさ 200）
        ("adjustedDebtRatio", "0.5"),
    ],
)
def test_004_SPEC_20_yearly_ratios(tmp_path, x_name, x_expected):
    p_figure = calculate(tmp_path, getattr(indicators, x_name), VALUES)

    assert p_figure.status == item_result.HAS_VALUE
    assert type(p_figure.value) is Decimal
    assert p_figure.value == Decimal(x_expected)


def test_004_SPEC_20_ratio_has_34_significant_digits(tmp_path):
    p_values = {**VALUES, "gross_profit": 1, "net_sales": 3}

    p_figure = calculate(tmp_path, indicators.grossMargin, p_values)

    assert p_figure.value == Decimal("0." + "3" * 34)


@pytest.mark.parametrize(
    ("x_investing", "x_expected"),
    [(-150, 350), (-700, -200), (80, 580)],
)
def test_004_SPEC_20_free_cash_flow_adds_signed_investing_cf(
    tmp_path, x_investing, x_expected
):
    p_values = {**VALUES, "investing_cf": x_investing}

    p_figure = calculate(tmp_path, indicators.freeCashFlow, p_values)

    assert p_figure.status == item_result.HAS_VALUE
    assert p_figure.value == Decimal(x_expected)


@pytest.mark.parametrize(
    ("x_name", "x_changes"),
    [
        ("grossMargin", {"net_sales": 0}),
        ("operatingMargin", {"net_sales": 0}),
        ("netMargin", {"net_sales": -1}),
        ("returnOnEquity", {"equity": 0}),
        ("returnOnEquity", {"equity": -1000}),
        ("cashConversion", {"net_income": 0}),
        ("cashConversion", {"net_income": -200}),
        ("adjustedDebtRatio", {"net_assets": -200}),
        ("adjustedDebtRatio", {"net_assets": -300}),
    ],
)
def test_004_SPEC_10_denominator_of_zero_or_less_is_uncomputable(
    tmp_path, x_name, x_changes
):
    p_values = {**VALUES, **x_changes}

    p_figure = calculate(tmp_path, getattr(indicators, x_name), p_values)

    assert p_figure.status == figures.UNCOMPUTABLE
    assert p_figure.value is None
    assert p_figure.reason == "2025年度は分母が0以下"


@pytest.mark.parametrize(
    ("x_name", "x_missing"),
    [
        ("grossMargin", "gross_profit"),
        ("operatingMargin", "operating_income"),
        ("netMargin", "net_income"),
        ("returnOnEquity", "equity"),
        ("freeCashFlow", "investing_cf"),
        ("cashConversion", "operating_cf"),
        ("adjustedDebtRatio", "treasury_shares"),
    ],
)
def test_004_SPEC_20_missing_input_is_carried_to_the_result(
    tmp_path, x_name, x_missing
):
    p_values = {key: value for key, value in VALUES.items() if key != x_missing}

    p_figure = calculate(tmp_path, getattr(indicators, x_name), p_values)

    assert p_figure.status == item_result.MISSING
    assert p_figure.value is None
    assert [gap.year for gap in p_figure.gaps] == [YEAR]


def test_004_SPEC_21_return_on_equity_uses_equity_not_net_assets(tmp_path):
    p_values = {**VALUES, "equity": 800, "net_assets": 1000}

    p_figure = calculate(tmp_path, indicators.returnOnEquity, p_values)

    assert p_figure.value == Decimal("0.25")


# ここから項目5・6の数字（buildIndicators）。

# 有利子負債が 300 になる値。
DEBT_VALUES = {
    "short_term_borrowings": 100,
    "commercial_papers": 0,
    "current_portion_of_long_term_borrowings": 0,
    "long_term_borrowings": 200,
    "bonds": 0,
    "lease_obligations": 0,
}
SERIES_NAMES = (
    "grossMargins",
    "operatingMargins",
    "returnsOnEquity",
    "freeCashFlows",
    "cashConversions",
    "capex",
    "shareBuybacks",
    "dividendsPaid",
    "goodwill",
)


def buildFromYears(x_dataDir, x_valuesByYear, x_changes=None):
    """{年度: 値} を保存して buildIndicators を呼ぶ。"""
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE)
        for year, values in x_valuesByYear.items():
            builders.saveYear(p_conn, CODE, date(year + 1, 3, 31), values)
        builders.savePrices(p_conn, CODE, [builders.buildPrice(PERIOD_END)])
    p_rules = builders.buildCommonRules(x_dataDir, x_changes)
    p_saved = loadSaved(x_dataDir)
    with figures.exactContext():
        return indicators.buildIndicators(p_saved, p_rules)


def buildRecentYears(x_count, x_values=VALUES):
    """直近の年度から x_count 年分の同じ値。"""
    return {YEAR - offset: dict(x_values) for offset in range(x_count)}


def buildRoeYears(x_count):
    """ROE が、古い方から数えて直近の年度が 0.20、1年前が 0.19、… になる年度。"""
    return {
        YEAR - offset: {**VALUES, "net_income": 200 - 10 * offset}
        for offset in range(x_count)
    }


def listValues(x_series):
    return [(year, figure.value) for year, figure in x_series.points]


def test_004_AC_06_02_three_years_are_not_filled_for_missing_years(tmp_path):
    p_result = buildFromYears(tmp_path, buildRecentYears(3))

    for name in SERIES_NAMES:
        p_points = getattr(p_result, name).points
        assert [year for year, figure in p_points] == [2021, 2022, 2023, 2024, 2025]
        assert [figure.status for year, figure in p_points[:2]] == [
            item_result.MISSING
        ] * 2
        assert [figure.value for year, figure in p_points[:2]] == [None, None]
    assert listValues(p_result.grossMargins)[2:] == [
        (year, Decimal("0.4")) for year in (2023, 2024, 2025)
    ]
    for figure in (p_result.averageReturnOnEquity, p_result.lowestReturnOnEquity):
        assert figure.status == item_result.MISSING
        assert figure.value is None
        assert {gap.year for gap in figure.gaps} == set(range(2016, 2023))


@pytest.mark.parametrize(
    ("x_count", "x_average", "x_lowest", "x_notes"),
    [
        # 11年目（ROE 0.10）は使わない。
        (11, "0.155", "0.11", ()),
        (10, "0.155", "0.11", ()),
        (9, "0.16", "0.12", ("9年で計算",)),
        (5, "0.18", "0.16", ("5年で計算",)),
    ],
)
def test_004_SPEC_08_average_and_lowest_return_on_equity(
    tmp_path, x_count, x_average, x_lowest, x_notes
):
    p_result = buildFromYears(tmp_path, buildRoeYears(x_count))

    assert p_result.averageReturnOnEquity.value == Decimal(x_average)
    assert p_result.lowestReturnOnEquity.value == Decimal(x_lowest)
    assert p_result.averageReturnOnEquity.notes == x_notes
    assert p_result.lowestReturnOnEquity.notes == x_notes


def test_004_SPEC_08_four_years_of_return_on_equity_are_not_enough(tmp_path):
    p_result = buildFromYears(tmp_path, buildRoeYears(4))

    for figure in (p_result.averageReturnOnEquity, p_result.lowestReturnOnEquity):
        assert figure.status == item_result.MISSING
        assert figure.value is None
        assert figure.reason == "値のある年度が5未満"


def test_004_SPEC_10_years_without_positive_equity_are_excluded_and_noted(tmp_path):
    p_years = buildRoeYears(10)
    p_years[2019]["equity"] = -1000
    p_years[2020]["equity"] = 0

    p_result = buildFromYears(tmp_path, p_years)

    # 残る8年の ROE の合計は 0.20×8−0.01×(0+1+2+3+4+7+8+9)=1.26。
    p_notes = (
        "8年で計算",
        "2019年度は分母が0以下で除いた",
        "2020年度は分母が0以下で除いた",
    )
    assert p_result.averageReturnOnEquity.value == Decimal("0.1575")
    assert p_result.lowestReturnOnEquity.value == Decimal("0.11")
    assert p_result.averageReturnOnEquity.notes == p_notes
    assert p_result.lowestReturnOnEquity.notes == p_notes


def test_004_SPEC_08_no_return_on_equity_is_missing_even_if_minimum_is_zero(
    tmp_path,
):
    p_years = buildRecentYears(3, {**VALUES, "equity": 0})

    p_result = buildFromYears(tmp_path, p_years, {"min_long_years": 0})

    assert p_result.averageReturnOnEquity.status == item_result.MISSING
    assert p_result.lowestReturnOnEquity.status == item_result.MISSING


def test_004_SPEC_29_debt_is_compared_with_the_latest_year_only(tmp_path):
    p_latest = {**VALUES, **DEBT_VALUES, "operating_income": 150}
    p_latest["investing_cf"] = -350
    p_older = {**p_latest, "long_term_borrowings": 900, "operating_income": 10}

    p_result = buildFromYears(tmp_path, {2024: p_older, 2025: p_latest})

    # 300÷150 と、300÷（500−350）。
    assert p_result.debtToOperatingIncome.value == Decimal(2)
    assert p_result.debtToFreeCashFlow.value == Decimal(2)


@pytest.mark.parametrize("x_denominator", [0, -10])
def test_004_SPEC_10_debt_over_nothing_is_uncomputable(tmp_path, x_denominator):
    p_values = {
        **VALUES,
        **DEBT_VALUES,
        "operating_income": x_denominator,
        "investing_cf": x_denominator - VALUES["operating_cf"],
    }

    p_result = buildFromYears(tmp_path, {YEAR: p_values})

    for figure in (p_result.debtToOperatingIncome, p_result.debtToFreeCashFlow):
        assert figure.status == figures.UNCOMPUTABLE
        assert figure.reason == "2025年度は分母が0以下"


def test_004_SPEC_29_spending_goodwill_and_latest_values(tmp_path):
    p_values = {
        **VALUES,
        "capex": -100,
        "share_buybacks": -20,
        "dividends_paid": -30,
        "goodwill": 0,
    }
    p_older = {**p_values, "goodwill": 70, "net_income": 100}

    p_result = buildFromYears(tmp_path, {2024: p_older, 2025: p_values})

    assert listValues(p_result.capex)[3:] == [(2024, 100), (2025, 100)]
    assert listValues(p_result.shareBuybacks)[3:] == [(2024, 20), (2025, 20)]
    assert listValues(p_result.dividendsPaid)[3:] == [(2024, 30), (2025, 30)]
    assert listValues(p_result.goodwill)[3:] == [(2024, 70), (2025, 0)]
    assert listValues(p_result.returnsOnEquity)[3:] == [
        (2024, Decimal("0.1")),
        (2025, Decimal("0.2")),
    ]
    assert listValues(p_result.freeCashFlows)[4] == (2025, Decimal(350))
    assert listValues(p_result.cashConversions)[4] == (2025, Decimal("2.5"))
    assert listValues(p_result.operatingMargins)[4] == (2025, Decimal("0.15"))
    assert p_result.ownerEarnings.value == Decimal(200)
    assert p_result.latestGrossMargin.value == Decimal("0.4")
    assert p_result.latestOperatingMargin.value == Decimal("0.15")
    assert p_result.latestReturnOnEquity.value == Decimal("0.2")


def test_004_SPEC_29_series_have_labels_and_units(tmp_path):
    p_result = buildFromYears(tmp_path, buildRecentYears(1))

    assert [
        (getattr(p_result, name).label, getattr(p_result, name).unit)
        for name in SERIES_NAMES
    ] == [
        ("粗利率", figures.PERCENT),
        ("営業利益率", figures.PERCENT),
        ("ROE", figures.PERCENT),
        ("FCF", figures.YEN),
        ("営業CF÷当期純利益", figures.TIMES),
        ("設備投資", figures.YEN),
        ("自己株式の取得", figures.YEN),
        ("配当", figures.YEN),
        ("のれん", figures.YEN),
    ]


def test_004_SPEC_04_unreadable_judge_years_stops_only_the_series(tmp_path):
    p_result = buildFromYears(tmp_path, buildRecentYears(5), {"judge_years": "五"})

    for name in SERIES_NAMES:
        p_series = getattr(p_result, name)
        assert p_series.points == ()
        assert p_series.problem == (
            "ルールを読み取れない（context/rules-params.yaml、common.judge_years）"
        )
    assert p_result.latestGrossMargin.value == Decimal("0.4")
    assert p_result.ownerEarnings.value == Decimal(200)
    assert p_result.averageReturnOnEquity.value == Decimal("0.2")


@pytest.mark.parametrize("x_key", ["long_years", "min_long_years"])
def test_004_SPEC_04_unreadable_long_years_stops_only_the_long_numbers(tmp_path, x_key):
    p_result = buildFromYears(tmp_path, buildRecentYears(5), {x_key: "五"})

    for figure in (p_result.averageReturnOnEquity, p_result.lowestReturnOnEquity):
        assert figure.status == figures.UNREADABLE_RULE
        assert figure.value is None
        assert figure.reason == (
            f"ルールを読み取れない（context/rules-params.yaml、common.{x_key}）"
        )
    assert p_result.grossMargins.problem is None
    assert len(p_result.grossMargins.points) == 5
    assert p_result.latestReturnOnEquity.value == Decimal("0.2")


def test_004_SPEC_04_years_come_from_the_rules(tmp_path):
    p_result = buildFromYears(
        tmp_path,
        buildRoeYears(5),
        {"judge_years": 3, "long_years": 4, "min_long_years": 2},
    )

    assert [year for year, figure in p_result.capex.points] == [2023, 2024, 2025]
    # 直近4年の ROE は 0.20、0.19、0.18、0.17。
    assert p_result.averageReturnOnEquity.value == Decimal("0.185")
    assert p_result.averageReturnOnEquity.notes == ()
