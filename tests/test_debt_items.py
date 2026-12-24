"""借入の5項目を、貸借対照表と明細表の行から決める（003-SPEC-04、06、10、19）。"""

from dataclasses import replace
from pathlib import Path

import pytest

from assethub.data import derive, extract, items, xbrl
from tests import builders

SHORT = "short_term_borrowings"
CURRENT = "current_portion_of_long_term_borrowings"
LONG = "long_term_borrowings"
PAPER = "commercial_papers"
LEASE = "lease_obligations"
DEBT_ITEMS = (SHORT, CURRENT, LONG, PAPER, LEASE)

ITEM_MAP_PATH = Path(extract.__file__).with_name("item_map.toml")
UNREADABLE = "明細表を読み取れない"


def buildAmount(x_concept, x_millions):
    """貸借対照表の行。x_millions が None なら「－」。"""
    p_value = None if x_millions is None else str(x_millions * 1_000_000)
    return builders.buildFact(x_concept, p_value)


def buildSchedule(*x_lines, x_header=builders.DEBT_HEADER):
    """明細表の事実。x_lines は (行の名前, 当期末残高)。"""
    p_rows = [builders.buildDebtRow(name, current) for name, current in x_lines]
    return builders.buildDebtSchedule(builders.buildDebtTable(p_rows, x_header))


def extractRows(x_facts, x_sections=None, x_standard="Japan GAAP"):
    """架空の XBRL を読み取った、当期の行。"""
    p_zip = builders.buildXbrlZip(
        [buildAmount("jppfs_cor:Assets", 10_000), *x_facts],
        x_sections,
        x_standard=x_standard,
    )
    return extract.extract_year(
        xbrl.read_filing(p_zip), items.load_item_map(ITEM_MAP_PATH), "current"
    )


def deriveRows(x_rows):
    return derive.derive_items(x_rows, items.load_item_map(ITEM_MAP_PATH))


def deriveFacts(*x_facts, x_sections=None, x_standard="Japan GAAP"):
    return deriveRows(extractRows(x_facts, x_sections, x_standard))


def assertValue(x_result, x_value):
    assert (x_result.value, x_result.status, x_result.reason) == (
        x_value,
        "値あり",
        None,
    )


def test_003_AC_01_01_takes_the_schedule_amount_without_a_balance_line():
    p_results = deriveFacts(
        buildSchedule(
            ("長期借入金（1年以内に返済予定のものを除く。）", "500"),
            ("その他の流動負債（コマーシャル・ペーパー）", "20"),
        )
    )
    assertValue(p_results[LONG], 500_000_000)
    assertValue(p_results[PAPER], 20_000_000)


def test_003_AC_01_01_takes_the_amount_when_the_balance_line_is_a_dash():
    p_results = deriveFacts(
        buildAmount("jppfs_cor:CommercialPapersLiabilities", None),
        buildSchedule(("コマーシャル・ペーパー", "20")),
    )
    assertValue(p_results[PAPER], 20_000_000)


def test_003_AC_01_01_takes_the_amount_even_if_the_schedule_total_disagrees():
    p_results = deriveFacts(
        buildSchedule(("短期借入金", "100"), ("合計", "999")),
    )
    assertValue(p_results[SHORT], 100_000_000)


def test_003_AC_01_01_adds_the_rows_of_the_same_item():
    p_results = deriveFacts(
        buildSchedule(
            ("コマーシャル・ペーパー", "20"),
            ("その他有利子負債コマーシャル・ペーパー", "5"),
        )
    )
    assertValue(p_results[PAPER], 25_000_000)


def test_003_AC_01_01_keeps_the_unit_document_and_rows_of_the_schedule():
    p_extracted = extractRows(
        [
            buildSchedule(
                ("1年以内に返済予定のリース債務", "－"),
                ("リース債務（1年以内に返済予定のものを除く。）", "300"),
            )
        ]
    )
    p_rows = replace(
        p_extracted,
        rows=[
            replace(
                row,
                doc_id="S100BBBB"
                if row.section == extract.DEBT_SECTION
                else "S100AAAA",
            )
            for row in p_extracted.rows
        ],
    )
    p_result = deriveRows(p_rows)[LEASE]
    assertValue(p_result, 300_000_000)
    assert (p_result.unit, p_result.doc_id) == (1_000_000, "S100BBBB")
    # 「－」の行も、使った行として残す。
    assert p_result.basis == [
        derive.Basis("明細表の金額", extract.DEBT_SECTION, row.concept)
        for row in p_rows.rows
        if row.section == extract.DEBT_SECTION
    ]


def test_003_AC_01_03_saves_a_thousand_yen_schedule_as_yen():
    p_header = (
        "区分",
        "当期首残高\n(千円)",
        "当期末残高\n(千円)",
        "平均利率\n(％)",
        "返済期限",
    )
    p_result = deriveFacts(
        buildSchedule(("コマーシャル・ペーパー", "20,000"), x_header=p_header)
    )[PAPER]
    assertValue(p_result, 20_000_000)
    assert p_result.unit == 1_000


def test_003_AC_03_01_sums_the_lease_terms_of_the_schedule():
    p_results = deriveFacts(
        buildSchedule(
            ("1年以内に返済予定のリース債務", "80"),
            ("リース債務（1年以内に返済予定のものを除く。）", "300"),
        )
    )
    assertValue(p_results[LEASE], 380_000_000)


def test_003_AC_03_05_does_not_make_the_lease_zero_when_the_totals_agree():
    p_sections = {
        "rol_ConsolidatedBalanceSheet": {
            "jppfs_cor:CurrentLiabilities": {"jppfs_cor:OtherCL": 1},
            "jppfs_cor:NoncurrentLiabilities": {"jppfs_cor:OtherNCL": 1},
        }
    }
    p_results = deriveFacts(
        buildAmount("jppfs_cor:CurrentLiabilities", 100),
        buildAmount("jppfs_cor:OtherCL", 100),
        buildAmount("jppfs_cor:NoncurrentLiabilities", 200),
        buildAmount("jppfs_cor:OtherNCL", 200),
        buildSchedule(("リース債務", "8")),
        x_sections=p_sections,
    )
    assertValue(p_results[LEASE], 8_000_000)


def test_003_AC_06_01_gives_no_unreadable_reason_for_a_readable_schedule():
    p_results = deriveFacts(
        buildAmount("jppfs_cor:LongTermLoansPayable", 500),
        buildSchedule(
            ("長期借入金（1年以内に返済予定のものを除く。）", "500"),
            ("短期借入金", "100"),
        ),
    )
    assertValue(p_results[LONG], 500_000_000)
    assertValue(p_results[SHORT], 100_000_000)
    assert [
        name for name, result in p_results.items() if result.reason == UNREADABLE
    ] == []


def test_003_AC_08_01_keeps_the_002_results_for_ifrs_without_a_schedule():
    p_results = deriveFacts(
        buildAmount("jpigp_cor:BorrowingsNCLIFRS", 500),
        buildAmount("jpigp_cor:LeaseLiabilitiesLiabilitiesIFRS", 300),
        x_standard="IFRS",
    )
    assertValue(p_results[LONG], 500_000_000)
    assertValue(p_results[LEASE], 300_000_000)
    for item in (SHORT, CURRENT, PAPER):
        assert (p_results[item].value, p_results[item].status) == (None, "データ不足")
        assert p_results[item].reason == "書類に記載がない"


@pytest.mark.parametrize("x_standard", ["IFRS", "米国基準"])
def test_003_AC_08_01_ignores_schedule_rows_outside_japanese_gaap(x_standard):
    # 003-SPEC-19
    p_rows = extractRows([buildSchedule(("コマーシャル・ペーパー", "20"))])
    p_result = deriveRows(replace(p_rows, standard=x_standard))[PAPER]
    assert (p_result.value, p_result.status) == (None, "データ不足")


def test_003_AC_08_02_saves_the_ifrs_lease_line_without_an_unreadable_reason():
    p_results = deriveFacts(
        buildAmount("jpigp_cor:LeaseLiabilitiesLiabilitiesIFRS", 300),
        x_standard="IFRS",
    )
    assertValue(p_results[LEASE], 300_000_000)
    assert all(p_results[item].reason != UNREADABLE for item in DEBT_ITEMS)
