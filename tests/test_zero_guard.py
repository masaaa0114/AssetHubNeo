"""0を疑う条件A（名前から疑う。003-SPEC-14、plan §1.5）。"""

import pytest

from assethub.data import extract, items, xbrl
from assethub.data.derive import derive_items
from tests import builders
from tests.test_derive import (
    CURRENT,
    IFRS_CURRENT,
    IFRS_NONCURRENT,
    NONCURRENT,
    OKU,
    assertZero,
    buildRow,
    buildSection,
    deriveRows,
    itemMap,
)

DOUBTFUL = "確かめられない行"
UNCONFIRMED = "書類に記載がなく、合計で確かめられない"
UNCHECKED_PART = "足す行を確かめられない"
UNKNOWN = f"{builders.COMPANY_PREFIX}:Unknown"
OTHER = f"{builders.COMPANY_PREFIX}:Other"
SUBTOTAL = f"{builders.COMPANY_PREFIX}:Subtotal"


def deriveFixture(x_facts, x_sections):
    """架空の XBRL を読み取ってから、項目を作る。"""
    p_filing = xbrl.read_filing(
        builders.buildXbrlZip(x_facts, {"rol_ConsolidatedBalanceSheet": x_sections})
    )
    p_rows = extract.extract_year(p_filing, itemMap(), "current")
    return derive_items(p_rows, itemMap())


def buildSections(x_item, x_standard, x_name):
    """項目が属する区分の全部。最初の区分に x_name の行、ほかは「その他」。"""
    p_rows = []
    for index, total in enumerate(itemMap().sections(x_item, x_standard)):
        p_concept, p_name = (UNKNOWN, x_name) if index == 0 else (OTHER, "その他")
        p_rows.extend(buildSection(total, 100, {p_concept: 100}, row_name=p_name))
    return p_rows


def assertDoubted(x_result, x_concepts, x_reason=UNCONFIRMED):
    assert (x_result.value, x_result.status) == (None, "データ不足")
    assert x_result.reason == x_reason
    assert [(basis.kind, basis.concept) for basis in x_result.basis] == [
        (DOUBTFUL, concept) for concept in x_concepts
    ]


def test_003_AC_10_01_keeps_zero_when_no_line_meets_the_condition():
    p_current = buildSection(CURRENT, 100, {OTHER: 100}, row_name="その他")
    p_noncurrent = buildSection(NONCURRENT, 50, {OTHER: 50}, row_name="その他")
    p_results = deriveRows(*p_current, *p_noncurrent)
    assertZero(p_results["bonds"])
    assertZero(p_results["lease_obligations"])


def test_003_AC_10_02_does_not_keep_a_part_of_the_trade_receivables():
    p_total = "jppfs_cor:CurrentAssets"
    p_notes = "jppfs_cor:NotesReceivableTrade"
    p_results = deriveFixture(
        [
            builders.buildFact(p_total, "1000000000"),
            builders.buildFact(p_notes, "100000000", x_name="受取手形"),
            builders.buildFact(UNKNOWN, "900000000", x_name="売掛金及び契約資産"),
        ],
        {p_total: {p_notes: 1, UNKNOWN: 1}},
    )
    assertDoubted(p_results["trade_receivables"], [UNKNOWN], UNCHECKED_PART)


def test_003_AC_10_03_does_not_put_zero_into_capex_beside_a_fixed_asset_purchase():
    p_total = "jppfs_cor:NetCashProvidedByUsedInInvestmentActivities"
    p_results = deriveFixture(
        [
            builders.buildFact(p_total, "-100000000", "CurrentYearDuration"),
            builders.buildFact(
                UNKNOWN,
                "-100000000",
                "CurrentYearDuration",
                x_name="固定資産取得による支出",
            ),
        ],
        {p_total: {UNKNOWN: 1}},
    )
    assertDoubted(p_results["capex"], [UNKNOWN])


# (項目, 会計基準, 行の名前)。
DOUBTED_NAMES = [
    ("cash_and_deposits", "日本基準", "信託現金"),
    ("cash_and_deposits", "IFRS", "拘束性預金"),
    ("securities", "日本基準", "金融事業の有価証券"),
    ("trade_receivables", "日本基準", "売掛金及び契約資産"),
    ("trade_receivables", "日本基準", "受取手形及び契約資産"),
    ("trade_receivables", "IFRS", "売上債権等"),
    ("trade_receivables", "IFRS", "営業債権"),
    ("trade_receivables", "日本基準", "電子記録債権"),
    ("finished_goods", "日本基準", "商品及び販売用不動産"),
    ("finished_goods", "IFRS", "製品等"),
    ("work_in_process", "日本基準", "仕掛販売用不動産"),
    ("work_in_process", "日本基準", "半製品"),
    ("work_in_process", "IFRS", "未成工事支出金"),
    ("raw_materials", "日本基準", "材料貯蔵品"),
    ("raw_materials", "IFRS", "原料"),
    ("property_plant_equipment", "日本基準", "有形固定資産（純額）"),
    ("intangible_assets", "日本基準", "その他の無形固定資産"),
    ("intangible_assets", "IFRS", "その他の無形資産"),
    ("goodwill", "日本基準", "のれん相当額"),
    ("bonds", "日本基準", "借入金等"),
    ("bonds", "IFRS", "リースに係る負債"),
    ("short_term_borrowings", "IFRS", "借入金等"),
    ("current_portion_of_long_term_borrowings", "IFRS", "社債等"),
    ("long_term_borrowings", "IFRS", "リースに係る負債"),
    ("lease_obligations", "IFRS", "社債等"),
    ("commercial_papers", "IFRS", "コマーシャルペーパー等"),
    ("retained_earnings", "日本基準", "その他の利益剰余金"),
    ("treasury_shares", "IFRS", "自己株式申込証拠金"),
    ("sga_expenses", "日本基準", "販売費"),
    ("sga_expenses", "IFRS", "一般管理費"),
    ("interest_expense", "日本基準", "社債利息"),
    ("interest_expense", "日本基準", "金利スワップ費用"),
    ("extraordinary_income", "日本基準", "その他の特別利益"),
    ("extraordinary_loss", "日本基準", "その他の特別損失"),
    ("depreciation", "日本基準", "減価償却費及び償却費"),
    ("capex", "IFRS", "固定資産取得による支出"),
    ("dividends_paid", "日本基準", "配当金の支払"),
    ("share_buybacks", "IFRS", "自己株式の取得"),
]


@pytest.mark.parametrize(("x_item", "x_standard", "x_name"), DOUBTED_NAMES)
def test_003_SPEC_14_doubts_zero_beside_an_unknown_line_with_a_word(
    x_item, x_standard, x_name
):
    p_rows = buildSections(x_item, x_standard, x_name)
    p_results = deriveRows(*p_rows, x_standard=x_standard)
    assertDoubted(p_results[x_item], [UNKNOWN])


@pytest.mark.parametrize(
    ("x_item", "x_standard", "x_name"),
    [
        ("securities", "日本基準", "投資有価証券"),
        ("finished_goods", "日本基準", "半製品"),
        ("finished_goods", "日本基準", "商品有価証券"),
        ("goodwill", "日本基準", "負ののれん"),
        ("treasury_shares", "IFRS", "自己株式処分差益"),
        ("capex", "日本基準", "固定資産の売却による収入"),
        ("capex", "日本基準", "固定資産の除却による支出"),
        ("capex", "IFRS", "無形固定資産の取得による支出"),
        ("dividends_paid", "日本基準", "非支配株主への配当金の支払額"),
        ("dividends_paid", "日本基準", "少数株主への配当金の支払額"),
        ("share_buybacks", "日本基準", "子会社の自己株式の取得による支出"),
        ("share_buybacks", "日本基準", "自己株式の処分による収入"),
        ("share_buybacks", "IFRS", "自己株式の売却による収入"),
        # コマーシャル・ペーパーの語に、リースはない。
        ("commercial_papers", "IFRS", "リースに係る負債"),
        # 日本基準の借入の5項目は、002 の語のまま。
        ("commercial_papers", "日本基準", "コマーシャルペーパー等"),
    ],
)
def test_003_SPEC_14_keeps_zero_beside_a_line_with_an_excluded_word(
    x_item, x_standard, x_name
):
    p_rows = buildSections(x_item, x_standard, x_name)
    p_results = deriveRows(*p_rows, x_standard=x_standard)
    assertZero(p_results[x_item])


@pytest.mark.parametrize(
    ("x_item", "x_name"),
    [
        ("short_term_borrowings", "借入金等"),
        ("current_portion_of_long_term_borrowings", "社債等"),
        ("long_term_borrowings", "リースに係る負債"),
        ("lease_obligations", "借入金等"),
        ("commercial_papers", "社債等"),
    ],
)
def test_003_SPEC_14_records_no_line_for_the_debt_items_of_japanese_gaap(
    x_item, x_name
):
    p_results = deriveRows(*buildSections(x_item, "日本基準", x_name))
    assertDoubted(p_results[x_item], [])


def test_003_SPEC_14_looks_at_the_lines_below_a_subtotal():
    p_merged = buildRow(
        UNKNOWN,
        100,
        section=SUBTOTAL,
        row_name="社債及び借入金",
        merged_items=itemMap().mergedItems(UNKNOWN, "社債及び借入金"),
    )
    p_results = deriveRows(
        buildRow(IFRS_CURRENT, 130, section=IFRS_CURRENT, is_total=True),
        buildRow(SUBTOTAL, 130, section=IFRS_CURRENT, row_name="小計"),
        buildRow(SUBTOTAL, 130, section=SUBTOTAL, is_total=True),
        p_merged,
        buildRow(OTHER, 30, section=SUBTOTAL, row_name="リースに係る負債"),
        *buildSection(IFRS_NONCURRENT, 50, {OTHER: 50}, row_name="その他"),
        x_standard="IFRS",
    )
    assertDoubted(p_results["commercial_papers"], [UNKNOWN])
    assertDoubted(p_results["lease_obligations"], [OTHER])


def test_003_SPEC_14_records_the_doubtful_lines_of_every_section():
    p_current = buildSection(CURRENT, 100, {UNKNOWN: 100}, row_name="社債等")
    p_noncurrent = buildSection(NONCURRENT, 50, {OTHER: 50}, row_name="借入金等")
    p_results = deriveRows(*p_current, *p_noncurrent)
    assertDoubted(p_results["bonds"], [UNKNOWN, OTHER])


@pytest.mark.parametrize("x_noncurrentTotal", [900 * OKU, None])
def test_003_SPEC_14_keeps_the_002_reason_when_a_section_cannot_be_checked(
    x_noncurrentTotal,
):
    p_rows = buildSection(CURRENT, 100, {UNKNOWN: 100}, row_name="社債等")
    if x_noncurrentTotal is not None:
        p_rows += buildSection(NONCURRENT, x_noncurrentTotal, {OTHER: 50})
    p_result = deriveRows(*p_rows)["bonds"]
    assert (p_result.value, p_result.reason) == (None, UNCONFIRMED)
    assert p_result.basis == []


def test_003_SPEC_14_rejects_a_doubt_rule_of_an_unknown_item(tmp_path):
    p_path = tmp_path / "item_map.toml"
    p_path.write_text(
        '[items]\n[doubts.unknown_item]\nwords."IFRS" = ["語"]\n', encoding="utf-8"
    )
    with pytest.raises(items.UnknownItem):
        items.load_item_map(p_path)
