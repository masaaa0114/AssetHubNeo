from dataclasses import replace
from datetime import date, datetime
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


def deriveFiling(*x_facts, x_sections=None):
    """架空の XBRL を読み取ってから、項目を作る。x_sections は計算リンク。"""
    p_filing = xbrl.read_filing(builders.buildXbrlZip(list(x_facts), x_sections))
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


# ここから、区分の合計での0の確認（002-SPEC-10・11）。

CURRENT = "jppfs_cor:CurrentLiabilities"
NONCURRENT = "jppfs_cor:NoncurrentLiabilities"
OKU = 100_000_000
UNCONFIRMED = "書類に記載がなく、合計で確かめられない"


def buildSection(x_total, x_totalValue, x_parts, **x_overrides):
    """区分の合計の行と、内訳の行。x_parts は {要素名: 値}。"""
    p_rows = [buildRow(x_total, x_totalValue, section=x_total, is_total=True)]
    p_rows.extend(
        buildRow(concept, value, section=x_total, **x_overrides)
        for concept, value in x_parts.items()
    )
    return p_rows


def buildCurrent(x_parts=None, x_total=None):
    """合計と内訳の和が合う流動負債。"""
    p_parts = x_parts or {"jppfs_cor:NotesAndAccountsPayableTrade": 300 * OKU}
    return buildSection(
        CURRENT, sum(p_parts.values()) if x_total is None else x_total, p_parts
    )


def buildNoncurrent(x_shortfall=0, **x_overrides):
    """内訳5項目の固定負債。内訳の和は、合計より x_shortfall だけ少ない。"""
    p_parts = {f"jppfs_cor:Other{number}": 100 * OKU for number in range(5)}
    return buildSection(
        NONCURRENT, sum(p_parts.values()) + x_shortfall, p_parts, **x_overrides
    )


def assertZero(x_result):
    assert (x_result.value, x_result.status, x_result.reason) == (0, "値あり", None)
    assert type(x_result.value) is int
    assert x_result.basis[0].kind == "合計の一致から0"


def assertUnconfirmed(x_result, x_reason=UNCONFIRMED):
    assert (x_result.value, x_result.status) == (None, "データ不足")
    assert x_result.reason == x_reason
    assert x_result.basis == []


def test_002_AC_06_03_keeps_bonds_as_zero_and_records_the_sections_used():
    p_parts = ("jppfs_cor:NotesAndAccountsPayableTrade", "jppfs_cor:IncomeTaxesPayable")
    p_noncurrent = ("jppfs_cor:DeferredTaxLiabilities",)
    p_results = deriveFiling(
        builders.buildFact(CURRENT, "300000000"),
        builders.buildFact(p_parts[0], "200000000"),
        builders.buildFact(p_parts[1], "100000000"),
        builders.buildFact(NONCURRENT, "50000000"),
        builders.buildFact(p_noncurrent[0], "50000000"),
        x_sections={
            "rol_ConsolidatedBalanceSheet": {
                CURRENT: dict.fromkeys(p_parts, 1),
                NONCURRENT: dict.fromkeys(p_noncurrent, 1),
            }
        },
    )
    p_result = p_results["bonds"]
    assertZero(p_result)
    assert (p_result.unit, p_result.row_name) == (1_000_000, None)
    assert [(basis.section, basis.concept) for basis in p_result.basis] == [
        (CURRENT, CURRENT),
        (CURRENT, p_parts[0]),
        (CURRENT, p_parts[1]),
        (NONCURRENT, NONCURRENT),
        (NONCURRENT, p_noncurrent[0]),
    ]
    assert {basis.kind for basis in p_result.basis} == {"合計の一致から0"}


def test_002_AC_06_04_does_not_put_zero_when_the_parts_fall_short():
    p_results = deriveRows(*buildCurrent(), *buildNoncurrent(100 * OKU))
    assertUnconfirmed(p_results["bonds"])
    assertUnconfirmed(p_results["long_term_borrowings"])
    # ほかの区分の項目は、その区分の合計だけで確かめる。
    assertZero(p_results["short_term_borrowings"])


def test_002_AC_06_06_accepts_a_gap_of_unit_times_number_of_parts():
    p_results = deriveRows(*buildCurrent(), *buildNoncurrent(5_000_000))
    assertZero(p_results["bonds"])
    assertZero(p_results["long_term_borrowings"])


@pytest.mark.parametrize("x_shortfall", [6_000_000, -6_000_000])
def test_002_AC_06_07_rejects_a_gap_over_unit_times_number_of_parts(x_shortfall):
    p_results = deriveRows(*buildCurrent(), *buildNoncurrent(x_shortfall))
    assertUnconfirmed(p_results["bonds"])


def test_002_SPEC_10_uses_the_larger_unit_of_the_total_and_parts():
    p_rows = buildNoncurrent(5_000_000, unit=1_000)
    p_results = deriveRows(*p_rows)
    assertZero(p_results["long_term_borrowings"])
    assert p_results["long_term_borrowings"].unit == 1_000_000


def test_002_SPEC_10_subtracts_parts_that_the_calculation_link_subtracts():
    p_total = "jppfs_cor:IncomeBeforeIncomeTaxes"
    p_results = deriveRows(
        buildRow(p_total, 70 * OKU, section=p_total, is_total=True),
        buildRow("jppfs_cor:OrdinaryIncome", 100 * OKU, section=p_total),
        buildRow("jppfs_cor:ExtraordinaryLoss", 30 * OKU, section=p_total, sign=-1),
    )
    assertZero(p_results["extraordinary_income"])
    assert p_results["extraordinary_loss"].value == 30 * OKU


def test_002_SPEC_10_treats_a_dash_line_as_not_written_and_does_not_count_it():
    p_dash = buildRow("jppfs_cor:BondsPayable", section=NONCURRENT, written="－")
    p_results = deriveRows(*buildCurrent(), *buildNoncurrent(), p_dash)
    assertZero(p_results["bonds"])
    assert "jppfs_cor:BondsPayable" not in [
        basis.concept for basis in p_results["bonds"].basis
    ]
    # 「－」の行を数えると、差600万円が境目に入ってしまう。
    p_results = deriveRows(*buildCurrent(), *buildNoncurrent(6_000_000), p_dash)
    assertUnconfirmed(p_results["bonds"])


def test_002_SPEC_10_does_not_confirm_with_an_unreadable_part():
    p_broken = buildRow("jppfs_cor:Other9", section=NONCURRENT, written="abc")
    p_results = deriveRows(*buildNoncurrent(), p_broken)
    assertUnconfirmed(p_results["long_term_borrowings"])


def test_002_SPEC_11_cannot_confirm_without_a_calculation_link():
    p_results = deriveRows(buildRow(NONCURRENT, 0), buildRow(CURRENT, 0))
    assertUnconfirmed(p_results["long_term_borrowings"], "書類に記載がない")
    assertUnconfirmed(p_results["bonds"], "書類に記載がない")


def test_002_SPEC_11_needs_every_section_the_item_can_belong_to():
    p_results = deriveRows(*buildNoncurrent())
    assertUnconfirmed(p_results["bonds"], "書類に記載がない")
    assertZero(p_results["long_term_borrowings"])


@pytest.mark.parametrize(
    "x_item", ["operating_income", "rd_expenses", "net_sales", "cost_of_sales"]
)
def test_002_SPEC_11_does_not_put_zero_into_an_item_without_a_section(x_item):
    p_total = "jppfs_cor:GrossProfit"
    p_results = deriveRows(
        *buildSection(p_total, 100, {"jppfs_cor:CompletedRevenue": 100})
    )
    assertMissing(p_results[x_item])


def test_002_SPEC_10_does_not_put_zero_when_a_line_of_the_item_is_written():
    p_results = deriveRows(
        *buildCurrent(),
        *buildNoncurrent(),
        buildRow("jppfs_cor:LeaseObligationsNCL", 0, section=NONCURRENT),
    )
    assert p_results["lease_obligations"].value != 0
    assert p_results["lease_obligations"].basis == []


def test_002_SPEC_10_confirms_the_sections_of_an_ifrs_filing():
    p_current = "jpigp_cor:TotalCurrentLiabilitiesIFRS"
    p_noncurrent = "jpigp_cor:NonCurrentLabilitiesIFRS"
    p_results = deriveRows(
        *buildSection(p_current, 100, {"jpigp_cor:TradeAndOtherPayablesCLIFRS": 100}),
        *buildSection(p_noncurrent, 50, {"jpigp_cor:DeferredTaxLiabilitiesIFRS": 50}),
        x_standard="IFRS",
    )
    assertZero(p_results["lease_obligations"])


def test_002_SPEC_10_records_the_newest_document_used_to_confirm_zero():
    p_older = datetime(2026, 6, 25, 9, 0)
    p_newer = datetime(2026, 9, 1, 9, 0)
    p_results = deriveRows(
        buildRow(
            NONCURRENT, 100, section=NONCURRENT, is_total=True, submitted_at=p_older
        ),
        buildRow(
            "jppfs_cor:DeferredTaxLiabilities",
            100,
            section=NONCURRENT,
            doc_id="S100CCCC",
            submitted_at=p_newer,
        ),
    )
    assert p_results["long_term_borrowings"].doc_id == "S100CCCC"


def test_002_AC_19_02_keeps_lease_as_zero_when_an_other_line_exists():
    p_current = "jppfs_cor:OtherCL"
    p_noncurrent = "jppfs_cor:OtherNCL"
    p_filing = xbrl.read_filing(
        builders.buildXbrlZip(
            [
                builders.buildFact(CURRENT, "100000000"),
                builders.buildFact(p_current, "100000000", x_name="その他"),
                builders.buildFact(NONCURRENT, "50000000"),
                builders.buildFact(p_noncurrent, "50000000", x_name="その他"),
            ],
            {
                "rol_ConsolidatedBalanceSheet": {
                    CURRENT: {p_current: 1},
                    NONCURRENT: {p_noncurrent: 1},
                }
            },
        )
    )
    p_rows = extract.extract_year(p_filing, itemMap(), "current")
    p_result = derive.derive_items(p_rows, itemMap())["lease_obligations"]
    assertZero(p_result)
    assert [row.merged_items for row in p_rows.rows if row.row_name == "その他"] == [
        (),
        (),
    ]


DEBT_ITEMS = (
    "short_term_borrowings",
    "current_portion_of_long_term_borrowings",
    "long_term_borrowings",
    "bonds",
    "lease_obligations",
)


@pytest.mark.parametrize("x_name", ["社債・借入金", "借入金等", "ﾘｰｽに係る負債"])
def test_002_SPEC_11_does_not_put_zero_next_to_an_unmapped_debt_line(x_name):
    p_concept = f"{builders.COMPANY_PREFIX}:UnmappedCL"
    p_current = buildCurrent({p_concept: 100 * OKU})
    p_current[1] = replace(p_current[1], row_name=x_name)
    p_results = deriveRows(*p_current, *buildNoncurrent())
    for item in DEBT_ITEMS:
        if item == "long_term_borrowings":
            # 流動負債の行は、固定負債だけの項目には関係しない。
            assertZero(p_results[item])
        else:
            assertUnconfirmed(p_results[item])
    # 借入金、社債、リースでない項目は、合計の一致で0にする。
    assertZero(p_results["commercial_papers"])


@pytest.mark.parametrize(
    ("x_concept", "x_name"),
    [
        ("jppfs_cor:ShortTermBondsPayable", "短期社債"),
        ("jppfs_cor:ShortTermBondsPayable", "短期社債（電子コマーシャル・ペーパー）"),
        (f"{builders.COMPANY_PREFIX}:ShortTermBondsCL", "短期社債"),
    ],
)
def test_002_AC_06_03_confirms_zero_next_to_a_short_term_bond_line(x_concept, x_name):
    p_current = buildCurrent({x_concept: 100 * OKU})
    p_current[1] = replace(p_current[1], row_name=x_name)
    p_results = deriveRows(*p_current, *buildNoncurrent())
    # 短期社債の金額は社債に含めないので、社債も0になる。
    for item in DEBT_ITEMS:
        assertZero(p_results[item])


def test_002_SPEC_11_keeps_a_line_combining_short_term_bonds_as_unknown():
    p_concept = f"{builders.COMPANY_PREFIX}:UnmappedCL"
    p_current = buildCurrent({p_concept: 100 * OKU})
    p_current[1] = replace(p_current[1], row_name="短期社債及び借入金")
    p_results = deriveRows(*p_current, *buildNoncurrent())
    assertUnconfirmed(p_results["short_term_borrowings"])
    assertUnconfirmed(p_results["bonds"])


@pytest.mark.parametrize(
    ("x_standard", "x_totals"),
    [
        ("日本基準", ("jppfs_cor:GrossProfit", "jppfs_cor:OperatingIncome")),
        ("IFRS", ("jpigp_cor:GrossProfitIFRS", "jpigp_cor:OperatingProfitLossIFRS")),
    ],
)
def test_002_SPEC_10_does_not_put_zero_into_sales_when_the_totals_match(
    x_standard, x_totals
):
    p_part = f"{builders.COMPANY_PREFIX}:CompletedRevenue"
    p_rows = [
        row
        for total in x_totals
        for row in buildSection(total, 100 * OKU, {p_part: 100 * OKU})
    ]
    p_results = deriveRows(*p_rows, x_standard=x_standard)
    assertMissing(p_results["net_sales"])
    assertMissing(p_results["cost_of_sales"])


def test_002_SPEC_11_allows_zero_next_to_a_mapped_debt_line():
    p_current = buildCurrent({"jppfs_cor:LeaseObligationsCL": 100 * OKU})
    p_current[1] = replace(p_current[1], row_name="リース債務")
    p_results = deriveRows(*p_current)
    assertZero(p_results["short_term_borrowings"])
