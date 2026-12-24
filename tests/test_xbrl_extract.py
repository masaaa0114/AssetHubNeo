"""XBRL の ZIP の読み取り（002-SPEC-07・09・15）。"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from assethub.data import derive, extract, items, xbrl
from tests import builders

CONSOLIDATED_AXIS = "jppfs_cor:ConsolidatedOrNonConsolidatedAxis"
SINGLE = ((CONSOLIDATED_AXIS, "jppfs_cor:NonConsolidatedMember"),)
CURRENT_END = xbrl.Context(None, date(2026, 3, 31), ())
PRIOR_END = xbrl.Context(None, date(2025, 3, 31), ())
CURRENT_SINGLE_END = xbrl.Context(None, date(2026, 3, 31), SINGLE)
CURRENT_YEAR = xbrl.Context(date(2025, 4, 1), date(2026, 3, 31), ())
BALANCE_ROLE = "http://disclosure.edinet-fsa.go.jp/role/jppfs/"


def readFacts(*x_facts, **x_options):
    return xbrl.read_filing(builders.buildXbrlZip(list(x_facts), **x_options))


def factOf(x_filing, x_concept, x_context=CURRENT_END):
    p_found = [
        fact
        for fact in x_filing.facts
        if fact.concept == x_concept and fact.context == x_context
    ]
    assert len(p_found) == 1
    return p_found[0]


def test_002_AC_08_02_keeps_unreadable_amount_as_text():
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:CashAndDeposits", "該当なし"),
        builders.buildFact("jppfs_cor:Assets", "5000000"),
    )

    assert factOf(p_filing, "jppfs_cor:CashAndDeposits").value == "該当なし"
    assert factOf(p_filing, "jppfs_cor:Assets").value == 5000000


@pytest.mark.parametrize("x_text", ["1,234", "1_000", "１２３", "NaN", "1e3", "－"])
def test_002_AC_08_02_does_not_turn_other_notations_into_numbers(x_text):
    p_filing = readFacts(builders.buildFact("jppfs_cor:Assets", x_text))

    assert factOf(p_filing, "jppfs_cor:Assets").value == x_text


@pytest.mark.parametrize(
    ("x_text", "x_expected"),
    [
        ("1234000000", 1234000000),
        ("-500", -500),
        ("0", 0),
        ("123.45", Decimal("123.45")),
        ("-0.5", Decimal("-0.5")),
        ("9007199254740993", 9007199254740993),
    ],
)
def test_reads_numbers_as_int_or_decimal(x_text, x_expected):
    p_filing = readFacts(builders.buildFact("jppfs_cor:Assets", x_text))

    p_value = factOf(p_filing, "jppfs_cor:Assets").value
    assert p_value == x_expected
    assert type(p_value) is type(x_expected)


@pytest.mark.parametrize("x_value", [None, ""])
def test_keeps_empty_value_as_empty_text(x_value):
    p_filing = readFacts(builders.buildFact("jppfs_cor:Assets", x_value))

    assert factOf(p_filing, "jppfs_cor:Assets").value == ""


@pytest.mark.parametrize(
    ("x_decimals", "x_unit"),
    [
        ("-6", 1000000),
        ("-3", 1000),
        ("0", 1),
        ("2", Decimal("0.01")),
        ("INF", 1),
        (None, 1),
    ],
)
def test_takes_display_unit_from_decimals(x_decimals, x_unit):
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:Assets", "1000000", x_decimals=x_decimals)
    )

    p_unit = factOf(p_filing, "jppfs_cor:Assets").unit
    assert p_unit == x_unit
    assert type(p_unit) is type(x_unit)


def test_reads_period_and_members_of_each_value():
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:Assets", "3", "CurrentYearInstant"),
        builders.buildFact("jppfs_cor:Assets", "2", "Prior1YearInstant"),
        builders.buildFact(
            "jppfs_cor:Assets", "1", "CurrentYearInstant_NonConsolidatedMember"
        ),
        builders.buildFact("jppfs_cor:NetSales", "4", "CurrentYearDuration"),
    )

    assert factOf(p_filing, "jppfs_cor:Assets").value == 3
    assert factOf(p_filing, "jppfs_cor:Assets", PRIOR_END).value == 2
    assert factOf(p_filing, "jppfs_cor:Assets", CURRENT_SINGLE_END).value == 1
    assert factOf(p_filing, "jppfs_cor:NetSales", CURRENT_YEAR).value == 4


def test_reads_company_specific_concept():
    p_concept = f"{builders.COMPANY_PREFIX}:SpecialReserve"

    p_filing = readFacts(builders.buildFact(p_concept, "7"))

    assert factOf(p_filing, p_concept).value == 7


def test_reads_standard_consolidation_and_period_dates():
    p_filing = readFacts(x_standard="IFRS", x_consolidated=False)

    assert p_filing.standard == "IFRS"
    assert p_filing.consolidated is False
    assert p_filing.current == xbrl.Period(date(2025, 4, 1), date(2026, 3, 31))
    assert p_filing.prior == xbrl.Period(date(2024, 4, 1), date(2025, 3, 31))


def test_reads_calculation_sections_with_signs_for_each_role():
    p_filing = readFacts(
        x_sections={
            "rol_ConsolidatedBalanceSheet": {
                "jppfs_cor:CurrentAssets": {
                    "jppfs_cor:CashAndDeposits": "1",
                    "jppfs_cor:AllowanceForDoubtfulAccountsCA": "-1.0",
                }
            },
            "rol_BalanceSheet": {
                "jppfs_cor:CurrentAssets": {
                    f"{builders.COMPANY_PREFIX}:SpecialReserve": "1"
                }
            },
        }
    )

    assert p_filing.sections == {
        BALANCE_ROLE + "rol_ConsolidatedBalanceSheet": {
            "jppfs_cor:CurrentAssets": {
                "jppfs_cor:CashAndDeposits": 1,
                "jppfs_cor:AllowanceForDoubtfulAccountsCA": -1,
            }
        },
        BALANCE_ROLE + "rol_BalanceSheet": {
            "jppfs_cor:CurrentAssets": {f"{builders.COMPANY_PREFIX}:SpecialReserve": 1}
        },
    }


def test_takes_row_name_from_the_body_before_the_label_linkbase():
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:CashAndDeposits", "1", x_name="現金及び預金"),
        builders.buildFact(
            "jppfs_cor:CashAndDeposits",
            "2",
            "CurrentYearInstant_NonConsolidatedMember",
            x_name="現金預金",
        ),
        x_labels={"jppfs_cor:CashAndDeposits": "名称リンクの名前"},
    )

    p_concept = "jppfs_cor:CashAndDeposits"
    assert p_filing.row_names[p_concept, CURRENT_END] == "現金及び預金"
    assert p_filing.row_names[p_concept, CURRENT_SINGLE_END] == "現金預金"


def test_takes_japanese_label_when_the_body_has_no_row():
    p_concept = f"{builders.COMPANY_PREFIX}:SpecialReserve"

    p_filing = readFacts(
        builders.buildFact(p_concept, "7"),
        builders.buildFact("jppfs_cor:Assets", "8"),
        x_labels={p_concept: "特別積立金"},
    )

    assert p_filing.row_names == {(p_concept, CURRENT_END): "特別積立金"}


def test_keeps_the_first_row_name_in_the_body():
    p_concept = "jppfs_cor:CashAndDeposits"
    p_value = builders.buildInlineValue(p_concept)
    p_bodies = [
        f"<table><tr><th></th><td>現金及び預金</td><td>※1 {p_value}</td></tr></table>",
        f"<table><tr><td>現金及び預金勘定</td><td>{p_value}</td></tr></table>",
    ]

    p_filing = readFacts(builders.buildFact(p_concept, "1"), x_bodies=p_bodies)

    assert p_filing.row_names[p_concept, CURRENT_END] == "現金及び預金"


def test_takes_row_name_from_the_inner_table_of_a_layout_table():
    p_concept = "jppfs_cor:Assets"
    p_value = builders.buildInlineValue(p_concept)
    p_inner = f"<table><tr><td>資産合計</td><td>{p_value}</td></tr></table>"
    p_body = f"<table><tr><td>外側の見出し</td><td>{p_inner}</td></tr></table>"

    p_filing = readFacts(builders.buildFact(p_concept, "1"), x_bodies=[p_body])

    assert p_filing.row_names[p_concept, CURRENT_END] == "資産合計"


def test_ignores_the_audit_report():
    p_audit = builders.buildXbrlZip([])

    p_filing = readFacts(
        builders.buildFact("jppfs_cor:Assets", "1"),
        x_extraFiles={"XBRL/AuditDoc/jpaud-aar-cn-001.xbrl": p_audit},
    )

    assert factOf(p_filing, "jppfs_cor:Assets").value == 1


@pytest.mark.parametrize(
    "x_content",
    [
        b"not a zip",
        builders.buildZip(),
        builders.buildXbrlZip(
            [],
            x_extraFiles={f"{builders.PUBLIC_DOC}{builders.XBRL_NAME}.xbrl": "<broken"},
        ),
        builders.buildXbrlZip(
            [], x_extraFiles={f"{builders.PUBLIC_DOC}second.xbrl": "<second/>"}
        ),
    ],
    ids=["not-zip", "no-dei", "broken-xml", "two-instances"],
)
def test_rejects_a_filing_it_cannot_read(x_content):
    with pytest.raises(xbrl.UnreadableFiling):
        xbrl.read_filing(x_content)


# ここから、項目の定義と年度の行の取り出し（002-SPEC-07・21）。
ITEM_MAP_PATH = Path(items.__file__).with_name("item_map.toml")
INSTANT = ("CurrentYearInstant", "Prior1YearInstant")
DURATION = ("CurrentYearDuration", "Prior1YearDuration")

# 1行で表す項目の、固定データの要素名と期間の形。
JGAAP_ITEMS = {
    "cash_and_deposits": ("jppfs_cor:CashAndDeposits", INSTANT),
    "securities": ("jppfs_cor:ShortTermInvestmentSecurities", INSTANT),
    "short_term_borrowings": ("jppfs_cor:ShortTermLoansPayable", INSTANT),
    "commercial_papers": ("jppfs_cor:CommercialPapersLiabilities", INSTANT),
    "current_portion_of_long_term_borrowings": (
        "jppfs_cor:CurrentPortionOfLongTermLoansPayable",
        INSTANT,
    ),
    "long_term_borrowings": ("jppfs_cor:LongTermLoansPayable", INSTANT),
    "trade_receivables": ("jppfs_cor:NotesAndAccountsReceivableTrade", INSTANT),
    "finished_goods": ("jppfs_cor:MerchandiseAndFinishedGoods", INSTANT),
    "work_in_process": ("jppfs_cor:WorkInProcess", INSTANT),
    "raw_materials": ("jppfs_cor:RawMaterialsAndSupplies", INSTANT),
    "total_assets": ("jppfs_cor:Assets", INSTANT),
    "current_assets": ("jppfs_cor:CurrentAssets", INSTANT),
    "current_liabilities": ("jppfs_cor:CurrentLiabilities", INSTANT),
    "property_plant_equipment": ("jppfs_cor:PropertyPlantAndEquipment", INSTANT),
    "goodwill": ("jppfs_cor:Goodwill", INSTANT),
    "intangible_assets": ("jppfs_cor:IntangibleAssets", INSTANT),
    "total_liabilities": ("jppfs_cor:Liabilities", INSTANT),
    "net_assets": ("jppfs_cor:NetAssets", INSTANT),
    "retained_earnings": ("jppfs_cor:RetainedEarnings", INSTANT),
    "treasury_shares": ("jppfs_cor:TreasuryStock", INSTANT),
    "net_sales": ("jppfs_cor:NetSales", DURATION),
    "cost_of_sales": ("jppfs_cor:CostOfSales", DURATION),
    "gross_profit": ("jppfs_cor:GrossProfit", DURATION),
    "sga_expenses": ("jppfs_cor:SellingGeneralAndAdministrativeExpenses", DURATION),
    "rd_expenses": (
        "jpcrp_cor:ResearchAndDevelopmentExpensesResearchAndDevelopmentActivities",
        DURATION,
    ),
    "operating_income": ("jppfs_cor:OperatingIncome", DURATION),
    "interest_expense": ("jppfs_cor:InterestExpensesNOE", DURATION),
    "extraordinary_income": ("jppfs_cor:ExtraordinaryIncome", DURATION),
    "extraordinary_loss": ("jppfs_cor:ExtraordinaryLoss", DURATION),
    "income_before_tax": ("jppfs_cor:IncomeBeforeIncomeTaxes", DURATION),
    "net_income": ("jppfs_cor:ProfitLossAttributableToOwnersOfParent", DURATION),
    "eps": ("jpcrp_cor:BasicEarningsLossPerShareSummaryOfBusinessResults", DURATION),
    "operating_cf": (
        "jppfs_cor:NetCashProvidedByUsedInOperatingActivities",
        DURATION,
    ),
    "investing_cf": (
        "jppfs_cor:NetCashProvidedByUsedInInvestmentActivities",
        DURATION,
    ),
    "depreciation": ("jppfs_cor:DepreciationAndAmortizationOpeCF", DURATION),
    "capex": ("jppfs_cor:PurchaseOfPropertyPlantAndEquipmentInvCF", DURATION),
    "dividends_paid": ("jppfs_cor:CashDividendsPaidFinCF", DURATION),
    "share_buybacks": ("jppfs_cor:PurchaseOfTreasuryStockFinCF", DURATION),
    "shares_issued": (
        "jpcrp_cor:TotalNumberOfIssuedSharesSummaryOfBusinessResults",
        INSTANT,
    ),
}
IFRS_ITEMS = {
    "cash_and_deposits": ("jpigp_cor:CashAndCashEquivalentsIFRS", INSTANT),
    "securities": ("jpigp_cor:MarketableSecuritiesCAIFRS", INSTANT),
    "current_portion_of_long_term_borrowings": (
        "jpigp_cor:CurrentPortionOfLongTermBorrowingsCLIFRS",
        INSTANT,
    ),
    "long_term_borrowings": ("jpigp_cor:BorrowingsNCLIFRS", INSTANT),
    "trade_receivables": ("jpigp_cor:TradeReceivablesCAIFRS", INSTANT),
    "finished_goods": ("jpigp_cor:MerchandiseAndFinishedGoodsCAIFRS", INSTANT),
    "work_in_process": ("jpigp_cor:WorkInProcessCAIFRS", INSTANT),
    "raw_materials": ("jpigp_cor:RawMaterialsCAIFRS", INSTANT),
    "total_assets": ("jpigp_cor:AssetsIFRS", INSTANT),
    "current_assets": ("jpigp_cor:CurrentAssetsIFRS", INSTANT),
    "current_liabilities": ("jpigp_cor:TotalCurrentLiabilitiesIFRS", INSTANT),
    "property_plant_equipment": ("jpigp_cor:PropertyPlantAndEquipmentIFRS", INSTANT),
    "goodwill": ("jpigp_cor:GoodwillIFRS", INSTANT),
    "intangible_assets": ("jpigp_cor:IntangibleAssetsIFRS", INSTANT),
    "total_liabilities": ("jpigp_cor:LiabilitiesIFRS", INSTANT),
    "net_assets": ("jpigp_cor:EquityIFRS", INSTANT),
    "equity": ("jpigp_cor:EquityAttributableToOwnersOfParentIFRS", INSTANT),
    "retained_earnings": ("jpigp_cor:RetainedEarningsIFRS", INSTANT),
    "treasury_shares": ("jpigp_cor:TreasurySharesIFRS", INSTANT),
    "net_sales": ("jpigp_cor:RevenueIFRS", DURATION),
    "cost_of_sales": ("jpigp_cor:CostOfSalesIFRS", DURATION),
    "gross_profit": ("jpigp_cor:GrossProfitIFRS", DURATION),
    "sga_expenses": (
        "jpigp_cor:SellingGeneralAndAdministrativeExpensesIFRS",
        DURATION,
    ),
    "rd_expenses": (
        (
            "jpigp_cor:ResearchAndDevelopmentExpenditureRecognizedAsExpense"
            "DuringPeriodIFRS"
        ),
        DURATION,
    ),
    "operating_income": ("jpigp_cor:OperatingProfitLossIFRS", DURATION),
    "interest_expense": ("jpigp_cor:InterestExpensesIFRS", DURATION),
    "income_before_tax": ("jpigp_cor:ProfitLossBeforeTaxIFRS", DURATION),
    "net_income": ("jpigp_cor:ProfitLossAttributableToOwnersOfParentIFRS", DURATION),
    "eps": ("jpigp_cor:BasicEarningsLossPerShareIFRS", DURATION),
    "operating_cf": (
        "jpigp_cor:NetCashProvidedByUsedInOperatingActivitiesIFRS",
        DURATION,
    ),
    "investing_cf": (
        "jpigp_cor:NetCashProvidedByUsedInInvestingActivitiesIFRS",
        DURATION,
    ),
    "depreciation": ("jpigp_cor:DepreciationAndAmortizationOpeCFIFRS", DURATION),
    "capex": ("jpigp_cor:PurchaseOfPropertyPlantAndEquipmentInvCFIFRS", DURATION),
    "dividends_paid": ("jpigp_cor:DividendsPaidFinCFIFRS", DURATION),
    "share_buybacks": (
        "jpigp_cor:PaymentsForPurchaseOfTreasurySharesFinCFIFRS",
        DURATION,
    ),
    "shares_issued": (
        (
            "jpcrp_cor:NumberOfIssuedSharesAsOfFiscalYearEndIssuedShares"
            "TotalNumberOfSharesEtc"
        ),
        INSTANT,
    ),
}


def itemMap():
    return items.load_item_map(ITEM_MAP_PATH)


def extractYear(x_facts, x_which="current", **x_options):
    p_filing = readFacts(*x_facts, **x_options)
    return extract.extract_year(p_filing, itemMap(), x_which)


def itemValue(x_rows, x_item):
    """項目の1行の値。候補の要素名を優先順に探す。"""
    p_values = {row.concept: row.value for row in x_rows.rows}
    p_concepts = itemMap().concepts(x_item, x_rows.standard, x_rows.consolidated)
    return next((p_values[c] for c in p_concepts if c in p_values), None)


def partValues(x_rows, x_item):
    """項目の足す行のうち、書類にある行の値。"""
    p_values = {row.concept: row.value for row in x_rows.rows}
    return [
        next(p_values[c] for c in slot if c in p_values)
        for slot in itemMap().parts(x_item, x_rows.standard)
        if any(c in p_values for c in slot)
    ]


def rowOf(x_rows, x_section, x_concept):
    p_found = [
        row
        for row in x_rows.rows
        if row.section == x_section and row.concept == x_concept
    ]
    assert len(p_found) == 1
    return p_found[0]


def buildItemFacts(x_items):
    """当期は 1000 番台、前期は 2000 番台の値。"""
    p_facts = []
    for number, (concept, contexts) in enumerate(x_items.values()):
        for base, context in zip((1000, 2000), contexts, strict=True):
            p_facts.append(builders.buildFact(concept, str(base + number), context))
    return p_facts


def test_defines_the_45_items():
    p_kinds = {name: item.kind for name, item in items.ITEMS.items()}

    assert len(items.ITEMS) == 45
    assert [name for name, kind in p_kinds.items() if kind == "count"] == [
        "shares_issued",
        "treasury_share_count",
    ]
    assert [name for name, kind in p_kinds.items() if kind == "decimal"] == ["eps"]
    assert [name for name, kind in p_kinds.items() if kind == "flag"] == [
        "has_preferred_shares",
        "has_subordinated_bonds",
    ]
    assert list(p_kinds.values()).count("yen") == 40
    assert items.ITEMS["cash_and_deposits"].label == "現金及び預金"
    assert items.ITEMS["has_subordinated_bonds"].label == "劣後債の有無"


def test_rejects_an_unknown_item_name_in_the_map(tmp_path):
    p_path = tmp_path / "item_map.toml"
    p_path.write_text(
        '[items.total_asset]\nconcepts."日本基準" = ["jppfs_cor:Assets"]\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="total_asset"):
        items.load_item_map(p_path)


@pytest.mark.parametrize(
    ("x_standard", "x_name", "x_items"),
    [("Japan GAAP", "日本基準", JGAAP_ITEMS), ("IFRS", "IFRS", IFRS_ITEMS)],
    ids=["jgaap", "ifrs"],
)
def test_002_AC_04_01_takes_current_and_prior_values(x_standard, x_name, x_items):
    p_filing = readFacts(*buildItemFacts(x_items), x_standard=x_standard)

    p_current = extract.extract_year(p_filing, itemMap(), "current")
    p_prior = extract.extract_year(p_filing, itemMap(), "prior")

    assert (p_current.period_start, p_current.period_end) == (
        date(2025, 4, 1),
        date(2026, 3, 31),
    )
    assert (p_prior.period_start, p_prior.period_end) == (
        date(2024, 4, 1),
        date(2025, 3, 31),
    )
    assert (p_current.standard, p_current.consolidated) == (x_name, True)
    for number, item in enumerate(x_items):
        assert itemValue(p_current, item) == 1000 + number, item
        assert itemValue(p_prior, item) == 2000 + number, item


@pytest.mark.parametrize(
    ("x_standard", "x_item", "x_concepts"),
    [
        (
            "Japan GAAP",
            "bonds",
            ["jppfs_cor:CurrentPortionOfBonds", "jppfs_cor:BondsPayable"],
        ),
        (
            "Japan GAAP",
            "lease_obligations",
            ["jppfs_cor:LeaseObligationsCL", "jppfs_cor:LeaseObligationsNCL"],
        ),
        (
            "Japan GAAP",
            "equity",
            [
                "jppfs_cor:ShareholdersEquity",
                "jppfs_cor:ValuationAndTranslationAdjustments",
            ],
        ),
        (
            "Japan GAAP",
            "trade_receivables",
            ["jppfs_cor:NotesReceivableTrade", "jppfs_cor:AccountsReceivableTrade"],
        ),
        (
            "IFRS",
            "bonds",
            ["jpigp_cor:BondsPayableCLIFRS", "jpigp_cor:BondsPayableNCLIFRS"],
        ),
        (
            "IFRS",
            "lease_obligations",
            ["jpigp_cor:LeaseLiabilitiesCLIFRS", "jpigp_cor:LeaseLiabilitiesNCLIFRS"],
        ),
    ],
)
def test_002_AC_04_01_keeps_the_rows_to_be_added(x_standard, x_item, x_concepts):
    p_facts = [
        builders.buildFact(concept, str(number + 1))
        for number, concept in enumerate(x_concepts)
    ]

    p_rows = extractYear(p_facts, x_standard=x_standard)

    assert partValues(p_rows, x_item) == [1, 2]


def test_002_AC_04_01_builds_rows_by_section_of_the_calculation():
    p_company = f"{builders.COMPANY_PREFIX}:SpecialReserve"
    p_sections = {
        "rol_ConsolidatedBalanceSheet": {
            "jppfs_cor:Assets": {"jppfs_cor:CurrentAssets": "1"},
            "jppfs_cor:CurrentAssets": {
                "jppfs_cor:CashAndDeposits": "1",
                p_company: "-1",
            },
        },
        # 単体の計算リンクは、連結の行に使わない。
        "rol_BalanceSheet": {
            "jppfs_cor:NoncurrentAssets": {"jppfs_cor:CashAndDeposits": "1"}
        },
    }
    p_facts = [
        builders.buildFact("jppfs_cor:Assets", "3000000"),
        builders.buildFact("jppfs_cor:CurrentAssets", "3000000"),
        builders.buildFact(
            "jppfs_cor:CashAndDeposits", "4000000", x_name="現金及び預金"
        ),
        builders.buildFact(p_company, "1000000", x_decimals="-3"),
        builders.buildFact("jppfs_cor:Goodwill", "5"),
        # 項目の対応にも計算リンクにもない値は、行にしない。
        builders.buildFact("jpcrp_cor:NumberOfEmployees", "10"),
    ]

    p_rows = extractYear(p_facts, x_sections=p_sections)

    p_cash = rowOf(p_rows, "jppfs_cor:CurrentAssets", "jppfs_cor:CashAndDeposits")
    assert (p_cash.is_total, p_cash.sign, p_cash.value) == (False, 1, 4000000)
    assert (p_cash.row_name, p_cash.unit) == ("現金及び預金", 1000000)
    assert (p_cash.written, p_cash.merged_items) == (None, ())
    p_reserve = rowOf(p_rows, "jppfs_cor:CurrentAssets", p_company)
    assert (p_reserve.sign, p_reserve.unit) == (-1, 1000)
    p_total = rowOf(p_rows, "jppfs_cor:CurrentAssets", "jppfs_cor:CurrentAssets")
    assert (p_total.is_total, p_total.sign) == (True, 1)
    assert not rowOf(p_rows, "jppfs_cor:Assets", "jppfs_cor:CurrentAssets").is_total
    assert not rowOf(p_rows, "-", "jppfs_cor:Goodwill").is_total
    assert sorted((row.section, row.concept) for row in p_rows.rows) == [
        ("-", "jppfs_cor:Goodwill"),
        ("jppfs_cor:Assets", "jppfs_cor:Assets"),
        ("jppfs_cor:Assets", "jppfs_cor:CurrentAssets"),
        ("jppfs_cor:CurrentAssets", p_company),
        ("jppfs_cor:CurrentAssets", "jppfs_cor:CashAndDeposits"),
        ("jppfs_cor:CurrentAssets", "jppfs_cor:CurrentAssets"),
        # 日本基準で明細表のない書類は、読めない印の行を持つ（003-SPEC-01）。
        (extract.DEBT_SECTION, "unreadable"),
    ]


@pytest.mark.parametrize(
    ("x_written", "x_expected"), [(None, "－"), ("該当なし", "該当なし")]
)
def test_keeps_what_is_written_when_the_value_is_not_a_number(x_written, x_expected):
    p_facts = [
        builders.buildFact("jppfs_cor:BondsPayable", x_written),
        builders.buildFact("jppfs_cor:Assets", "1"),
    ]

    p_row = rowOf(extractYear(p_facts), "-", "jppfs_cor:BondsPayable")

    assert (p_row.value, p_row.written) == (None, x_expected)


def test_002_AC_04_05_takes_consolidated_values_and_the_owners_share():
    p_single = "CurrentYearDuration_NonConsolidatedMember"
    p_eps = "jpcrp_cor:BasicEarningsLossPerShareSummaryOfBusinessResults"
    p_facts = [
        builders.buildFact("jppfs_cor:NetSales", "900", p_single),
        builders.buildFact("jppfs_cor:NetSales", "1500", "CurrentYearDuration"),
        builders.buildFact("jppfs_cor:ProfitLoss", "120", "CurrentYearDuration"),
        builders.buildFact(
            "jppfs_cor:ProfitLossAttributableToOwnersOfParent",
            "100",
            "CurrentYearDuration",
        ),
        builders.buildFact("jppfs_cor:ProfitLoss", "70", p_single),
        builders.buildFact(p_eps, "12.50", "CurrentYearDuration", x_decimals="2"),
        builders.buildFact(p_eps, "7.00", p_single, x_decimals="2"),
        builders.buildFact(
            "jpcrp_cor:DilutedEarningsPerShareSummaryOfBusinessResults",
            "12.00",
            "CurrentYearDuration",
            x_decimals="2",
        ),
        # 連結の書類で単体にしかない値は、入れない。
        builders.buildFact(
            "jppfs_cor:Goodwill", "5", "CurrentYearInstant_NonConsolidatedMember"
        ),
        # 会社単位の記載は、単体の区分でも使う。
        builders.buildFact(
            "jpcrp_cor:TotalNumberOfIssuedSharesSummaryOfBusinessResults",
            "8000",
            "CurrentYearInstant_NonConsolidatedMember",
        ),
        # 株式の種類などの区分が付いた値は、使わない。
        builders.buildFact(
            "jppfs_cor:Assets", "1", "CurrentYearInstant_OrdinaryShareMember"
        ),
    ]

    p_rows = extractYear(p_facts)

    assert p_rows.consolidated is True
    assert itemValue(p_rows, "net_sales") == 1500
    assert itemValue(p_rows, "net_income") == 100
    assert itemValue(p_rows, "eps") == Decimal("12.50")
    assert itemValue(p_rows, "goodwill") is None
    assert itemValue(p_rows, "shares_issued") == 8000
    assert itemValue(p_rows, "total_assets") is None
    assert "jpcrp_cor:DilutedEarningsPerShareSummaryOfBusinessResults" not in {
        row.concept for row in p_rows.rows
    }


def test_002_AC_04_05_does_not_take_the_total_profit_of_a_consolidated_filing():
    p_facts = [builders.buildFact("jppfs_cor:ProfitLoss", "120", "CurrentYearDuration")]

    assert itemValue(extractYear(p_facts), "net_income") is None


def test_002_AC_04_06_takes_single_values_and_records_that_they_are_single():
    p_instant = "CurrentYearInstant_NonConsolidatedMember"
    p_duration = "CurrentYearDuration_NonConsolidatedMember"
    p_facts = [
        builders.buildFact("jppfs_cor:Assets", "700", p_instant),
        builders.buildFact("jppfs_cor:ProfitLoss", "70", p_duration),
        builders.buildFact(
            "jpcrp_cor:BasicEarningsLossPerShareSummaryOfBusinessResults",
            "7.00",
            p_duration,
            x_decimals="2",
        ),
    ]
    p_sections = {
        "rol_BalanceSheet": {"jppfs_cor:Assets": {"jppfs_cor:CurrentAssets": "1"}}
    }

    p_rows = extractYear(p_facts, x_consolidated=False, x_sections=p_sections)

    assert p_rows.consolidated is False
    assert itemValue(p_rows, "total_assets") == 700
    assert itemValue(p_rows, "net_income") == 70
    assert itemValue(p_rows, "eps") == Decimal("7.00")
    assert rowOf(p_rows, "jppfs_cor:Assets", "jppfs_cor:Assets").is_total


@pytest.mark.parametrize(
    "x_priorFacts",
    [
        [],
        [builders.buildFact("jppfs_cor:Assets", None, "Prior1YearInstant")],
        # 会社単位の記載だけでは、前期の財務があるとしない。
        [
            builders.buildFact(
                "jpcrp_cor:TotalNumberOfIssuedSharesSummaryOfBusinessResults",
                "8000",
                "Prior1YearInstant_NonConsolidatedMember",
            )
        ],
        [
            builders.buildFact(
                "jpcrp_cor:TotalNumberOfSharesHeldTreasurySharesEtc",
                "1500",
                "Prior1YearInstant",
            )
        ],
    ],
    ids=["nothing", "dash-only", "shares-only", "treasury-count-only"],
)
def test_returns_none_when_the_year_has_no_value(x_priorFacts):
    p_facts = [builders.buildFact("jppfs_cor:Assets", "1"), *x_priorFacts]

    assert extractYear(p_facts, "prior") is None


def test_returns_none_when_the_filing_has_no_prior_period():
    p_filing = readFacts(builders.buildFact("jppfs_cor:Assets", "1"))
    p_filing = replace(p_filing, prior=None)

    assert extract.extract_year(p_filing, itemMap(), "prior") is None


# ここから、行の名前の扱い（002-SPEC-14・32）。
COMPANY_LINE = f"{builders.COMPANY_PREFIX}:CompanyLine"
BONDS_AND_CURRENT_BORROWINGS = {
    "bonds",
    "short_term_borrowings",
    "current_portion_of_long_term_borrowings",
}
BONDS_AND_NONCURRENT_BORROWINGS = {"bonds", "long_term_borrowings"}
ALL_BONDS_AND_BORROWINGS = (
    BONDS_AND_CURRENT_BORROWINGS | BONDS_AND_NONCURRENT_BORROWINGS
)
INVENTORY_ITEMS = {"finished_goods", "work_in_process", "raw_materials"}


def balanceRows(x_rows):
    """借入金等明細表を除いた行。"""
    return [row for row in x_rows.rows if row.section != extract.DEBT_SECTION]


def onlyRow(x_rows, x_concept):
    p_found = [row for row in x_rows.rows if row.concept == x_concept]
    assert len(p_found) == 1
    return p_found[0]


def test_002_AC_19_01_marks_the_bonds_and_borrowings_lines_as_merged():
    p_current = "jpigp_cor:BondsAndBorrowingsCLIFRS"
    p_noncurrent = "jpigp_cor:BondsAndBorrowingsNCLIFRS"
    p_sections = {
        "rol_ConsolidatedStatementOfFinancialPosition": {
            "jpigp_cor:TotalCurrentLiabilitiesIFRS": {p_current: "1"},
            "jpigp_cor:NonCurrentLiabilitiesIFRS": {p_noncurrent: "1"},
        }
    }
    p_facts = [
        builders.buildFact(p_current, "300", x_name="社債及び借入金"),
        builders.buildFact(p_noncurrent, "700", x_name="社債及び借入金"),
        builders.buildFact("jpigp_cor:TotalCurrentLiabilitiesIFRS", "300"),
        builders.buildFact("jpigp_cor:NonCurrentLiabilitiesIFRS", "700"),
    ]

    p_rows = extractYear(p_facts, x_standard="IFRS", x_sections=p_sections)

    p_row = onlyRow(p_rows, p_current)
    assert (p_row.row_name, p_row.value) == ("社債及び借入金", 300)
    assert set(p_row.merged_items) == BONDS_AND_CURRENT_BORROWINGS
    p_row = onlyRow(p_rows, p_noncurrent)
    assert (p_row.row_name, p_row.value) == ("社債及び借入金", 700)
    assert set(p_row.merged_items) == BONDS_AND_NONCURRENT_BORROWINGS


@pytest.mark.parametrize(
    ("x_standard", "x_concept", "x_name", "x_merged"),
    [
        ("Japan GAAP", "jppfs_cor:Inventories", "棚卸資産", INVENTORY_ITEMS),
        ("IFRS", "jpigp_cor:InventoriesCAIFRS", "棚卸資産", INVENTORY_ITEMS),
        (
            "IFRS",
            "jpigp_cor:WorkInProcessAndRawMaterialsCAIFRS",
            "仕掛品及び原材料",
            {"work_in_process", "raw_materials"},
        ),
        (
            "IFRS",
            "jpigp_cor:GoodwillAndIntangibleAssetsIFRS",
            "のれん及び無形資産",
            {"goodwill", "intangible_assets"},
        ),
        (
            "IFRS",
            "jpigp_cor:BondsAndBorrowingsLiabilitiesIFRS",
            "社債及び借入金",
            ALL_BONDS_AND_BORROWINGS,
        ),
        (
            "IFRS",
            "jpigp_cor:BorrowingsCLIFRS",
            "借入金",
            {"short_term_borrowings", "current_portion_of_long_term_borrowings"},
        ),
        (
            "IFRS",
            "jpigp_cor:InterestBearingLiabilitiesNCLIFRS",
            "有利子負債",
            BONDS_AND_NONCURRENT_BORROWINGS | {"lease_obligations"},
        ),
    ],
)
def test_002_AC_19_01_knows_the_items_in_a_standard_merged_line(
    x_standard, x_concept, x_name, x_merged
):
    # 本文にも名称リンクにも名前がなければ、タクソノミの標準の名前を使う。
    p_rows = extractYear([builders.buildFact(x_concept, "5")], x_standard=x_standard)

    p_row = onlyRow(p_rows, x_concept)
    assert p_row.row_name == x_name
    assert set(p_row.merged_items) == x_merged


@pytest.mark.parametrize(
    ("x_concept", "x_name", "x_merged"),
    [
        (COMPANY_LINE, "社債及び借入金", ALL_BONDS_AND_BORROWINGS),
        (COMPANY_LINE, "借入金及び社債", ALL_BONDS_AND_BORROWINGS),
        (
            COMPANY_LINE,
            "社債、借入金及びリース負債",
            ALL_BONDS_AND_BORROWINGS | {"lease_obligations"},
        ),
        # 1つの項目の要素名を使っていても、名前がまとめた行ならそう扱う。
        (
            "jpigp_cor:BorrowingsNCLIFRS",
            "社債 及び 借入金",
            ALL_BONDS_AND_BORROWINGS,
        ),
    ],
)
def test_002_AC_19_01_knows_a_merged_line_by_its_name(x_concept, x_name, x_merged):
    p_facts = [builders.buildFact(x_concept, "5", x_name=x_name)]

    p_rows = extractYear(p_facts, x_standard="IFRS")

    p_row = onlyRow(p_rows, x_concept)
    assert (p_row.row_name, p_row.value) == (x_name, 5)
    assert set(p_row.merged_items) == x_merged


def test_does_not_treat_a_total_with_its_breakdown_as_a_merged_line():
    p_total = "jppfs_cor:Inventories"
    p_sections = {
        "rol_ConsolidatedBalanceSheet": {p_total: {"jppfs_cor:WorkInProcess": "1"}}
    }
    p_facts = [
        builders.buildFact(p_total, "5", x_name="棚卸資産"),
        builders.buildFact("jppfs_cor:WorkInProcess", "5", x_name="仕掛品"),
    ]

    p_rows = extractYear(p_facts, x_sections=p_sections)

    assert [row.merged_items for row in balanceRows(p_rows)] == [(), ()]


def test_does_not_take_a_cash_flow_line_by_its_name():
    p_facts = [
        builders.buildFact("jppfs_cor:Assets", "1"),
        builders.buildFact(COMPANY_LINE, "5", "CurrentYearDuration", x_name="棚卸資産"),
    ]

    p_rows = extractYear(p_facts, x_standard="IFRS")

    assert [row.concept for row in p_rows.rows] == ["jppfs_cor:Assets"]


def test_does_not_keep_a_line_named_other_as_a_merged_line():
    p_facts = [
        builders.buildFact("jppfs_cor:Assets", "1"),
        builders.buildFact(COMPANY_LINE, "5", x_name="その他"),
    ]

    p_rows = extractYear(p_facts)

    assert [row.concept for row in balanceRows(p_rows)] == ["jppfs_cor:Assets"]


@pytest.mark.parametrize(
    ("x_standard", "x_concept"),
    [
        ("Japan GAAP", "jppfs_cor:RawMaterialsAndSupplies"),
        ("IFRS", "jpigp_cor:RawMaterialsAndSuppliesCAIFRS"),
    ],
)
@pytest.mark.parametrize("x_bodyName", ["原材料及び貯蔵品", None])
def test_002_AC_19_03_takes_a_line_with_one_item_and_keeps_its_name(
    x_standard, x_concept, x_bodyName
):
    p_facts = [builders.buildFact(x_concept, "42", x_name=x_bodyName)]

    p_rows = extractYear(p_facts, x_standard=x_standard)

    assert itemValue(p_rows, "raw_materials") == 42
    p_row = onlyRow(p_rows, x_concept)
    assert (p_row.row_name, p_row.merged_items) == ("原材料及び貯蔵品", ())


@pytest.mark.parametrize(
    ("x_name", "x_item"),
    [
        ("原材料及び貯蔵品", "raw_materials"),
        ("短期借入金", "short_term_borrowings"),
        ("コマーシャル・ペーパー", "commercial_papers"),
        ("営業債権及びその他の債権", "trade_receivables"),
    ],
)
def test_002_AC_19_03_takes_a_company_line_by_its_name(x_name, x_item):
    p_facts = [builders.buildFact(COMPANY_LINE, "42", x_name=x_name)]

    p_rows = extractYear(p_facts, x_standard="IFRS")

    p_row = onlyRow(p_rows, COMPANY_LINE)
    assert (p_row.row_name, p_row.value, p_row.merged_items) == (x_name, 42, ())
    assert itemMap().itemOfName(p_row.row_name) == x_item


@pytest.mark.parametrize(
    ("x_item", "x_concept", "x_name", "x_context"),
    [
        (
            "trade_receivables",
            "jpigp_cor:TradeAndOtherReceivablesCAIFRS",
            "営業債権及びその他の債権",
            "CurrentYearInstant",
        ),
        (
            "cash_and_deposits",
            "jpigp_cor:CashAndCashEquivalentsIFRS",
            "現金及び現金同等物",
            "CurrentYearInstant",
        ),
        ("net_sales", "jpigp_cor:RevenueIFRS", "営業収益", "CurrentYearDuration"),
    ],
)
def test_keeps_the_original_name_of_an_ifrs_line(x_item, x_concept, x_name, x_context):
    p_facts = [builders.buildFact(x_concept, "9", x_context, x_name=x_name)]

    p_rows = extractYear(p_facts, x_standard="IFRS")

    assert itemValue(p_rows, x_item) == 9
    assert onlyRow(p_rows, x_concept).row_name == x_name


# 経営指標の表の要素名と、期間の形。
IFRS_SUMMARY = {
    "cash_and_deposits": ("CashAndCashEquivalentsIFRS", "Instant"),
    "total_assets": ("TotalAssetsIFRS", "Instant"),
    "equity": ("EquityAttributableToOwnersOfParentIFRS", "Instant"),
    "net_sales": ("RevenueIFRS", "Duration"),
    "income_before_tax": ("ProfitLossBeforeTaxIFRS", "Duration"),
    "net_income": ("ProfitLossAttributableToOwnersOfParentIFRS", "Duration"),
    "eps": ("BasicEarningsLossPerShareIFRS", "Duration"),
    "operating_cf": ("CashFlowsFromUsedInOperatingActivitiesIFRS", "Duration"),
    "investing_cf": ("CashFlowsFromUsedInInvestingActivitiesIFRS", "Duration"),
}
USGAAP_SUMMARY = {
    "cash_and_deposits": ("CashAndCashEquivalentsUSGAAP", "Instant"),
    "total_assets": ("TotalAssetsUSGAAP", "Instant"),
    "equity": ("EquityAttributableToOwnersOfParentUSGAAP", "Instant"),
    "net_assets": (
        "EquityIncludingPortionAttributableToNonControllingInterestUSGAAP",
        "Instant",
    ),
    "net_sales": ("RevenuesUSGAAP", "Duration"),
    "operating_income": ("OperatingIncomeLossUSGAAP", "Duration"),
    "income_before_tax": ("ProfitLossBeforeTaxUSGAAP", "Duration"),
    "net_income": ("NetIncomeLossAttributableToOwnersOfParentUSGAAP", "Duration"),
    "eps": ("BasicEarningsLossPerShareUSGAAP", "Duration"),
    "operating_cf": ("CashFlowsFromUsedInOperatingActivitiesUSGAAP", "Duration"),
    "investing_cf": ("CashFlowsFromUsedInInvestingActivitiesUSGAAP", "Duration"),
}


@pytest.mark.parametrize(
    ("x_standard", "x_summary"),
    [("IFRS", IFRS_SUMMARY), ("US GAAP", USGAAP_SUMMARY)],
    ids=["ifrs", "usgaap"],
)
def test_takes_only_the_two_years_of_the_summary_when_details_have_no_tag(
    x_standard, x_summary
):
    p_facts = [
        builders.buildFact(
            f"jpcrp_cor:{name}SummaryOfBusinessResults",
            str(base + number),
            f"{year}{period}",
        )
        for number, (name, period) in enumerate(x_summary.values())
        for base, year in (
            (1000, "CurrentYear"),
            (2000, "Prior1Year"),
            (3000, "Prior2Year"),
        )
    ]

    p_filing = readFacts(*p_facts, x_standard=x_standard)
    p_current = extract.extract_year(p_filing, itemMap(), "current")
    p_prior = extract.extract_year(p_filing, itemMap(), "prior")

    for number, item in enumerate(x_summary):
        assert itemValue(p_current, item) == 1000 + number, item
        assert itemValue(p_prior, item) == 2000 + number, item
    assert len(p_current.rows) == len(p_prior.rows) == len(x_summary)


def test_prefers_the_detail_line_to_the_summary():
    p_facts = [
        builders.buildFact("jpcrp_cor:TotalAssetsIFRSSummaryOfBusinessResults", "1"),
        builders.buildFact("jpigp_cor:AssetsIFRS", "2"),
    ]

    p_rows = extractYear(p_facts, x_standard="IFRS")

    assert itemValue(p_rows, "total_assets") == 2


SHARE_SECTION = "株式の明細"
BOND_SECTION = "社債の明細"
# 連結の社債明細表の見出し（様式第九号）。
BOND_HEADER = ("会社名", "銘柄", "発行年月日", "当期首残高\n（百万円）")


def scheduleNames(x_rows, x_section):
    return [x_row.row_name for x_row in x_rows.rows if x_row.section == x_section]


def bondFact(*x_lines, **x_options):
    p_html = builders.buildScheduleTable([BOND_HEADER, *x_lines])
    return builders.buildBondSchedule(p_html, **x_options)


def balanceFacts():
    return [
        builders.buildFact("jppfs_cor:BondsPayable", "5000000"),
        builders.buildFact("jppfs_cor:BondsPayable", "4000000", "Prior1YearInstant"),
    ]


def test_002_AC_22_01_keeps_the_share_classes_and_bond_names_as_rows():
    p_rows = extractYear(
        [
            *balanceFacts(),
            builders.buildShareClass("OrdinaryShareMember", "普通株式"),
            bondFact(("架空商事", "第1回無担保社債", "2021年6月1日", "5,000")),
        ]
    )

    assert scheduleNames(p_rows, SHARE_SECTION) == ["普通株式"]
    assert scheduleNames(p_rows, BOND_SECTION) == ["第1回無担保社債"]
    p_schedule = [
        x_row for x_row in p_rows.rows if x_row.section in (SHARE_SECTION, BOND_SECTION)
    ]
    assert [
        (x_row.section, x_row.concept, x_row.value, x_row.written, x_row.is_total)
        for x_row in p_schedule
    ] == [
        (SHARE_SECTION, "1", None, None, False),
        (BOND_SECTION, "1", None, None, False),
    ]


def test_002_AC_22_02_keeps_preferred_shares_and_subordinated_bond_names():
    p_rows = extractYear(
        [
            *balanceFacts(),
            builders.buildShareClass("OrdinaryShareMember", "普通株式"),
            builders.buildShareClass("ClassAPreferredSharesMember", "Ａ種優先株式"),
            bondFact(
                ("架空商事", "第1回無担保社債", "2021年6月1日", "5,000"),
                ("架空商事", "第2回無担保社債\n（劣後特約付）", "2022年6月1日", "1"),
            ),
        ]
    )

    assert scheduleNames(p_rows, SHARE_SECTION) == ["普通株式", "Ａ種優先株式"]
    assert scheduleNames(p_rows, BOND_SECTION) == [
        "第1回無担保社債",
        "第2回無担保社債（劣後特約付）",
    ]
    assert [
        x_row.concept for x_row in p_rows.rows if x_row.section == BOND_SECTION
    ] == [
        "1",
        "2",
    ]


def test_002_AC_22_01_reads_bond_names_across_merged_cells_and_skips_totals():
    p_rows = extractYear(
        [
            *balanceFacts(),
            bondFact(
                # 会社名は縦に結合され、2行目より後は銘柄のセルが左端になる。
                (("架空商事", 2, 1), "第1回社債", "2021年6月1日", "1"),
                ("第2回社債", "2022年6月1日", "1"),
                ("架空物産", "第3回社債", "2023年6月1日", "1"),
                ("小計", "－", "－", "3"),
                ("", "合 計", "－", "3"),
                (("合計", 1, 2), "－", "3"),
                (("（注）1　劣後の借入はない。", 1, 4),),
            ),
        ]
    )

    assert scheduleNames(p_rows, BOND_SECTION) == [
        "第1回社債",
        "第2回社債",
        "第3回社債",
    ]


def test_002_AC_22_01_reads_the_single_schedule_of_a_single_filing():
    p_html = builders.buildScheduleTable(
        [("銘柄", "発行年月日"), ("第1回社債", "2021年6月1日")]
    )
    p_fact = builders.buildBondSchedule(
        p_html, x_single=True, x_context="CurrentYearDuration_NonConsolidatedMember"
    )

    p_rows = extractYear(
        [
            builders.buildFact(
                "jppfs_cor:BondsPayable",
                "5000000",
                "CurrentYearInstant_NonConsolidatedMember",
            ),
            p_fact,
        ],
        x_consolidated=False,
    )

    assert scheduleNames(p_rows, BOND_SECTION) == ["第1回社債"]


def test_002_AC_22_01_does_not_take_the_single_schedule_of_a_consolidated_filing():
    p_rows = extractYear(
        [
            *balanceFacts(),
            bondFact(("架空商事", "第1回社債", "2021年6月1日", "1"), x_single=True),
        ]
    )

    assert scheduleNames(p_rows, BOND_SECTION) == []


@pytest.mark.parametrize(
    "x_html",
    [
        None,
        "<p>該当事項はありません。</p>",
        # 銘柄の列がない表。
        "<table><tr><td>区分</td></tr><tr><td>社債</td></tr></table>",
        # 見出しと合計だけの表。
        "<table><tr><td>銘柄</td></tr><tr><td>合計</td></tr></table>",
    ],
    ids=["nil", "none", "no_column", "no_line"],
)
def test_002_AC_22_03_has_no_bond_row_when_the_schedule_cannot_be_read(x_html):
    p_rows = extractYear([*balanceFacts(), builders.buildBondSchedule(x_html)])

    assert scheduleNames(p_rows, BOND_SECTION) == []


def test_002_AC_22_03_has_no_share_row_when_a_class_has_no_name():
    # 名前の分からない種類がある明細は、普通株式だけとは言えない。
    p_rows = extractYear(
        [
            *balanceFacts(),
            builders.buildShareClass("OrdinaryShareMember", "普通株式"),
            builders.buildFact(
                "jpcrp_cor:NumberOfIssuedSharesAsOfFiscalYearEnd"
                "IssuedSharesTotalNumberOfSharesEtc",
                "1000",
                "FilingDateInstant_ClassAPreferredSharesMember",
            ),
        ]
    )

    assert scheduleNames(p_rows, SHARE_SECTION) == []


def test_002_AC_22_03_does_not_use_the_schedules_for_the_prior_year():
    p_facts = [
        *balanceFacts(),
        builders.buildShareClass("OrdinaryShareMember", "普通株式"),
        bondFact(("架空商事", "第1回社債", "2021年6月1日", "1")),
    ]

    p_prior = extractYear(p_facts, "prior")

    assert scheduleNames(p_prior, SHARE_SECTION) == []
    assert scheduleNames(p_prior, BOND_SECTION) == []


def test_002_AC_22_03_does_not_make_a_year_from_the_schedules_alone():
    p_facts = [
        builders.buildShareClass("OrdinaryShareMember", "普通株式"),
        bondFact(("架空商事", "第1回社債", "2021年6月1日", "1")),
    ]

    assert extractYear(p_facts) is None


def singleCellTable(x_body):
    return f"<table><tr><td>{x_body}</td></tr></table>"


@pytest.mark.parametrize(
    ("x_body", "x_parts"),
    [
        ("未定", ("未定",)),
        ("<p>1</p><p>1,234</p>", ("1", "1,234")),
        ("1<br/>1,234", ("1", "1,234")),
        ("<sup>1</sup>1,234", ("1", "1,234")),
        ("<span>1</span>\n<span>1,234</span>", ("1", "1,234")),
        # 部品の中の空白は残し、前後の空白（全角を含む）は除く。
        ("<p>\n　1 1,234 </p>", ("1 1,234",)),
        ("", ()),
        ("<p></p>", ()),
        ("<p> </p>\n<p><span>　</span></p>", ()),
        ("<p></p><p>1,234</p>", ("1,234",)),
    ],
)
def test_003_AC_01_02_reads_each_cell_as_its_separate_parts(x_body, x_parts):
    p_tables = xbrl.readTableCells(singleCellTable(x_body))

    assert p_tables == [[{0: (x_parts, 1)}]]


def test_003_AC_01_02_arranges_the_cell_parts_like_the_tables():
    p_html = (
        '<table><tr><td rowspan="2" colspan="2"><p>区分</p></td><td></td></tr>'
        "<tr><td><p>1</p><p>1,234</p></td></tr></table>"
        "<table><tr><th>合計</th></tr></table>"
    )

    assert xbrl.readTableCells(p_html) == [
        [
            {0: (("区分",), 2), 2: ((), 1)},
            {2: (("1", "1,234"), 1)},
        ],
        [{0: (("合計",), 1)}],
    ]
    # readTables は、同じ並びで部品をつないだ文字を返す（今と同じ）。
    assert xbrl.readTables(p_html) == [
        [
            {0: ("区分", 2), 2: ("", 1)},
            {2: ("11,234", 1)},
        ],
        [{0: ("合計", 1)}],
    ]


def test_003_AC_01_02_keeps_a_split_bond_name_joined():
    p_html = (
        "<table><tr><td>銘柄</td><td>発行年月日</td></tr>"
        "<tr><td><p><span>第1回</span><br/><span>無担保社債</span></p></td>"
        "<td>2021年6月1日</td></tr></table>"
    )

    p_rows = extractYear([*balanceFacts(), builders.buildBondSchedule(p_html)])

    assert scheduleNames(p_rows, BOND_SECTION) == ["第1回無担保社債"]


def test_rejects_an_unknown_item_name_in_a_merged_line(tmp_path):
    p_path = tmp_path / "item_map.toml"
    p_path.write_text(
        '[items]\n[[merged]]\nitems = ["bonds", "borrowing"]\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="borrowing"):
        items.load_item_map(p_path)


# ここから、発行済株式数の提出日時点の値（【発行済株式】の表は提出日の文脈）。
SHARES_AT_YEAR_END = (
    "jpcrp_cor:NumberOfIssuedSharesAsOfFiscalYearEndIssuedSharesTotalNumberOfSharesEtc"
)
SHARES_AT_FILING = (
    "jpcrp_cor:NumberOfIssuedSharesAsOfFilingDateIssuedSharesTotalNumberOfSharesEtc"
)
SHARES_SUMMARY = "jpcrp_cor:TotalNumberOfIssuedSharesSummaryOfBusinessResults"


def shareFact(x_concept, x_value, x_context="FilingDateInstant"):
    return builders.buildFact(x_concept, x_value, x_context, x_decimals="0")


@pytest.mark.parametrize("x_concept", [SHARES_AT_YEAR_END, SHARES_AT_FILING])
def test_002_AC_22_01_takes_the_issued_shares_tagged_at_the_filing_date(x_concept):
    p_facts = [
        *balanceFacts(),
        # 種類ごとの値は、会社全体の値にしない。
        shareFact(x_concept, "900", "FilingDateInstant_OrdinaryShareMember"),
        shareFact(x_concept, "1000"),
    ]

    assert itemValue(extractYear(p_facts), "shares_issued") == 1000


@pytest.mark.parametrize(
    ("x_concept", "x_context"),
    [
        (SHARES_AT_YEAR_END, "CurrentYearInstant"),
        (SHARES_SUMMARY, "CurrentYearInstant_NonConsolidatedMember"),
    ],
)
def test_002_AC_22_01_prefers_the_issued_shares_at_the_year_end(x_concept, x_context):
    p_facts = [
        *balanceFacts(),
        shareFact(SHARES_AT_FILING, "1200"),
        shareFact(x_concept, "1000", x_context),
    ]

    assert itemValue(extractYear(p_facts), "shares_issued") == 1000


def test_002_AC_22_01_prefers_the_year_end_context_of_the_same_element():
    p_facts = [
        *balanceFacts(),
        shareFact(SHARES_AT_YEAR_END, "1200"),
        shareFact(SHARES_AT_YEAR_END, "1000", "CurrentYearInstant"),
    ]

    assert itemValue(extractYear(p_facts), "shares_issued") == 1000


def test_002_AC_22_01_does_not_take_the_shares_of_a_class_as_the_company_total():
    p_facts = [
        *balanceFacts(),
        shareFact(SHARES_AT_YEAR_END, "900", "FilingDateInstant_OrdinaryShareMember"),
        shareFact(
            SHARES_AT_FILING, "100", "FilingDateInstant_ClassAPreferredSharesMember"
        ),
    ]

    assert itemValue(extractYear(p_facts), "shares_issued") is None


def test_002_AC_22_01_does_not_use_the_filing_date_shares_for_the_prior_year():
    p_facts = [
        *balanceFacts(),
        shareFact(SHARES_AT_YEAR_END, "1000"),
        shareFact(SHARES_AT_FILING, "1200"),
    ]

    assert itemValue(extractYear(p_facts, "prior"), "shares_issued") is None


def test_002_AC_22_01_does_not_take_other_items_at_the_filing_date():
    p_facts = [
        *balanceFacts(),
        builders.buildFact("jppfs_cor:TreasuryStock", "5", "FilingDateInstant"),
        shareFact(SHARES_SUMMARY, "1000"),
    ]

    p_rows = extractYear(p_facts)

    assert itemValue(p_rows, "treasury_shares") is None
    assert itemValue(p_rows, "shares_issued") is None


# ここから、自己株式数（自己株式等の表の、提出会社自身の名義の行の合計）。
TREASURY_COUNT = "jpcrp_cor:TotalNumberOfSharesHeldTreasurySharesEtc"
FILER_NAME = "架空商事株式会社"
OTHER_NAME = "架空運輸株式会社"


def treasuryCount(x_rows):
    return derive.derive_items(x_rows, itemMap())["treasury_share_count"]


def filerName(x_name=FILER_NAME):
    """表紙の提出会社名。"""
    return builders.buildFact(
        "jpcrp_cor:CompanyNameCoverPage", x_name, "FilingDateInstant", x_unit=None
    )


def holderRow(x_number, x_name, x_total):
    """自己株式等の表の1行。所有者の名前と、所有株式数の合計。"""
    p_context = f"CurrentYearInstant_Row{x_number}Member"
    p_total = shareFact(TREASURY_COUNT, x_total, p_context)
    if x_name is None:
        return [p_total]
    p_name = builders.buildFact(
        "jpcrp_cor:NameOfShareholderTreasurySharesEtc",
        x_name,
        p_context,
        x_unit=None,
    )
    return [p_name, p_total]


def tableTotal(x_total):
    """表の「計」の行。軸がない。"""
    return shareFact(TREASURY_COUNT, x_total, "CurrentYearInstant")


@pytest.mark.parametrize("x_standard", ["Japan GAAP", "IFRS", "US GAAP"])
def test_002_AC_04_01_takes_only_the_filers_own_row_of_the_treasury_table(x_standard):
    p_facts = [
        *balanceFacts(),
        filerName(),
        *holderRow(1, FILER_NAME, "1500"),
        # 相互保有株式の行は含めない。
        *holderRow(2, OTHER_NAME, "900"),
        tableTotal("2400"),
    ]

    p_result = treasuryCount(extractYear(p_facts, x_standard=x_standard))

    assert (p_result.value, p_result.status) == (1500, derive.HAS_VALUE)


@pytest.mark.parametrize(
    ("x_coverName", "x_rowName"),
    [
        (FILER_NAME, "架空商事\n\n\n株式会社"),
        (FILER_NAME, "架空商事　株式会社"),
        (FILER_NAME, "架空商事㈱"),
        ("株式会社架空商事", "㈱架空商事"),
        ("株式会社架空商事", "（株）架空商事"),
        ("ＡＢＣ株式会社", "ABC株式会社"),
        (FILER_NAME, "架空商事株式会社（注）"),
        (FILER_NAME, "架空商事株式会社（注）１、２"),
        (FILER_NAME, "架空商事株式会社（注１）"),
        (FILER_NAME, "架空商事株式会社（※）"),
        (FILER_NAME, "架空商事株式会社※1"),
        (FILER_NAME, "架空商事株式会社注2"),
    ],
)
def test_002_AC_04_01_finds_the_filers_row_despite_spelling(x_coverName, x_rowName):
    p_facts = [
        *balanceFacts(),
        filerName(x_coverName),
        *holderRow(1, x_rowName, "1500"),
        *holderRow(2, OTHER_NAME, "900"),
        tableTotal("2400"),
    ]

    assert treasuryCount(extractYear(p_facts)).value == 1500


def test_002_AC_04_01_adds_the_filers_rows_together():
    p_facts = [
        *balanceFacts(),
        filerName(),
        *holderRow(1, FILER_NAME, "1500"),
        *holderRow(2, OTHER_NAME, "900"),
        *holderRow(3, FILER_NAME, "20"),
        tableTotal("2420"),
    ]

    assert treasuryCount(extractYear(p_facts)).value == 1520


@pytest.mark.parametrize(
    "x_facts",
    [
        # 他社の行だけ。
        [filerName(), *holderRow(1, OTHER_NAME, "900"), tableTotal("900")],
        # 前株と後株は、別の会社。
        [filerName(), *holderRow(1, "株式会社架空商事", "900"), tableTotal("900")],
        # 名義の違う行。
        [filerName(), *holderRow(1, f"{FILER_NAME}（信託口）", "900")],
        # 提出会社名が書類にない。
        [*holderRow(1, FILER_NAME, "900"), tableTotal("900")],
        # 行がなく、「計」だけ。
        [filerName(), tableTotal("900")],
        # 名前のない行があると、提出会社の分か分からない。
        [filerName(), *holderRow(1, FILER_NAME, "900"), *holderRow(2, None, "5")],
    ],
    ids=[
        "others-only",
        "company-type-position",
        "other-holder-name",
        "no-filer-name",
        "total-only",
        "nameless-row",
    ],
)
def test_002_AC_04_01_leaves_the_count_missing_without_the_filers_row(x_facts):
    p_result = treasuryCount(extractYear([*balanceFacts(), *x_facts]))

    assert (p_result.value, p_result.status, p_result.reason) == (
        None,
        derive.MISSING,
        derive.NOT_WRITTEN,
    )


def test_002_AC_04_01_takes_the_treasury_share_count_of_a_single_filing():
    p_facts = [
        builders.buildFact(
            "jppfs_cor:Assets", "1", "CurrentYearInstant_NonConsolidatedMember"
        ),
        filerName(),
        *holderRow(1, FILER_NAME, "1500"),
    ]

    p_rows = extractYear(p_facts, x_consolidated=False)

    assert treasuryCount(p_rows).value == 1500


def test_002_AC_04_01_does_not_put_the_current_treasury_count_in_the_prior_year():
    p_facts = [
        *balanceFacts(),
        builders.buildFact("jppfs_cor:Assets", "1", "Prior1YearInstant"),
        filerName(),
        *holderRow(1, FILER_NAME, "1500"),
    ]

    p_current = treasuryCount(extractYear(p_facts))
    p_prior = treasuryCount(extractYear(p_facts, "prior"))

    assert p_current.value == 1500
    assert (p_prior.value, p_prior.status) == (None, derive.MISSING)


@pytest.mark.parametrize("x_written", [None, "", "－"], ids=["nil", "empty", "dash"])
def test_002_AC_04_01_leaves_an_unwritten_treasury_count_missing(x_written):
    p_facts = [
        *balanceFacts(),
        filerName(),
        *holderRow(1, FILER_NAME, x_written),
        tableTotal("900"),
    ]

    p_result = treasuryCount(extractYear(p_facts))

    assert (p_result.value, p_result.status, p_result.reason) == (
        None,
        derive.MISSING,
        derive.NOT_WRITTEN,
    )


# ここから、借入金等明細表の行（003-SPEC-01・16・17・19）。
def debtTable(*x_lines):
    return builders.buildDebtTable(list(x_lines))


# 当期末は 100、当期首は 90（百万円）。
DEBT_TABLE = debtTable(
    builders.buildDebtRow("短期借入金", "100", "90"),
    builders.buildDebtRow("合計", "100", "90"),
)
DEBT_WITHOUT_COLUMN = builders.buildDebtTable(
    [("短期借入金", "90")], x_header=("区分", "当期首残高\n(百万円)")
)


def debtFacts(x_suffix=""):
    """当期と前期の値がある、架空の財務。x_suffix は単体の区分。"""
    return [
        builders.buildFact("jppfs_cor:Assets", "1", f"CurrentYearInstant{x_suffix}"),
        builders.buildFact("jppfs_cor:Assets", "1", f"Prior1YearInstant{x_suffix}"),
    ]


def debtRows(x_rows):
    return [row for row in x_rows.rows if row.section == extract.DEBT_SECTION]


def listDebtRows(x_rows):
    return [(row.row_name, row.value, row.written) for row in debtRows(x_rows)]


def extractDebt(x_facts, x_which="current", x_isCorrection=False, **x_options):
    p_filing = readFacts(*x_facts, **x_options)
    return extract.extract_year(p_filing, itemMap(), x_which, x_isCorrection)


def test_003_SPEC_01_adds_the_lines_of_the_consolidated_debt_schedule():
    p_rows = extractDebt([*debtFacts(), builders.buildDebtSchedule(DEBT_TABLE)])

    assert [
        (row.concept, row.row_name, row.value, row.is_total, row.unit)
        for row in debtRows(p_rows)
    ] == [
        ("1-2", "短期借入金", 100_000_000, False, 1_000_000),
        ("1-3", "合計", 100_000_000, True, 1_000_000),
    ]


def test_003_SPEC_01_reads_the_single_debt_schedule_of_a_single_filing():
    p_suffix = "_NonConsolidatedMember"
    p_schedule = builders.buildDebtSchedule(
        DEBT_TABLE, x_single=True, x_context=f"CurrentYearDuration{p_suffix}"
    )

    p_rows = extractDebt([*debtFacts(p_suffix), p_schedule], x_consolidated=False)

    assert listDebtRows(p_rows) == [
        ("短期借入金", 100_000_000, None),
        ("合計", 100_000_000, None),
    ]


@pytest.mark.parametrize("x_consolidated", [True, False])
def test_003_SPEC_01_does_not_take_the_debt_schedule_of_the_other_side(x_consolidated):
    p_suffix = "" if x_consolidated else "_NonConsolidatedMember"
    p_schedule = builders.buildDebtSchedule(DEBT_TABLE, x_single=x_consolidated)

    p_rows = extractDebt(
        [*debtFacts(p_suffix), p_schedule], x_consolidated=x_consolidated
    )

    assert listDebtRows(p_rows) == [(None, None, "明細表がない")]


def test_003_SPEC_17_takes_the_opening_balances_for_the_prior_year():
    p_facts = [*debtFacts(), builders.buildDebtSchedule(DEBT_TABLE)]

    p_rows = extractDebt(p_facts, "prior")

    assert listDebtRows(p_rows) == [
        ("短期借入金", 90_000_000, None),
        ("合計", 90_000_000, None),
    ]


@pytest.mark.parametrize(
    ("x_schedules", "x_reason"),
    [
        ([], "明細表がない"),
        ([builders.buildDebtSchedule(None)], "明細表がない"),
        (
            [builders.buildDebtSchedule(DEBT_WITHOUT_COLUMN)],
            "「当期末残高」の列がある表がない",
        ),
        (
            [
                builders.buildDebtSchedule(
                    debtTable(builders.buildDebtRow("短期借入金", "未定", "90"))
                )
            ],
            "金額が数値でない",
        ),
    ],
    ids=["no-schedule", "nil", "no-column", "not-a-number"],
)
def test_003_SPEC_01_marks_the_schedule_it_cannot_read(x_schedules, x_reason):
    p_rows = extractDebt([*debtFacts(), *x_schedules])

    assert debtRows(p_rows) == [
        extract.Row(
            section=extract.DEBT_SECTION,
            concept="unreadable",
            is_total=False,
            row_name=None,
            value=None,
            written=x_reason,
            sign=1,
            unit=1,
        )
    ]


@pytest.mark.parametrize(
    ("x_schedules", "x_expected"),
    [
        ([], []),
        ([builders.buildDebtSchedule(None)], []),
        (
            [builders.buildDebtSchedule(DEBT_WITHOUT_COLUMN)],
            [(None, None, "「当期末残高」の列がある表がない")],
        ),
        (
            [builders.buildDebtSchedule(DEBT_TABLE)],
            [("短期借入金", 100_000_000, None), ("合計", 100_000_000, None)],
        ),
    ],
    ids=["no-schedule", "nil", "unreadable", "readable"],
)
def test_003_SPEC_16_adds_nothing_for_a_correction_without_a_schedule(
    x_schedules, x_expected
):
    p_rows = extractDebt([*debtFacts(), *x_schedules], x_isCorrection=True)

    assert listDebtRows(p_rows) == x_expected


@pytest.mark.parametrize("x_standard", ["IFRS", "US GAAP"])
@pytest.mark.parametrize("x_which", ["current", "prior"])
def test_003_AC_08_01_adds_no_debt_line_outside_japanese_gaap(x_standard, x_which):
    # 003-SPEC-19
    p_facts = [
        builders.buildFact("jpigp_cor:AssetsIFRS", "1"),
        builders.buildFact("jpigp_cor:AssetsIFRS", "1", "Prior1YearInstant"),
        builders.buildDebtSchedule(DEBT_TABLE),
    ]

    p_rows = extractDebt(p_facts, x_which, x_standard=x_standard)

    assert debtRows(p_rows) == []


@pytest.mark.parametrize(
    "x_lines",
    [[], [("その他有利子負債", "", "")]],
    ids=["heading-only", "heading-and-group-name"],
)
@pytest.mark.parametrize(
    ("x_which", "x_heading"), [("current", "当期末残高"), ("prior", "当期首残高")]
)
def test_003_AC_06_02_marks_a_schedule_without_any_amount_line(
    x_lines, x_which, x_heading
):
    # 003-SPEC-01
    p_schedule = builders.buildDebtSchedule(debtTable(*x_lines))

    p_rows = extractDebt([*debtFacts(), p_schedule], x_which)

    assert listDebtRows(p_rows) == [
        (None, None, f"「{x_heading}」の列に金額の行がない")
    ]


def test_003_SPEC_01_does_not_make_a_year_from_the_debt_schedule_alone():
    assert extractDebt([builders.buildDebtSchedule(DEBT_TABLE)]) is None
