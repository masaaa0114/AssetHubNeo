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


def assertDoubted(x_result):
    """名前から疑った項目。根拠に、確かめられない行が残る（003-SPEC-14）。"""
    assert (x_result.value, x_result.status) == (None, "データ不足")
    assert x_result.reason == UNCONFIRMED
    assert {basis.kind for basis in x_result.basis} == {"確かめられない行"}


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
        buildRow("jppfs_cor:LeaseObligationsNCL", 70, section=NONCURRENT),
    )
    assert p_results["lease_obligations"].value == 70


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
    # 日本基準のリース債務を0にするのは、明細表にもない場合（003-SPEC-07）。
    p_table = builders.buildDebtTable(
        [
            builders.buildDebtRow("短期借入金", "100"),
            builders.buildDebtRow("合計", "100"),
        ]
    )
    p_current = "jppfs_cor:OtherCL"
    p_noncurrent = "jppfs_cor:OtherNCL"
    p_filing = xbrl.read_filing(
        builders.buildXbrlZip(
            [
                builders.buildFact(CURRENT, "100000000"),
                builders.buildFact(p_current, "100000000", x_name="その他"),
                builders.buildFact(NONCURRENT, "50000000"),
                builders.buildFact(p_noncurrent, "50000000", x_name="その他"),
                builders.buildDebtSchedule(p_table),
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
    assert (p_result.value, p_result.status, p_result.reason) == (0, "値あり", None)
    assert {basis.kind for basis in p_result.basis} == {"明細表から0"}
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
        elif item == "bonds":
            assertDoubted(p_results[item])
        else:
            # 日本基準の借入の5項目は、002 の確認だけで、根拠の行は残さない。
            assertUnconfirmed(p_results[item])
    # コマーシャル・ペーパーは借入、社債の名前だけを疑う。リースの行には含まれない。
    if "ﾘｰｽ" in x_name:
        assertZero(p_results["commercial_papers"])
    else:
        assertUnconfirmed(p_results["commercial_papers"])


IFRS_CURRENT = "jpigp_cor:TotalCurrentLiabilitiesIFRS"
IFRS_NONCURRENT = "jpigp_cor:NonCurrentLabilitiesIFRS"


def buildIfrsSection(x_total, x_concept, x_name):
    """内訳が1行の区分。まとめた行かどうかは、対応表で決める。"""
    return [
        buildRow(x_total, 100 * OKU, section=x_total, is_total=True),
        buildRow(
            x_concept,
            100 * OKU,
            section=x_total,
            row_name=x_name,
            merged_items=itemMap().mergedItems(x_concept, x_name),
        ),
    ]


@pytest.mark.parametrize(
    ("x_concept", "x_name"),
    [
        ("jpigp_cor:BondsAndBorrowingsCLIFRS", "借入金及び社債"),
        ("jpigp_cor:BorrowingsCLIFRS", "借入金"),
        (f"{builders.COMPANY_PREFIX}:MergedCL", "社債及び借入金"),
    ],
)
def test_002_AC_06_02_does_not_put_zero_into_commercial_papers_beside_merged_debt(
    x_concept, x_name
):
    p_results = deriveRows(
        *buildIfrsSection(IFRS_CURRENT, x_concept, x_name), x_standard="IFRS"
    )
    assertDoubted(p_results["commercial_papers"])


@pytest.mark.parametrize(
    ("x_concept", "x_name"),
    [
        # 固定負債のまとめた行には、コマーシャル・ペーパーは含まれない。
        ("jpigp_cor:BondsAndBorrowingsNCLIFRS", "借入金及び社債"),
        # 借入、社債でないまとめた行。
        ("jpigp_cor:GoodwillAndIntangibleAssetsIFRS", "のれん及び無形資産"),
    ],
)
def test_002_AC_06_02_keeps_commercial_papers_zero_without_merged_current_debt(
    x_concept, x_name
):
    p_results = deriveRows(
        *buildIfrsSection(IFRS_CURRENT, "jpigp_cor:ProvisionsCLIFRS", "引当金"),
        *buildIfrsSection(IFRS_NONCURRENT, x_concept, x_name),
        x_standard="IFRS",
    )
    assertZero(p_results["commercial_papers"])


JGAAP_CURRENT_ASSETS = "jppfs_cor:CurrentAssets"
IFRS_CURRENT_ASSETS = "jpigp_cor:CurrentAssetsIFRS"


@pytest.mark.parametrize(
    ("x_standard", "x_total", "x_name"),
    [
        ("IFRS", IFRS_CURRENT_ASSETS, "金融事業の有価証券"),
        ("日本基準", JGAAP_CURRENT_ASSETS, "金融事業の有価証券"),
        # 「投資有価証券」そのものではない行は、除かない。
        ("日本基準", JGAAP_CURRENT_ASSETS, "営業投資有価証券"),
    ],
)
def test_002_AC_06_02_does_not_put_zero_into_securities_beside_unmapped_securities(
    x_standard, x_total, x_name
):
    p_concept = f"{builders.COMPANY_PREFIX}:UnmappedSecuritiesCA"
    p_results = deriveRows(
        *buildIfrsSection(x_total, p_concept, x_name), x_standard=x_standard
    )
    assertDoubted(p_results["securities"])
    # 同じ区分の、有価証券でない項目は0のまま。
    assertZero(p_results["cash_and_deposits"])


@pytest.mark.parametrize(
    ("x_standard", "x_total", "x_concept", "x_name"),
    [
        (
            "日本基準",
            JGAAP_CURRENT_ASSETS,
            "jppfs_cor:InvestmentSecurities",
            "投資有価証券",
        ),
        (
            "IFRS",
            IFRS_CURRENT_ASSETS,
            f"{builders.COMPANY_PREFIX}:InvestmentSecuritiesCA",
            "投資有価証券",
        ),
        (
            "日本基準",
            JGAAP_CURRENT_ASSETS,
            "jppfs_cor:OtherCA",
            "その他",
        ),
    ],
)
def test_002_AC_06_03_confirms_zero_securities_beside_investment_securities(
    x_standard, x_total, x_concept, x_name
):
    p_results = deriveRows(
        *buildIfrsSection(x_total, x_concept, x_name), x_standard=x_standard
    )
    assertZero(p_results["securities"])


def buildNoncurrentAssets(x_standard, x_concept, x_name):
    """流動資産は0の確認ができ、非流動資産に1行がある資産の行。

    日本基準の行は、非流動資産の下の階層（投資その他の資産）に置く。
    非流動資産の合計は、内訳と合わない値にする。
    """
    if x_standard == "IFRS":
        p_current = IFRS_CURRENT_ASSETS
        p_total = "jpigp_cor:NonCurrentAssetsIFRS"
        p_parent = p_total
        p_between = []
    else:
        p_current = JGAAP_CURRENT_ASSETS
        p_total = "jppfs_cor:NoncurrentAssets"
        p_parent = "jppfs_cor:InvestmentsAndOtherAssets"
        p_between = [
            buildRow(p_parent, 100 * OKU, section=p_total, row_name="投資その他の資産"),
            buildRow(p_parent, 100 * OKU, section=p_parent, is_total=True),
        ]
    return [
        *buildIfrsSection(p_current, f"{builders.COMPANY_PREFIX}:OtherCA", "その他"),
        buildRow(p_total, 900 * OKU, section=p_total, is_total=True),
        *p_between,
        buildRow(x_concept, 100 * OKU, section=p_parent, row_name=x_name),
    ]


@pytest.mark.parametrize(
    ("x_standard", "x_name"),
    [
        ("IFRS", "金融事業の有価証券"),
        ("日本基準", "関係会社有価証券"),
    ],
)
def test_002_AC_06_02_does_not_put_zero_into_securities_beside_noncurrent_securities(
    x_standard, x_name
):
    p_concept = f"{builders.COMPANY_PREFIX}:UnmappedSecuritiesNCA"
    p_results = deriveRows(
        *buildNoncurrentAssets(x_standard, p_concept, x_name), x_standard=x_standard
    )
    assertDoubted(p_results["securities"])
    # 流動資産の、有価証券でない項目は0のまま。
    assertZero(p_results["cash_and_deposits"])


@pytest.mark.parametrize(
    ("x_standard", "x_concept", "x_name"),
    [
        ("日本基準", "jppfs_cor:InvestmentSecurities", "投資有価証券"),
        ("IFRS", f"{builders.COMPANY_PREFIX}:InvestmentSecuritiesNCA", "投資有価証券"),
        # 非流動資産の合計が合わなくても、流動資産の確認で0にする。
        ("日本基準", "jppfs_cor:OtherIOA", "その他"),
    ],
)
def test_002_AC_06_03_confirms_zero_securities_beside_other_noncurrent_lines(
    x_standard, x_concept, x_name
):
    p_results = deriveRows(
        *buildNoncurrentAssets(x_standard, x_concept, x_name), x_standard=x_standard
    )
    assertZero(p_results["securities"])


INVESTING_TOTALS = {
    "日本基準": "jppfs_cor:NetCashProvidedByUsedInInvestmentActivities",
    "IFRS": "jpigp_cor:NetCashProvidedByUsedInInvestingActivitiesIFRS",
}


def buildInvesting(x_standard, x_name, x_isBelow=False):
    """内訳の和が合う投資活動のキャッシュフロー。内訳は1行。

    x_isBelow なら、その行は投資活動の下の階層の区分に置く。
    """
    p_total = INVESTING_TOTALS[x_standard]
    p_concept = f"{builders.COMPANY_PREFIX}:UnmappedInvCF"
    if not x_isBelow:
        return buildSection(
            p_total, -100 * OKU, {p_concept: -100 * OKU}, row_name=x_name
        )
    p_parent = f"{builders.COMPANY_PREFIX}:SubtotalInvCF"
    return [
        buildRow(p_total, -100 * OKU, section=p_total, is_total=True),
        buildRow(p_parent, -100 * OKU, section=p_total, row_name="小計"),
        buildRow(p_parent, -100 * OKU, section=p_parent, is_total=True),
        buildRow(p_concept, -100 * OKU, section=p_parent, row_name=x_name),
    ]


@pytest.mark.parametrize("x_isBelow", [False, True])
@pytest.mark.parametrize(
    ("x_standard", "x_name"),
    [
        ("日本基準", "固定資産の取得による支出"),
        ("IFRS", "固定資産の取得による支出"),
        # 有形を含む行は、無形固定資産だけの行ではない。
        ("日本基準", "有形及び無形固定資産の取得による支出"),
        ("日本基準", "有形固定資産及び無形固定資産の取得による支出"),
    ],
)
def test_002_AC_06_02_does_not_put_zero_into_capex_beside_unmapped_fixed_assets(
    x_standard, x_name, x_isBelow
):
    p_results = deriveRows(
        *buildInvesting(x_standard, x_name, x_isBelow), x_standard=x_standard
    )
    assertDoubted(p_results["capex"])


@pytest.mark.parametrize("x_isBelow", [False, True])
@pytest.mark.parametrize(
    ("x_standard", "x_name"),
    [
        ("日本基準", "無形固定資産の取得による支出"),
        ("IFRS", "無形固定資産の取得による支出"),
        ("日本基準", "固定資産の売却による収入"),
        ("日本基準", "投資有価証券の取得による支出"),
    ],
)
def test_002_AC_06_03_confirms_zero_capex_beside_other_investing_lines(
    x_standard, x_name, x_isBelow
):
    p_results = deriveRows(
        *buildInvesting(x_standard, x_name, x_isBelow), x_standard=x_standard
    )
    assertZero(p_results["capex"])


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
    assertDoubted(p_results["bonds"])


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


# ここから、足す行（002-SPEC-12・13）。

NET_ASSETS = "jppfs_cor:NetAssets"
LEASE_CL = "jppfs_cor:LeaseObligationsCL"
LEASE_NCL = "jppfs_cor:LeaseObligationsNCL"
UNCHECKED_PART = "足す行を確かめられない"


def buildLeaseNoncurrent(x_value=70 * OKU, **x_overrides):
    """固定負債のリース債務の行。"""
    return buildRow(LEASE_NCL, x_value, section=NONCURRENT, **x_overrides)


def listBasis(x_result):
    return [
        (x_basis.kind, x_basis.section, x_basis.concept) for x_basis in x_result.basis
    ]


def test_002_AC_21_01_adds_the_two_lines_of_equity_and_records_them():
    p_shareholders = "jppfs_cor:ShareholdersEquity"
    p_valuation = "jppfs_cor:ValuationAndTranslationAdjustments"
    p_filing = xbrl.read_filing(
        builders.buildXbrlZip(
            [
                builders.buildFact(NET_ASSETS, "900000000"),
                builders.buildFact(p_shareholders, "800000000", x_name="株主資本合計"),
                builders.buildFact(
                    p_valuation, "100000000", x_name="その他の包括利益累計額合計"
                ),
            ],
            {
                "rol_ConsolidatedBalanceSheet": {
                    NET_ASSETS: {p_shareholders: 1, p_valuation: 1}
                }
            },
        )
    )
    p_rows = extract.extract_year(p_filing, itemMap(), "current")
    p_result = derive.derive_items(p_rows, itemMap())["equity"]
    assert (p_result.value, p_result.status, p_result.reason) == (
        900_000_000,
        "値あり",
        None,
    )
    assert listBasis(p_result) == [
        ("足した行", NET_ASSETS, p_shareholders),
        ("足した行", NET_ASSETS, p_valuation),
    ]
    p_lines = {(x_row.section, x_row.concept): x_row for x_row in p_rows.rows}
    p_added = [p_lines[x_basis.section, x_basis.concept] for x_basis in p_result.basis]
    assert [(x_row.row_name, x_row.value) for x_row in p_added] == [
        ("株主資本合計", 800_000_000),
        ("その他の包括利益累計額合計", 100_000_000),
    ]


def test_002_AC_21_02_adds_a_missing_current_lease_line_as_zero():
    p_payable = "jppfs_cor:NotesAndAccountsPayableTrade"
    p_results = deriveRows(*buildCurrent(), buildLeaseNoncurrent())
    p_result = p_results["lease_obligations"]
    assert (p_result.value, p_result.status, p_result.reason) == (
        70 * OKU,
        "値あり",
        None,
    )
    assert listBasis(p_result) == [
        ("足した行", NONCURRENT, LEASE_NCL),
        ("合計の一致から0", CURRENT, CURRENT),
        ("合計の一致から0", CURRENT, p_payable),
    ]


def test_002_AC_21_03_keeps_no_partial_lease_when_the_current_parts_fall_short():
    p_current = buildCurrent(x_total=400 * OKU)
    p_results = deriveRows(*p_current, *buildNoncurrent(), buildLeaseNoncurrent())
    p_result = p_results["lease_obligations"]
    assertUnconfirmed(p_result, UNCHECKED_PART)
    assert p_result.doc_id is None


def test_002_SPEC_13_cannot_add_a_missing_line_without_a_calculation_link():
    p_results = deriveRows(buildRow(LEASE_NCL, 70 * OKU))
    assertUnconfirmed(p_results["lease_obligations"], UNCHECKED_PART)


def test_002_SPEC_13_treats_a_dash_line_as_a_missing_line():
    p_dash = buildRow(LEASE_CL, written="－", section=CURRENT)
    p_results = deriveRows(*buildCurrent(), p_dash, buildLeaseNoncurrent())
    assert p_results["lease_obligations"].value == 70 * OKU
    assert ("足した行", CURRENT, LEASE_CL) not in listBasis(
        p_results["lease_obligations"]
    )


def test_002_SPEC_13_does_not_add_zero_next_to_an_unmapped_debt_line():
    p_concept = f"{builders.COMPANY_PREFIX}:UnmappedCL"
    p_current = buildCurrent({p_concept: 100 * OKU})
    p_current[1] = replace(p_current[1], row_name="リースに係る負債")
    p_results = deriveRows(*p_current, buildLeaseNoncurrent())
    assertUnconfirmed(p_results["lease_obligations"], UNCHECKED_PART)


def test_002_SPEC_13_records_each_confirmed_section_once():
    # 流動に3本、固定に3本の社債の行がない。
    p_noncurrent = buildSection(
        NONCURRENT, 30 * OKU, {"jppfs_cor:BondsPayable": 30 * OKU}
    )
    p_results = deriveRows(*buildCurrent(), *p_noncurrent)
    p_result = p_results["bonds"]
    assert p_result.value == 30 * OKU
    assert len(p_result.basis) == len(set(p_result.basis))
    assert [
        x_basis.concept
        for x_basis in p_result.basis
        if x_basis.concept == x_basis.section
    ] == [
        CURRENT,
        NONCURRENT,
    ]


def test_002_SPEC_12_takes_the_newest_document_and_the_largest_unit_of_the_lines():
    p_results = deriveRows(
        buildRow(LEASE_CL, 30, unit=1_000, submitted_at=datetime(2026, 6, 25)),
        buildRow(LEASE_NCL, 70, doc_id="S100CCCC", submitted_at=datetime(2026, 9, 1)),
    )
    p_result = p_results["lease_obligations"]
    assert (p_result.value, p_result.doc_id, p_result.unit) == (
        100,
        "S100CCCC",
        1_000_000,
    )
    assert p_result.row_name is None


def test_002_SPEC_12_marks_the_sum_for_review_when_a_line_is_unreadable():
    p_results = deriveRows(
        buildRow(LEASE_CL, written="abc"), buildRow(LEASE_NCL, 70 * OKU)
    )
    p_result = p_results["lease_obligations"]
    assert (p_result.value, p_result.status) == (None, "要確認")
    assert p_result.reason == "数値として読めない：abc"


BONDS_CURRENT = [
    "jppfs_cor:CurrentPortionOfBonds",
    "jppfs_cor:CurrentPortionOfConvertibleBonds",
    "jppfs_cor:CurrentPortionOfBondsWithSubscriptionRightsToShares",
]
BONDS_NONCURRENT = [
    "jppfs_cor:BondsPayable",
    "jppfs_cor:ConvertibleBonds",
    "jppfs_cor:ConvertibleBondTypeBondsWithSubscriptionRightsToShares",
    "jppfs_cor:BondsWithSubscriptionRightsToSharesNCL",
]
IFRS_CURRENT = "jpigp_cor:TotalCurrentLiabilitiesIFRS"
IFRS_NONCURRENT = "jpigp_cor:NonCurrentLabilitiesIFRS"
# (項目, 会計基準, {足す行: その行が属する区分})。
PART_SECTIONS = [
    (
        "bonds",
        "日本基準",
        dict.fromkeys(BONDS_CURRENT, CURRENT)
        | dict.fromkeys(BONDS_NONCURRENT, NONCURRENT),
    ),
    (
        "bonds",
        "IFRS",
        {
            "jpigp_cor:BondsPayableCLIFRS": IFRS_CURRENT,
            "jpigp_cor:BondsPayableNCLIFRS": IFRS_NONCURRENT,
        },
    ),
    ("lease_obligations", "日本基準", {LEASE_CL: CURRENT, LEASE_NCL: NONCURRENT}),
    (
        "lease_obligations",
        "IFRS",
        {
            "jpigp_cor:LeaseLiabilitiesCLIFRS": IFRS_CURRENT,
            "jpigp_cor:LeaseLiabilitiesNCLIFRS": IFRS_NONCURRENT,
        },
    ),
    (
        "trade_receivables",
        "日本基準",
        {
            "jppfs_cor:NotesReceivableTrade": "jppfs_cor:CurrentAssets",
            "jppfs_cor:AccountsReceivableTrade": "jppfs_cor:CurrentAssets",
        },
    ),
    (
        "finished_goods",
        "日本基準",
        {
            "jppfs_cor:Merchandise": "jppfs_cor:CurrentAssets",
            "jppfs_cor:FinishedGoods": "jppfs_cor:CurrentAssets",
        },
    ),
    (
        "finished_goods",
        "IFRS",
        {
            "jpigp_cor:MerchandiseCAIFRS": "jpigp_cor:CurrentAssetsIFRS",
            "jpigp_cor:FinishedGoodsCAIFRS": "jpigp_cor:CurrentAssetsIFRS",
        },
    ),
    (
        "equity",
        "日本基準",
        {
            "jppfs_cor:ShareholdersEquity": NET_ASSETS,
            "jppfs_cor:ValuationAndTranslationAdjustments": NET_ASSETS,
        },
    ),
]


@pytest.mark.parametrize(
    ("x_item", "x_standard", "x_parts", "x_missing"),
    [
        (item, standard, parts, missing)
        for item, standard, parts in PART_SECTIONS
        for missing in parts
    ],
)
def test_002_SPEC_13_confirms_the_section_that_the_missing_line_belongs_to(
    x_item, x_standard, x_parts, x_missing
):
    p_written = [x_concept for x_concept in x_parts if x_concept != x_missing]
    # 合計が合うのは、記載のない行が属する区分だけ。
    p_total = x_parts[x_missing]
    p_results = deriveRows(
        *buildSection(p_total, 100, {"jppfs_cor:OtherLine": 100}),
        *[buildRow(x_concept, 10) for x_concept in p_written],
        x_standard=x_standard,
    )
    assert p_results[x_item].value == 10 * len(p_written)


def test_002_SPEC_13_has_a_section_for_every_part_line_in_the_table():
    p_tested = {(item, standard): set(parts) for item, standard, parts in PART_SECTIONS}
    p_mapped = {
        (x_item, x_standard): {
            x_concept
            for x_slot in itemMap().parts(x_item, x_standard)
            for x_concept in x_slot
        }
        for x_item in items.ITEMS
        for x_standard in ("日本基準", "IFRS", "米国基準")
        if itemMap().parts(x_item, x_standard)
    }
    assert p_mapped == p_tested


# ここから、まとめた行（002-SPEC-14・32）。

MERGED_DEBT = "社債及び借入金"
INCLUDED = "まとめた科目に含まれる："


def buildMergedRow(x_name, x_items, x_section, x_value=100 * OKU, **x_overrides):
    """会社独自の要素の、まとめた行。"""
    return buildRow(
        f"{builders.COMPANY_PREFIX}:Merged",
        x_value,
        section=x_section,
        row_name=x_name,
        merged_items=x_items,
        **x_overrides,
    )


def buildInventories(x_value=100 * OKU):
    """内訳が計算リンクにない「棚卸資産」の1行。"""
    return buildRow(
        "jppfs_cor:Inventories",
        x_value,
        section="jppfs_cor:CurrentAssets",
        row_name="棚卸資産",
        merged_items=("finished_goods", "work_in_process", "raw_materials"),
    )


def test_002_AC_19_01_keeps_the_items_of_a_merged_line_as_missing():
    p_current = f"{builders.COMPANY_PREFIX}:BondsAndBorrowingsCL"
    p_noncurrent = f"{builders.COMPANY_PREFIX}:BondsAndBorrowingsNCL"
    p_filing = xbrl.read_filing(
        builders.buildXbrlZip(
            [
                builders.buildFact(CURRENT, "100000000"),
                builders.buildFact(p_current, "100000000", x_name=MERGED_DEBT),
                builders.buildFact(NONCURRENT, "50000000"),
                builders.buildFact(p_noncurrent, "50000000", x_name=MERGED_DEBT),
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
    p_results = derive.derive_items(p_rows, itemMap())
    p_included = (
        "bonds",
        "short_term_borrowings",
        "current_portion_of_long_term_borrowings",
        "long_term_borrowings",
    )
    for item in p_included:
        assertUnconfirmed(p_results[item], INCLUDED + MERGED_DEBT)
    # リース債務とコマーシャル・ペーパーは明細表で決める。
    # この書類には明細表がない（003-SPEC-11、003-SPEC-12）。
    for item in ("lease_obligations", "commercial_papers"):
        assertUnconfirmed(p_results[item], "明細表を読み取れない")
    # まとめた行の名前と値は、行として残る。
    assert [
        (row.row_name, row.value, set(row.merged_items))
        for row in p_rows.rows
        if row.merged_items and not row.is_total
    ] == [
        (MERGED_DEBT, 100_000_000, set(p_included)),
        (MERGED_DEBT, 50_000_000, set(p_included)),
    ]


@pytest.mark.parametrize(
    ("x_item", "x_concept"),
    [("bonds", "jppfs_cor:BondsPayable"), ("lease_obligations", LEASE_NCL)],
)
def test_002_AC_19_01_keeps_no_partial_sum_of_an_item_in_a_merged_line(
    x_item, x_concept
):
    # 流動負債は、まとめた行だけで合計と合う。
    p_total = buildRow(CURRENT, 100 * OKU, section=CURRENT, is_total=True)
    p_merged = buildMergedRow("社債、借入金及びリース負債", (x_item,), CURRENT)
    p_results = deriveRows(
        p_total,
        p_merged,
        *buildNoncurrent(),
        buildRow(x_concept, 70 * OKU),
    )
    assertUnconfirmed(p_results[x_item], UNCHECKED_PART)


def test_002_AC_19_01_does_not_put_zero_into_an_item_of_a_merged_line():
    # 区分の合計がなくても、理由はまとめた科目。
    p_results = deriveRows(buildInventories())
    for item in ("finished_goods", "work_in_process", "raw_materials"):
        assertUnconfirmed(p_results[item], INCLUDED + "棚卸資産")


def test_002_AC_19_01_keeps_the_own_value_of_an_item_in_a_merged_line():
    p_results = deriveRows(
        buildInventories(),
        buildRow("jppfs_cor:WorkInProcess", 30 * OKU),
        buildRow("jppfs_cor:Merchandise", 10 * OKU),
        buildRow("jppfs_cor:FinishedGoods", 20 * OKU),
    )
    assert p_results["work_in_process"].value == 30 * OKU
    assert p_results["finished_goods"].value == 30 * OKU
    assertUnconfirmed(p_results["raw_materials"], INCLUDED + "棚卸資産")


def test_002_SPEC_14_ignores_a_merged_line_written_as_a_dash():
    p_dash = buildMergedRow(
        MERGED_DEBT, ("bonds",), CURRENT, x_value=None, written=extract.DASH
    )
    p_results = deriveRows(*buildCurrent(), p_dash, *buildNoncurrent())
    assertZero(p_results["bonds"])


def test_002_AC_19_03_keeps_the_value_and_name_of_a_line_with_an_unlisted_subject():
    p_concept = "jppfs_cor:RawMaterialsAndSupplies"
    p_results = deriveFiling(
        builders.buildFact(p_concept, "5000000", x_name="原材料及び貯蔵品")
    )
    p_result = p_results["raw_materials"]
    assert (p_result.value, p_result.status, p_result.row_name) == (
        5_000_000,
        "値あり",
        "原材料及び貯蔵品",
    )


def test_002_SPEC_32_adds_a_line_with_an_unlisted_subject_as_a_part():
    p_concept = "jppfs_cor:FinishedGoods"
    p_results = deriveRows(
        buildRow("jppfs_cor:Merchandise", 10 * OKU),
        buildRow(p_concept, 20 * OKU, row_name="製品及び半製品"),
    )
    p_result = p_results["finished_goods"]
    assert p_result.value == 30 * OKU
    assert ("足した行", extract.NO_SECTION, p_concept) in listBasis(p_result)


# ここから、合計の確認（002-SPEC-16）。

ASSET_FORMULA = ("total_assets", "total_liabilities", "net_assets")
PROFIT_FORMULA = ("net_sales", "cost_of_sales", "gross_profit")
ASSET_REASON = "合計が合わない：資産合計＝負債合計＋純資産合計"
PROFIT_REASON = "合計が合わない：売上高−売上原価＝売上総利益"


def buildFormulaRows(x_assetGap=0, x_profitGap=0):
    """2つの式の6行。左辺を、それぞれの差の分だけ大きくする。"""
    return [
        buildRow("jppfs_cor:Assets", 500 * OKU + x_assetGap),
        buildRow("jppfs_cor:Liabilities", 300 * OKU),
        buildRow("jppfs_cor:NetAssets", 200 * OKU),
        buildRow("jppfs_cor:NetSales", 1000 * OKU + x_profitGap),
        buildRow("jppfs_cor:CostOfSales", 600 * OKU),
        buildRow("jppfs_cor:GrossProfit", 400 * OKU),
    ]


def listReviewed(x_results):
    """「要確認」が付いた項目の名前。"""
    return [
        x_item for x_item, x_result in x_results.items() if x_result.status == "要確認"
    ]


def assertMismatch(x_results, x_items, x_values, x_reason):
    """式の3つの値は書類の値のまま、「要確認」と理由が付く。"""
    assert [
        (x_results[item].value, x_results[item].status, x_results[item].reason)
        for item in x_items
    ] == [(value, "要確認", x_reason) for value in x_values]


def test_002_AC_07_01_marks_nothing_when_both_formulas_hold():
    p_results = deriveRows(*buildFormulaRows())
    assert listReviewed(p_results) == []
    assert p_results["total_assets"].value == 500 * OKU
    assert p_results["gross_profit"].value == 400 * OKU


def test_002_AC_07_02_marks_the_three_balance_values_and_keeps_them():
    p_results = deriveRows(*buildFormulaRows(x_assetGap=100 * OKU))
    assertMismatch(
        p_results, ASSET_FORMULA, (600 * OKU, 300 * OKU, 200 * OKU), ASSET_REASON
    )
    assert set(listReviewed(p_results)) == set(ASSET_FORMULA)
    p_result = p_results["total_assets"]
    assert (p_result.doc_id, p_result.unit) == ("S100AAAA", 1_000_000)


def test_002_AC_07_03_marks_the_three_profit_values_and_keeps_them():
    p_results = deriveRows(*buildFormulaRows(x_profitGap=100 * OKU))
    assertMismatch(
        p_results, PROFIT_FORMULA, (1100 * OKU, 600 * OKU, 400 * OKU), PROFIT_REASON
    )
    assert set(listReviewed(p_results)) == set(PROFIT_FORMULA)


@pytest.mark.parametrize("x_gap", [2_000_000, -2_000_000])
def test_002_AC_07_04_accepts_a_gap_of_twice_the_unit(x_gap):
    p_results = deriveRows(*buildFormulaRows(x_assetGap=x_gap, x_profitGap=x_gap))
    assert listReviewed(p_results) == []


@pytest.mark.parametrize("x_gap", [3_000_000, -3_000_000])
def test_002_AC_07_05_marks_a_gap_over_twice_the_unit(x_gap):
    p_results = deriveRows(*buildFormulaRows(x_assetGap=x_gap, x_profitGap=x_gap))
    assert set(listReviewed(p_results)) == set(ASSET_FORMULA + PROFIT_FORMULA)


@pytest.mark.parametrize(("x_index", "x_unit"), [(0, 1_000), (1, 1_000), (2, 1_000)])
def test_002_SPEC_16_uses_the_largest_unit_of_the_three_values(x_index, x_unit):
    p_rows = buildFormulaRows(x_assetGap=2_000_000)
    p_rows[x_index] = replace(p_rows[x_index], unit=x_unit)
    assert listReviewed(deriveRows(*p_rows)) == []


@pytest.mark.parametrize("x_written", [None, "abc"])
@pytest.mark.parametrize("x_index", range(6))
def test_002_SPEC_16_does_not_compare_a_formula_with_a_value_that_is_not_a_number(
    x_index, x_written
):
    p_rows = buildFormulaRows(x_assetGap=100 * OKU, x_profitGap=100 * OKU)
    # x_written が None なら行がなく、文字列なら読めない値。
    if x_written is None:
        del p_rows[x_index]
    else:
        p_rows[x_index] = replace(p_rows[x_index], value=None, written=x_written)
    p_results = deriveRows(*p_rows)
    p_compared, p_skipped = (
        (PROFIT_FORMULA, ASSET_FORMULA)
        if x_index < 3
        else (ASSET_FORMULA, PROFIT_FORMULA)
    )
    for item in p_compared:
        assert p_results[item].status == "要確認"
    for item in p_skipped:
        assert not (p_results[item].reason or "").startswith("合計が合わない")


# ここから、優先株・種類株と劣後債の有無（002-SPEC-33）。

FLAGS = ("has_preferred_shares", "has_subordinated_bonds")
UNREADABLE_SCHEDULE = "明細を読み取れない"


def buildScheduleRows(x_section, *x_names, **x_overrides):
    """株式の明細か社債の明細の行。名前だけを持ち、値は持たない。"""
    p_fields = {"section": x_section, "unit": 1} | x_overrides
    return [
        buildRow(str(x_number), row_name=x_name, **p_fields)
        for x_number, x_name in enumerate(x_names, start=1)
    ]


def buildScheduleFacts(x_classes, x_bonds):
    """株式の明細の種類と、社債明細表の銘柄を持つ架空の値。"""
    p_members = ("OrdinaryShareMember", "ClassAPreferredSharesMember")
    p_table = builders.buildScheduleTable(
        [("銘柄", "発行年月日"), *[(x_bond, "2021年6月1日") for x_bond in x_bonds]]
    )
    return [
        builders.buildFact("jppfs_cor:BondsPayable", "5000000"),
        *[
            builders.buildShareClass(x_member, x_class)
            for x_member, x_class in zip(p_members, x_classes)
        ],
        builders.buildBondSchedule(p_table),
    ]


def listFlags(x_results):
    return [
        (x_results[x_item].value, x_results[x_item].status, x_results[x_item].reason)
        for x_item in FLAGS
    ]


def test_002_AC_22_01_marks_no_preferred_shares_and_no_subordinated_bonds():
    p_results = deriveFiling(*buildScheduleFacts(["普通株式"], ["第1回無担保社債"]))
    assert listFlags(p_results) == [("なし", "値あり", None)] * 2


@pytest.mark.parametrize(
    "x_name", ["普通株式（注）", "普通株式 (注)1,2", "普通株式\n（注１）", "普通株式※"]
)
def test_002_AC_22_01_reads_ordinary_shares_written_with_a_note(x_name):
    p_results = deriveRows(*buildScheduleRows(extract.SHARE_SECTION, x_name))
    assert p_results["has_preferred_shares"].value == "なし"


def test_002_AC_22_02_marks_preferred_shares_and_subordinated_bonds():
    p_results = deriveFiling(
        *buildScheduleFacts(
            ["普通株式", "Ａ種優先株式"],
            ["第1回無担保社債", "第2回無担保社債\n（劣後特約付）"],
        )
    )
    assert listFlags(p_results) == [("あり", "値あり", None)] * 2


def test_002_AC_22_02_keeps_a_redeemed_subordinated_bond_when_the_balance_is_zero():
    p_results = deriveRows(
        *buildCurrent(),
        *buildNoncurrent(),
        *buildScheduleRows(extract.BOND_SECTION, "第1回劣後特約付社債"),
    )
    assertZero(p_results["bonds"])
    assert p_results["has_subordinated_bonds"].value == "あり"


@pytest.mark.parametrize(
    "x_bondRows",
    [
        # 社債の残高がある。
        [buildRow("jppfs_cor:BondsPayable", 30 * OKU)],
        # 社債の残高が分からない。
        [],
    ],
)
def test_002_AC_22_03_marks_the_flags_as_missing_without_a_schedule(x_bondRows):
    p_results = deriveRows(*x_bondRows)
    assert listFlags(p_results) == [(None, "データ不足", UNREADABLE_SCHEDULE)] * 2


def test_002_AC_22_04_marks_no_subordinated_bonds_when_the_balance_is_zero():
    p_results = deriveRows(*buildCurrent(), *buildNoncurrent())
    assertZero(p_results["bonds"])
    p_result = p_results["has_subordinated_bonds"]
    assert (p_result.value, p_result.status, p_result.reason) == (
        "なし",
        "値あり",
        None,
    )
    assert p_result.doc_id == "S100AAAA"


@pytest.mark.parametrize("x_section", [extract.SHARE_SECTION, extract.BOND_SECTION])
def test_002_AC_22_01_does_not_take_an_item_from_a_schedule_line(x_section):
    # 明細の名前が項目の言い換えと同じでも、値のない行は項目の行にしない。
    p_results = deriveRows(*buildScheduleRows(x_section, "コマーシャル・ペーパー"))
    assertMissing(p_results["commercial_papers"])


def test_002_AC_22_01_confirms_zero_beside_a_bond_named_like_an_item():
    p_results = deriveRows(
        *buildCurrent(),
        *buildNoncurrent(),
        *buildScheduleRows(extract.BOND_SECTION, "コマーシャル・ペーパー"),
    )
    assertZero(p_results["commercial_papers"])
    assert p_results["has_subordinated_bonds"].value == "なし"


def test_002_SPEC_33_records_the_document_of_the_schedule():
    p_results = deriveRows(
        *buildScheduleRows(extract.SHARE_SECTION, "普通株式", doc_id="S100BBBB"),
        *buildScheduleRows(extract.BOND_SECTION, "第1回社債", doc_id="S100CCCC"),
    )
    assert [p_results[x_item].doc_id for x_item in FLAGS] == ["S100BBBB", "S100CCCC"]


NET_SALES = "jppfs_cor:NetSales"
NET_INCOME = "jppfs_cor:ProfitLossAttributableToOwnersOfParent"


def buildYear(*x_rows):
    return extract.YearRows(
        period_start=date(2025, 4, 1),
        period_end=date(2026, 3, 31),
        standard="日本基準",
        consolidated=True,
        rows=list(x_rows),
    )


def buildFiled(x_docId, x_day, *x_rows):
    """2026年6月の x_day 日に提出した書類の行。"""
    return buildYear(
        *[
            replace(row, doc_id=x_docId, submitted_at=datetime(2026, 6, x_day))
            for row in x_rows
        ]
    )


def buildOriginal(*x_rows):
    return buildFiled(
        "S100AAAA",
        1,
        buildRow(NET_SALES, 500 * OKU),
        buildRow(NET_INCOME, 40 * OKU),
        *x_rows,
    )


def listRows(x_year):
    """行の並びによらずに比べるための形。"""
    return sorted(x_year.rows, key=lambda x_row: (x_row.section, x_row.concept))


def test_002_AC_09_03_replaces_the_sales_with_the_value_of_the_correction():
    p_correction = buildFiled("S100BBBB", 10, buildRow(NET_SALES, 480 * OKU))
    p_merged = derive.overlay(buildOriginal(), p_correction)
    p_results = derive.derive_items(p_merged, itemMap())
    p_sales = p_results["net_sales"]
    assert (p_sales.value, p_sales.doc_id) == (480 * OKU, "S100BBBB")
    # 訂正に書かれていない行は変えない。
    p_income = p_results["net_income"]
    assert (p_income.value, p_income.doc_id) == (40 * OKU, "S100AAAA")
    assert len(p_merged.rows) == 2


def test_002_AC_09_03_adds_a_line_written_only_in_the_correction():
    p_correction = buildFiled("S100BBBB", 10, buildRow("jppfs_cor:GrossProfit", OKU))
    p_merged = derive.overlay(buildOriginal(), p_correction)
    assert derive.derive_items(p_merged, itemMap())["gross_profit"].value == OKU


def test_002_AC_09_03_gives_the_same_rows_when_an_older_correction_comes_later():
    p_older = buildFiled(
        "S100BBBB",
        10,
        buildRow(NET_SALES, 480 * OKU),
        buildRow(NET_INCOME, 30 * OKU),
    )
    p_newer = buildFiled("S100CCCC", 20, buildRow(NET_SALES, 470 * OKU))
    p_inOrder = derive.overlay(derive.overlay(buildOriginal(), p_older), p_newer)
    p_late = derive.overlay(derive.overlay(buildOriginal(), p_newer), p_older)
    assert listRows(p_late) == listRows(p_inOrder)
    assert [(row.value, row.doc_id) for row in listRows(p_late)] == [
        (470 * OKU, "S100CCCC"),
        (30 * OKU, "S100BBBB"),
    ]


def test_002_AC_09_03_orders_corrections_filed_at_the_same_time_by_document_id():
    p_first = buildFiled("S100BBBB", 10, buildRow(NET_SALES, 480 * OKU))
    p_second = buildFiled("S100CCCC", 10, buildRow(NET_SALES, 470 * OKU))
    p_merged = derive.overlay(derive.overlay(buildOriginal(), p_second), p_first)
    assert listRows(p_merged)[0].doc_id == "S100CCCC"


@pytest.mark.parametrize("x_withTotals", [True, False])
def test_002_AC_09_03_treats_a_dash_line_of_the_correction_as_not_written(x_withTotals):
    p_bonds = "jppfs_cor:BondsPayable"
    p_rows = (
        [*buildCurrent(), *buildNoncurrent()] if x_withTotals else []
    ) + buildSection(NONCURRENT, 30 * OKU, {p_bonds: 30 * OKU})[1:]
    p_dash = buildRow(p_bonds, written=extract.DASH, section=NONCURRENT)
    p_merged = derive.overlay(
        buildOriginal(*p_rows), buildFiled("S100BBBB", 10, p_dash)
    )
    p_result = derive.derive_items(p_merged, itemMap())["bonds"]
    if x_withTotals:
        assertZero(p_result)
    else:
        assert (p_result.value, p_result.status) == (None, "データ不足")


def test_002_AC_09_03_replaces_a_line_written_without_its_section():
    # 計算リンクのない訂正の行は、区分がない。区分の中の行の値も置き換える。
    p_original = buildOriginal(*buildCurrent())
    p_concept = "jppfs_cor:NotesAndAccountsPayableTrade"
    p_correction = buildFiled("S100BBBB", 10, buildRow(p_concept, 200 * OKU))
    p_merged = derive.overlay(p_original, p_correction)
    p_values = {
        row.section: (row.value, row.doc_id)
        for row in p_merged.rows
        if row.concept == p_concept
    }
    assert p_values[CURRENT] == (200 * OKU, "S100BBBB")


@pytest.mark.parametrize("x_section", [extract.SHARE_SECTION, extract.BOND_SECTION])
def test_002_AC_09_03_replaces_a_whole_schedule(x_section):
    p_original = buildOriginal(*buildScheduleRows(x_section, "一", "二"))
    p_newer = buildFiled("S100CCCC", 20, *buildScheduleRows(x_section, "三"))
    p_older = buildFiled("S100BBBB", 10, *buildScheduleRows(x_section, "四", "五"))
    # 明細のない訂正は、前の明細を残す。
    p_without = buildFiled("S100DDDD", 25, buildRow(NET_SALES, 480 * OKU))
    p_merged = p_original
    for correction in (p_newer, p_older, p_without):
        p_merged = derive.overlay(p_merged, correction)
    p_names = [row.row_name for row in p_merged.rows if row.section == x_section]
    assert p_names == ["三"]


def test_002_AC_09_03_does_not_change_the_rows_passed_in():
    p_original = buildOriginal(*buildScheduleRows(extract.BOND_SECTION, "一"))
    p_correction = buildFiled(
        "S100BBBB",
        10,
        buildRow(NET_SALES, 480 * OKU),
        *buildScheduleRows(extract.BOND_SECTION, "二"),
    )
    p_before = (list(p_original.rows), list(p_correction.rows))
    derive.overlay(p_original, p_correction)
    assert (p_original.rows, p_correction.rows) == p_before


# ここから、借入金等明細表の行の扱い（003-SPEC-01・16・19）。
def buildDebtLines(*x_names):
    """借入金等明細表の行。値は百万円単位。"""
    return [
        buildRow(
            f"1-{x_number}",
            100 * OKU,
            section=extract.DEBT_SECTION,
            row_name=x_name,
        )
        for x_number, x_name in enumerate(x_names, start=1)
    ]


def test_003_SPEC_01_does_not_take_a_balance_item_from_a_debt_schedule_line():
    p_lines = buildDebtLines(
        "短期借入金", "コマーシャル・ペーパー", "長期借入金", "合計"
    )

    p_results = deriveRows(*buildCurrent(), *p_lines)

    p_expected = deriveRows(*buildCurrent())
    p_fromSchedule = (
        "short_term_borrowings",
        "commercial_papers",
        "long_term_borrowings",
    )
    # 貸借対照表の行としては拾わず、明細表の金額として使う（003-SPEC-04）。
    for item in p_fromSchedule:
        p_result = p_results.pop(item)
        del p_expected[item]
        assert p_result.value == 100 * OKU
        assert [basis.kind for basis in p_result.basis] == ["明細表の金額"]
    # 明細表にない項目は、合計（100億）が行の和と合わないので0にしない（003-AC-04-02）。
    for item in ("current_portion_of_long_term_borrowings", "lease_obligations"):
        p_result = p_results.pop(item)
        del p_expected[item]
        assert (p_result.value, p_result.status, p_result.reason) == (
            None,
            "データ不足",
            "書類に記載がなく、合計で確かめられない",
        )
    assert p_results == p_expected


@pytest.mark.parametrize("x_newer", [["三"], [None]], ids=["lines", "unreadable-mark"])
def test_003_SPEC_16_replaces_the_whole_debt_schedule(x_newer):
    p_original = buildOriginal(*buildDebtLines("一", "二"))
    p_correction = buildFiled("S100CCCC", 20, *buildDebtLines(*x_newer))
    # 明細表のない訂正は、前の明細表を残す。
    p_without = buildFiled("S100DDDD", 25, buildRow(NET_SALES, 480 * OKU))

    p_merged = derive.overlay(derive.overlay(p_original, p_correction), p_without)

    assert [
        (row.row_name, row.doc_id)
        for row in p_merged.rows
        if row.section == extract.DEBT_SECTION
    ] == [(x_name, "S100CCCC") for x_name in x_newer]


@pytest.mark.parametrize("x_names", [["三"], [None]], ids=["lines", "unreadable-mark"])
def test_003_SPEC_16_does_not_add_a_schedule_to_a_year_saved_without_one(x_names):
    # 元の年度に明細表の行も印の行もない（この機能より前に保存した）場合（OQ-03）。
    p_correction = buildFiled(
        "S100CCCC",
        20,
        buildRow(NET_SALES, 480 * OKU),
        *buildDebtLines(*x_names),
    )

    p_merged = derive.overlay(buildOriginal(), p_correction)

    assert [row for row in p_merged.rows if row.section == extract.DEBT_SECTION] == []
    # 明細表のほかの行は重ねる。
    p_sales = derive.derive_items(p_merged, itemMap())["net_sales"]
    assert (p_sales.value, p_sales.doc_id) == (480 * OKU, "S100CCCC")


DEBT_ITEM_NAMES = (
    "short_term_borrowings",
    "commercial_papers",
    "current_portion_of_long_term_borrowings",
    "long_term_borrowings",
    "lease_obligations",
)


def test_003_AC_08_01_keeps_the_002_results_of_an_ifrs_filing_without_a_schedule():
    # 003-SPEC-19
    p_filing = xbrl.read_filing(
        builders.buildXbrlZip(
            [
                builders.buildFact("jpigp_cor:BorrowingsNCLIFRS", "300000000"),
                builders.buildFact("jpigp_cor:LeaseLiabilitiesCLIFRS", "20000000"),
                builders.buildFact("jpigp_cor:LeaseLiabilitiesNCLIFRS", "70000000"),
            ],
            x_standard="IFRS",
        )
    )
    p_rows = extract.extract_year(p_filing, itemMap(), "current")

    p_results = derive.derive_items(p_rows, itemMap())

    assert [
        (p_results[item].value, p_results[item].status, p_results[item].reason)
        for item in DEBT_ITEM_NAMES
    ] == [
        (None, "データ不足", "書類に記載がない"),
        (None, "データ不足", "書類に記載がない"),
        (None, "データ不足", "書類に記載がない"),
        (300_000_000, "値あり", None),
        (90_000_000, "値あり", None),
    ]
