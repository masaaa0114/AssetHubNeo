from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from assethub.data import derive, extract, items, xbrl
from tests import builders

ITEM_MAP_PATH = Path(extract.__file__).with_name("item_map.toml")


def itemMap():
    return items.load_item_map(ITEM_MAP_PATH)


def buildRow(x_concept, x_value=None, **x_overrides):
    """書類 S100AAAA の1行。表示の単位は百万円。"""
    p_fields = {
        "section": extract.NO_SECTION,
        "concept": x_concept,
        "is_total": False,
        "row_name": None,
        "value": x_value,
        "written": None,
        "sign": 1,
        "unit": 1_000_000,
        "doc_id": "S100AAAA",
    }
    p_fields.update(x_overrides)
    return extract.Row(**p_fields)


def deriveRows(*x_rows, x_standard="日本基準", x_consolidated=True):
    p_rows = extract.YearRows(
        period_start=date(2025, 4, 1),
        period_end=date(2026, 3, 31),
        standard=x_standard,
        consolidated=x_consolidated,
        rows=list(x_rows),
    )
    return derive.derive_items(p_rows, itemMap())


def deriveFiling(*x_facts):
    """架空の XBRL を読み取ってから、項目を作る。"""
    p_filing = xbrl.read_filing(builders.buildXbrlZip(list(x_facts)))
    p_rows = extract.extract_year(p_filing, itemMap(), "current")
    return derive.derive_items(p_rows, itemMap())


def assertMissing(x_result):
    assert x_result.status == "データ不足"
    assert x_result.reason == "書類に記載がない"
    assert x_result.value is None


def test_returns_a_result_for_each_of_the_45_items():
    p_results = deriveRows(buildRow("jppfs_cor:NetSales", 100))
    assert list(p_results) == list(items.ITEMS)


def test_takes_the_value_of_one_line_with_its_document_and_unit():
    p_results = deriveRows(
        buildRow("jppfs_cor:NetSales", 5_000_000, row_name="売上高", doc_id="S100BBBB")
    )
    p_result = p_results["net_sales"]
    assert (p_result.value, p_result.status, p_result.reason) == (
        5_000_000,
        "値あり",
        None,
    )
    assert (p_result.doc_id, p_result.unit) == ("S100BBBB", 1_000_000)
    assert (p_result.row_name, p_result.basis) == ("売上高", [])


def test_002_AC_06_01_keeps_zero_written_in_the_filing_as_the_number_zero():
    p_results = deriveFiling(
        builders.buildFact("jppfs_cor:NetSales", "0", "CurrentYearDuration")
    )
    p_result = p_results["net_sales"]
    assert (p_result.value, p_result.status, p_result.reason) == (0, "値あり", None)
    assert type(p_result.value) is int


def test_002_AC_06_02_does_not_calculate_a_missing_item_from_other_lines():
    p_results = deriveRows(
        buildRow("jppfs_cor:NetSales", 1000),
        buildRow("jppfs_cor:CostOfSales", 600),
        buildRow("jppfs_cor:SellingGeneralAndAdministrativeExpenses", 300),
    )
    assertMissing(p_results["operating_income"])
    assertMissing(p_results["gross_profit"])


def test_002_AC_06_05_marks_research_expenses_without_a_line_as_missing():
    p_results = deriveRows(
        buildRow("jppfs_cor:SellingGeneralAndAdministrativeExpenses", 300)
    )
    assertMissing(p_results["rd_expenses"])


def test_marks_extraordinary_items_of_an_ifrs_filing_as_missing():
    p_results = deriveRows(buildRow("jpigp_cor:RevenueIFRS", 100), x_standard="IFRS")
    assertMissing(p_results["extraordinary_income"])
    assertMissing(p_results["extraordinary_loss"])


def test_002_AC_08_02_marks_an_unreadable_amount_for_review():
    p_results = deriveFiling(
        builders.buildFact("jppfs_cor:NetSales", "1,000", "CurrentYearDuration"),
        builders.buildFact("jppfs_cor:CostOfSales", "600", "CurrentYearDuration"),
    )
    p_result = p_results["net_sales"]
    assert (p_result.value, p_result.status) == (None, "要確認")
    assert p_result.reason == "数値として読めない：1,000"
    assert p_result.doc_id is None  # 読み取りの行には、まだ書類 ID がない。
    assert p_results["cost_of_sales"].value == 600


def test_002_AC_08_02_does_not_fall_back_from_an_unreadable_line():
    p_results = deriveRows(
        buildRow("jppfs_cor:NetSales", written="abc"),
        buildRow("jppfs_cor:OperatingRevenue1", 100),
    )
    p_result = p_results["net_sales"]
    assert (p_result.value, p_result.status) == (None, "要確認")
    assert (p_result.doc_id, p_result.unit) == ("S100AAAA", 1_000_000)


def test_treats_a_dash_line_as_not_written():
    p_results = deriveRows(
        buildRow("jppfs_cor:NetSales", written=extract.DASH),
        buildRow("jppfs_cor:ResearchAndDevelopmentExpensesSGA", 5),
        buildRow("jppfs_cor:OperatingRevenue1", 100),
        buildRow("jppfs_cor:OperatingIncome", written=extract.DASH),
    )
    assert p_results["net_sales"].value == 100
    assertMissing(p_results["operating_income"])


def test_prefers_the_concept_listed_first_in_the_map():
    p_results = deriveRows(
        buildRow("jppfs_cor:OperatingRevenue1", 200),
        buildRow("jppfs_cor:NetSales", 100),
    )
    assert p_results["net_sales"].value == 100


@pytest.mark.parametrize(("x_consolidated", "x_value"), [(False, 70), (True, None)])
def test_uses_the_single_only_concept_for_a_single_filing(x_consolidated, x_value):
    p_results = deriveRows(
        buildRow("jppfs_cor:ProfitLoss", 70), x_consolidated=x_consolidated
    )
    assert p_results["net_income"].value == x_value


def test_takes_a_company_line_by_its_name():
    p_concept = f"{builders.COMPANY_PREFIX}:ShortTermBorrowingsCL"
    p_results = deriveRows(
        buildRow(p_concept, 400, row_name="短期借入金"), x_standard="IFRS"
    )
    p_result = p_results["short_term_borrowings"]
    assert (p_result.value, p_result.status) == (400, "値あり")
    assert p_result.row_name == "短期借入金"


def test_keeps_earnings_per_share_as_decimal():
    p_results = deriveRows(
        buildRow("jpcrp_cor:BasicEarningsLossPerShareSummaryOfBusinessResults", 120)
    )
    assert p_results["eps"].value == Decimal(120)
    assert type(p_results["eps"].value) is Decimal
