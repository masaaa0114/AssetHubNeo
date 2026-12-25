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
