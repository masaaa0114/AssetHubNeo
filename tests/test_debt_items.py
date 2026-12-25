"""借入の5項目を、貸借対照表と明細表の行から決める（003-SPEC-04、06、10、11、19）。"""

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


UNCONFIRMED = "書類に記載がなく、合計で確かめられない"


def assertUnconfirmed(x_result):
    assert (x_result.value, x_result.status, x_result.reason, x_result.basis) == (
        None,
        "データ不足",
        UNCONFIRMED,
        [],
    )


def buildTables(*x_tables):
    """表が複数ある明細表の事実。x_tables の要素は (行の名前, 当期末残高) の並び。"""
    p_html = "".join(
        builders.buildDebtTable(
            [builders.buildDebtRow(name, current) for name, current in x_lines]
        )
        for x_lines in x_tables
    )
    return builders.buildDebtSchedule(p_html)


def basisNames(x_rows, x_result):
    """根拠の (種類, 行の名前)。"""
    p_names = {(row.section, row.concept): row.row_name for row in x_rows.rows}
    return [
        (basis.kind, p_names[basis.section, basis.concept]) for basis in x_result.basis
    ]


def test_003_AC_04_01_makes_zero_from_the_schedule_and_records_the_rows():
    p_rows = extractRows(
        [
            buildSchedule(
                ("短期借入金", "100"),
                ("1年以内に返済予定のリース債務", "－"),
                ("その他有利子負債", "7"),
                ("合計", "107"),
            )
        ]
    )
    p_results = deriveRows(p_rows)
    for item in (LEASE, PAPER):
        assertValue(p_results[item], 0)
        assert p_results[item].unit == 1_000_000
    # 合計の行と足した行。項目の「－」の行も、使った行として残す。
    assert basisNames(p_rows, p_results[LEASE]) == [
        ("明細表から0", "短期借入金"),
        ("明細表から0", "1年以内に返済予定のリース債務"),
        ("明細表から0", "その他有利子負債"),
        ("明細表から0", "合計"),
    ]
    assert basisNames(p_rows, p_results[PAPER]) == [
        ("明細表から0", "短期借入金"),
        ("明細表から0", "その他有利子負債"),
        ("明細表から0", "合計"),
    ]


def test_003_AC_04_01_keeps_the_document_of_the_schedule_for_zero():
    p_extracted = extractRows([buildSchedule(("短期借入金", "100"), ("合計", "100"))])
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
    assert deriveRows(p_rows)[PAPER].doc_id == "S100BBBB"


def test_003_AC_04_01_needs_every_table_to_agree_with_its_total():
    p_first = (("短期借入金", "100"), ("合計", "100"))
    p_second = (("その他有利子負債", "7"), ("合計", "7"))
    p_rows = extractRows([buildTables(p_first, p_second)])
    p_result = deriveRows(p_rows)[PAPER]
    assertValue(p_result, 0)
    assert [name for _, name in basisNames(p_rows, p_result)] == [
        "短期借入金",
        "合計",
        "その他有利子負債",
        "合計",
    ]


@pytest.mark.parametrize(
    "x_second",
    [
        (("その他有利子負債", "7"),),
        (("その他有利子負債", "7"), ("合計", "－")),
        (("その他有利子負債", "7"), ("合計", "99")),
    ],
)
def test_003_AC_04_02_does_not_make_zero_if_any_table_is_unconfirmed(x_second):
    p_first = (("短期借入金", "100"), ("合計", "100"))
    assertUnconfirmed(deriveFacts(buildTables(p_first, x_second))[PAPER])


@pytest.mark.parametrize(
    "x_total",
    [(("合計", "300"),), (("合計", "－"),), ()],
)
def test_003_AC_04_02_does_not_make_the_dash_lease_zero_without_the_total(x_total):
    p_results = deriveFacts(
        buildSchedule(("短期借入金", "200"), ("リース債務", "－"), *x_total)
    )
    assertUnconfirmed(p_results[LEASE])
    assertUnconfirmed(p_results[PAPER])
    assertValue(p_results[SHORT], 200_000_000)


@pytest.mark.parametrize(("x_total", "x_isZero"), [("302", True), ("303", False)])
def test_003_AC_04_03_allows_one_unit_of_rounding_for_each_added_row(x_total, x_isZero):
    # 「－」の行は足した行に数えないので、幅は2百万円。
    p_result = deriveFacts(
        buildSchedule(
            ("短期借入金", "100"),
            ("長期借入金", "200"),
            ("リース債務", "－"),
            ("合計", x_total),
        )
    )[LEASE]
    if x_isZero:
        assertValue(p_result, 0)
    else:
        assertUnconfirmed(p_result)


def test_003_AC_04_01_treats_a_dash_balance_line_as_no_line():
    p_result = deriveFacts(
        buildAmount("jppfs_cor:CommercialPapersLiabilities", None),
        buildSchedule(("短期借入金", "100"), ("合計", "100")),
    )[PAPER]
    assertValue(p_result, 0)


@pytest.mark.parametrize(("x_total", "x_isZero"), [("298", True), ("297", False)])
def test_003_AC_04_03_allows_the_same_width_for_a_smaller_total(x_total, x_isZero):
    p_result = deriveFacts(
        buildSchedule(("短期借入金", "100"), ("長期借入金", "200"), ("合計", x_total))
    )[LEASE]
    if x_isZero:
        assertValue(p_result, 0)
    else:
        assertUnconfirmed(p_result)


@pytest.mark.parametrize(
    "x_name", ["ノンリコース借入金", "リース未払金", "コマーシャルペーパー"]
)
def test_003_AC_04_02_does_not_make_zero_with_an_unknown_debt_row(x_name):
    # 003-SPEC-03
    p_results = deriveFacts(buildSchedule((x_name, "50"), ("合計", "50")))
    for item in DEBT_ITEMS:
        assertUnconfirmed(p_results[item])


def test_003_AC_04_01_ignores_an_unknown_debt_row_without_an_amount():
    # 003-SPEC-03
    p_results = deriveFacts(
        buildSchedule(
            ("ノンリコース借入金", "－"), ("短期借入金", "100"), ("合計", "100")
        )
    )
    assertValue(p_results[PAPER], 0)


MISMATCH = "明細表と貸借対照表の金額が合わない"
LEASE_CL = "jppfs_cor:LeaseObligationsCL"
LEASE_NCL = "jppfs_cor:LeaseObligationsNCL"
LONG_LINE = "jppfs_cor:LongTermLoansPayable"
PAPER_LINE = "jppfs_cor:CommercialPapersLiabilities"
LONG_NAME = "長期借入金（1年以内に返済予定のものを除く。）"
LEASE_CURRENT_NAME = "1年以内に返済予定のリース債務"
LEASE_NONCURRENT_NAME = "リース債務（1年以内に返済予定のものを除く。）"
SPLIT_LEASE = ((LEASE_CURRENT_NAME, "80"), (LEASE_NONCURRENT_NAME, "300"))


def assertMismatch(x_result):
    assert (x_result.value, x_result.status, x_result.reason, x_result.basis) == (
        None,
        "データ不足",
        MISMATCH,
        [],
    )


def test_003_AC_03_02_takes_the_schedule_sum_with_only_the_noncurrent_line():
    p_rows = extractRows([buildAmount(LEASE_NCL, 300), buildSchedule(*SPLIT_LEASE)])
    p_result = deriveRows(p_rows)[LEASE]
    assertValue(p_result, 380_000_000)
    assert basisNames(p_rows, p_result) == [
        ("明細表の金額", LEASE_CURRENT_NAME),
        ("明細表の金額", LEASE_NONCURRENT_NAME),
    ]


def test_003_AC_03_02_takes_the_schedule_sum_with_only_the_current_line():
    p_results = deriveFacts(buildAmount(LEASE_CL, 80), buildSchedule(*SPLIT_LEASE))
    assertValue(p_results[LEASE], 380_000_000)


def test_003_AC_03_03_rejects_a_noncurrent_line_that_disagrees():
    p_results = deriveFacts(
        buildAmount(LEASE_NCL, 300),
        buildSchedule((LEASE_NONCURRENT_NAME, "200")),
    )
    assertMismatch(p_results[LEASE])


def test_003_AC_03_03_compares_the_lease_term_by_term():
    # 和は同じでも、区分ごとの金額が合わない。
    p_results = deriveFacts(
        buildAmount(LEASE_CL, 100),
        buildAmount(LEASE_NCL, 280),
        buildSchedule(*SPLIT_LEASE),
    )
    assertMismatch(p_results[LEASE])


def test_003_AC_03_03_compares_the_sum_with_an_unsplit_schedule():
    # 003-SPEC-08
    p_schedule = buildSchedule(("リース債務", "380"))
    p_results = deriveFacts(
        buildAmount(LEASE_CL, 80), buildAmount(LEASE_NCL, 300), p_schedule
    )
    assertValue(p_results[LEASE], 380_000_000)
    p_results = deriveFacts(
        buildAmount(LEASE_CL, 80), buildAmount(LEASE_NCL, 200), p_schedule
    )
    assertMismatch(p_results[LEASE])
    p_results = deriveFacts(buildAmount(LEASE_NCL, 300), p_schedule)
    assertMismatch(p_results[LEASE])


def test_003_AC_03_04_includes_the_lease_liability_rows():
    p_results = deriveFacts(
        buildAmount(LEASE_NCL, 60),
        buildSchedule(
            (LEASE_CURRENT_NAME, "10"),
            (LEASE_NONCURRENT_NAME, "20"),
            ("1年以内に返済予定のリース負債", "30"),
            ("リース負債（1年以内に返済予定のものを除く。）", "40"),
        ),
    )
    assertValue(p_results[LEASE], 100_000_000)


def test_003_AC_05_03_rejects_only_the_item_that_disagrees():
    p_results = deriveFacts(
        buildAmount(LONG_LINE, 500),
        buildAmount(PAPER_LINE, 20),
        buildSchedule((LONG_NAME, "400"), ("コマーシャル・ペーパー", "20")),
    )
    assertMismatch(p_results[LONG])
    assertValue(p_results[PAPER], 20_000_000)


@pytest.mark.parametrize(
    ("x_balance", "x_isSame"), [(502, True), (503, False), (498, True), (497, False)]
)
def test_003_AC_05_03_allows_one_unit_for_each_schedule_row(x_balance, x_isSame):
    # 「－」の行は数えないので、幅は2百万円。一致すれば貸借対照表の値を保存する。
    p_result = deriveFacts(
        buildAmount(LONG_LINE, x_balance),
        buildSchedule((LONG_NAME, "200"), ("長期借入金", "300"), (LONG_NAME, "－")),
    )[LONG]
    if x_isSame:
        assertValue(p_result, x_balance * 1_000_000)
        assert p_result.basis == []
    else:
        assertMismatch(p_result)


def test_003_AC_05_03_uses_the_larger_unit_of_the_two():
    # 003-SPEC-08。貸借対照表は千円、明細表は百万円。
    p_result = deriveFacts(
        builders.buildFact(LONG_LINE, "499100000", x_decimals="-3"),
        buildSchedule((LONG_NAME, "500")),
    )[LONG]
    assertValue(p_result, 499_100_000)


def test_003_AC_05_03_compares_a_dash_of_the_schedule_as_zero():
    # 003-SPEC-08
    p_results = deriveFacts(
        buildAmount(PAPER_LINE, 20),
        buildSchedule(("コマーシャル・ペーパー", "－")),
    )
    assertMismatch(p_results[PAPER])


def test_003_AC_05_03_keeps_an_unreadable_balance_line_for_review():
    # 003-SPEC-08
    p_results = deriveFacts(
        buildAmount(LONG_LINE, 500),
        builders.buildFact(PAPER_LINE, "不明"),
        builders.buildFact(LEASE_NCL, "不明"),
        buildSchedule(("コマーシャル・ペーパー", "20"), *SPLIT_LEASE),
    )
    for item in (PAPER, LEASE):
        assert (p_results[item].value, p_results[item].status) == (None, "要確認")


def test_003_AC_05_03_keeps_the_balance_value_without_a_schedule_row():
    # 003-SPEC-09。比べる相手がないので、合計が合わなくても保存する。
    p_results = deriveFacts(
        buildAmount(PAPER_LINE, 20),
        buildAmount(LEASE_CL, 80),
        buildAmount(LEASE_NCL, 300),
        buildSchedule(("短期借入金", "100"), ("合計", "999")),
    )
    assertValue(p_results[PAPER], 20_000_000)
    assertValue(p_results[LEASE], 380_000_000)


def test_003_AC_03_02_keeps_one_lease_line_only_if_the_total_agrees():
    # 003-SPEC-09
    p_rows = extractRows(
        [
            buildAmount(LEASE_NCL, 300),
            buildSchedule(("短期借入金", "100"), ("合計", "100")),
        ]
    )
    p_result = deriveRows(p_rows)[LEASE]
    assertValue(p_result, 300_000_000)
    assert [basis.kind for basis in p_result.basis] == [
        "足した行",
        "明細表から0",
        "明細表から0",
    ]


@pytest.mark.parametrize(
    "x_lines",
    [
        (("短期借入金", "100"), ("合計", "999")),
        (("短期借入金", "100"),),
        (("リース未払金", "50"), ("合計", "50")),
    ],
)
def test_003_AC_03_03_does_not_keep_one_lease_line_if_unconfirmed(x_lines):
    # 003-SPEC-09、003-SPEC-03
    p_results = deriveFacts(buildAmount(LEASE_NCL, 300), buildSchedule(*x_lines))
    assertUnconfirmed(p_results[LEASE])


SHORT_LINE = "jppfs_cor:ShortTermLoansPayable"
SHORT_NAME = "短期借入金"
CURRENT_NAME = "1年以内に返済予定の長期借入金"


def buildSplit(x_balance, *x_lines):
    """短期借入金の行があり、1年内返済予定の行がない年度の行。"""
    return extractRows([buildAmount(SHORT_LINE, x_balance), buildSchedule(*x_lines)])


def deriveSplit(x_balance, *x_lines):
    return deriveRows(buildSplit(x_balance, *x_lines))


def test_003_AC_02_01_splits_the_short_line_by_the_schedule():
    p_rows = buildSplit(300, (SHORT_NAME, "200"), (CURRENT_NAME, "100"))
    p_results = deriveRows(p_rows)
    assertValue(p_results[SHORT], 200_000_000)
    assertValue(p_results[CURRENT], 100_000_000)
    assert basisNames(p_rows, p_results[SHORT]) == [("明細表の金額", SHORT_NAME)]
    assert basisNames(p_rows, p_results[CURRENT]) == [("明細表の金額", CURRENT_NAME)]


def test_003_AC_02_01_keeps_the_short_line_if_only_the_short_amount_agrees():
    # 003-SPEC-05。「短期＋1年内」とは合わず、「短期」だけと合う。
    p_rows = buildSplit(201, (SHORT_NAME, "200"), (CURRENT_NAME, "100"))
    p_results = deriveRows(p_rows)
    assertValue(p_results[SHORT], 201_000_000)
    assert p_results[SHORT].basis == []
    assertValue(p_results[CURRENT], 100_000_000)
    assert basisNames(p_rows, p_results[CURRENT]) == [("明細表の金額", CURRENT_NAME)]


def test_003_AC_02_01_compares_the_sum_before_the_short_amount():
    # 003-SPEC-05。どちらとも端数の幅で合う場合は、和を採る。
    p_results = deriveSplit(201, (SHORT_NAME, "200"), (CURRENT_NAME, "1"))
    assertValue(p_results[SHORT], 200_000_000)
    assertValue(p_results[CURRENT], 1_000_000)


@pytest.mark.parametrize(
    "x_lines",
    [
        ((SHORT_NAME, "200"), (CURRENT_NAME, "100")),
        # 明細表に短期の行がなくても、貸借対照表の値は残さない。
        ((CURRENT_NAME, "100"),),
    ],
)
def test_003_AC_02_02_rejects_both_items_if_neither_comparison_agrees(x_lines):
    p_results = deriveSplit(500, *x_lines)
    assertMismatch(p_results[SHORT])
    assertMismatch(p_results[CURRENT])


def test_003_AC_02_03_makes_the_dash_short_amount_zero():
    p_rows = buildSplit(100, (SHORT_NAME, "－"), (CURRENT_NAME, "100"), ("合計", "100"))
    p_results = deriveRows(p_rows)
    assertValue(p_results[SHORT], 0)
    assertValue(p_results[CURRENT], 100_000_000)
    assert basisNames(p_rows, p_results[SHORT]) == [("明細表の金額", SHORT_NAME)]


def test_003_AC_02_03_adds_a_missing_short_row_as_zero():
    # 003-SPEC-05
    p_rows = buildSplit(100, (CURRENT_NAME, "100"))
    p_results = deriveRows(p_rows)
    assertValue(p_results[SHORT], 0)
    assert p_results[SHORT].unit == 1_000_000
    assert basisNames(p_rows, p_results[SHORT]) == [("明細表から0", CURRENT_NAME)]
    assertValue(p_results[CURRENT], 100_000_000)


@pytest.mark.parametrize("x_short", [((SHORT_NAME, "－"),), ()])
def test_003_AC_02_03_does_not_make_zero_with_an_unknown_debt_row(x_short):
    # 003-SPEC-05、003-SPEC-03
    p_results = deriveSplit(
        100, ("ノンリコース借入金", "50"), *x_short, (CURRENT_NAME, "100")
    )
    assertUnconfirmed(p_results[SHORT])
    assertValue(p_results[CURRENT], 100_000_000)


def test_003_AC_02_01_splits_the_amounts_beside_an_unknown_debt_row():
    # 003-SPEC-03 は、0にする項目だけに当てる。
    p_results = deriveSplit(
        300, ("ノンリコース借入金", "50"), (SHORT_NAME, "200"), (CURRENT_NAME, "100")
    )
    assertValue(p_results[SHORT], 200_000_000)
    assertValue(p_results[CURRENT], 100_000_000)


def test_003_AC_02_01_keeps_an_unreadable_short_line_for_review():
    # 003-SPEC-05、003-SPEC-08
    p_results = deriveFacts(
        builders.buildFact(SHORT_LINE, "不明"),
        buildSchedule((SHORT_NAME, "200"), (CURRENT_NAME, "100")),
    )
    assert (p_results[SHORT].value, p_results[SHORT].status) == (None, "要確認")
    assertValue(p_results[CURRENT], 100_000_000)


def test_003_AC_05_01_allows_one_unit_for_each_added_row():
    p_results = deriveSplit(302, (SHORT_NAME, "200"), (CURRENT_NAME, "100"))
    assertValue(p_results[SHORT], 200_000_000)
    assertValue(p_results[CURRENT], 100_000_000)


def test_003_AC_05_02_rejects_both_items_over_the_rounding_width():
    p_results = deriveSplit(303, (SHORT_NAME, "200"), (CURRENT_NAME, "100"))
    assertMismatch(p_results[SHORT])
    assertMismatch(p_results[CURRENT])


# ここから、明細表が読めない年度（003-SPEC-11）。
CURRENT_LINE = "jppfs_cor:CurrentPortionOfLongTermLoansPayable"


def assertUnreadable(x_result):
    assert (x_result.value, x_result.status, x_result.reason, x_result.basis) == (
        None,
        "データ不足",
        UNREADABLE,
        [],
    )


def test_003_AC_01_02_does_not_make_zero_from_an_amount_that_is_not_a_number():
    p_results = deriveFacts(
        buildSchedule(("コマーシャル・ペーパー", "未定"), ("合計", "－"))
    )
    assertUnreadable(p_results[PAPER])


def test_003_AC_06_02_marks_the_items_without_a_line_if_there_is_no_schedule():
    p_results = deriveFacts()
    for item in DEBT_ITEMS:
        assertUnreadable(p_results[item])


def test_003_AC_06_03_does_not_take_the_opening_balance():
    p_header = ("区分", "当期首残高\n(百万円)", "平均利率\n(％)", "返済期限")
    p_table = builders.buildDebtTable(
        [("リース債務", "50", "1.5", "－"), ("合計", "50", "－", "－")], p_header
    )
    p_results = deriveFacts(builders.buildDebtSchedule(p_table))
    assertUnreadable(p_results[LEASE])


@pytest.mark.parametrize(
    "x_currentLine", [[], [buildAmount(CURRENT_LINE, None)]], ids=["none", "dash"]
)
def test_003_AC_06_04_marks_the_short_line_without_a_current_portion_line(
    x_currentLine,
):
    p_results = deriveFacts(
        buildAmount(SHORT_LINE, 300), buildAmount(LONG_LINE, 500), *x_currentLine
    )
    assertUnreadable(p_results[SHORT])
    assertUnreadable(p_results[CURRENT])
    assertValue(p_results[LONG], 500_000_000)


def test_003_AC_06_04_keeps_the_balance_values_beside_a_current_portion_line():
    p_results = deriveFacts(
        buildAmount(SHORT_LINE, 300),
        buildAmount(CURRENT_LINE, 100),
        buildAmount(PAPER_LINE, 20),
    )
    assertValue(p_results[SHORT], 300_000_000)
    assertValue(p_results[CURRENT], 100_000_000)
    assertValue(p_results[PAPER], 20_000_000)


@pytest.mark.parametrize("x_concept", [LEASE_CL, LEASE_NCL])
def test_003_AC_06_05_does_not_keep_one_lease_line_without_a_schedule(x_concept):
    # 流動負債と固定負債の合計は、内訳の和と合う。
    p_sections = {
        "rol_ConsolidatedBalanceSheet": {
            "jppfs_cor:CurrentLiabilities": {"jppfs_cor:OtherCL": 1},
            "jppfs_cor:NoncurrentLiabilities": {x_concept: 1},
        }
    }
    p_results = deriveFacts(
        buildAmount("jppfs_cor:CurrentLiabilities", 100),
        buildAmount("jppfs_cor:OtherCL", 100),
        buildAmount("jppfs_cor:NoncurrentLiabilities", 300),
        buildAmount(x_concept, 300),
        x_sections=p_sections,
    )
    assertUnreadable(p_results[LEASE])


def test_003_AC_06_05_adds_both_lease_lines_without_a_schedule():
    p_results = deriveFacts(buildAmount(LEASE_CL, 80), buildAmount(LEASE_NCL, 300))
    assertValue(p_results[LEASE], 380_000_000)


def test_003_AC_01_02_does_not_join_a_note_number_and_an_amount():
    # 注の番号の「1」と金額の「1,234」を、11,234 とも 1,234 ともしない。
    p_split = "<p>1</p><p>1,234</p>"
    p_results = deriveFacts(
        buildAmount(LONG_LINE, 500),
        buildSchedule(
            ("短期借入金", p_split),
            ("コマーシャル・ペーパー", p_split),
            (LEASE_NONCURRENT_NAME, p_split),
        ),
    )
    for item in (SHORT, CURRENT, PAPER, LEASE):
        assertUnreadable(p_results[item])
    assertValue(p_results[LONG], 500_000_000)


# ここから、三つの借入金に明細表を使わない場合（003-SPEC-12、003-SPEC-13）。
THREE_BORROWINGS = (SHORT, CURRENT, LONG)
NOT_WRITTEN = "書類に記載がない"
MERGED_NAME = "社債及び借入金"
IN_MERGED = f"まとめた科目に含まれる：{MERGED_NAME}"
UNKNOWN_CONCEPT = f"{builders.COMPANY_PREFIX}:AffiliateLoans"
BORROWING_SCHEDULE = (
    (SHORT_NAME, "200"),
    (CURRENT_NAME, "100"),
    (LONG_NAME, "500"),
    ("合計", "800"),
)


def buildMergedLine(x_name=MERGED_NAME):
    return builders.buildFact(
        f"{builders.COMPANY_PREFIX}:MergedCL", "800000000", x_name=x_name
    )


def buildUnknownLine():
    """対応表にない、名前に「借入」を含む行。"""
    return builders.buildFact(UNKNOWN_CONCEPT, "50000000", x_name="関係会社借入金")


def buildLinks(x_totals, x_role="rol_ConsolidatedBalanceSheet"):
    """計算リンク。x_totals は {合計の要素名: 内訳の要素名の並び}。"""
    return {
        x_role: {
            total: {part: 1 for part in parts} for total, parts in x_totals.items()
        }
    }


def assertLacking(x_result, x_reason):
    assert (x_result.value, x_result.status, x_result.reason, x_result.basis) == (
        None,
        "データ不足",
        x_reason,
        [],
    )


def test_003_AC_14_01_does_not_use_the_schedule_beside_a_merged_line():
    p_results = deriveFacts(
        buildMergedLine(),
        buildSchedule(
            (SHORT_NAME, "200"),
            (LONG_NAME, "500"),
            ("コマーシャル・ペーパー", "20"),
            ("リース債務", "30"),
            ("合計", "750"),
        ),
    )
    for item in THREE_BORROWINGS:
        assertLacking(p_results[item], IN_MERGED)
    # コマーシャル・ペーパーとリース債務は明細表で決める。
    assertValue(p_results[PAPER], 20_000_000)
    assertValue(p_results[LEASE], 30_000_000)


def test_003_AC_14_01_keeps_a_balance_line_beside_a_merged_line():
    # 003-SPEC-12。003-SPEC-05 の分け方も、比べることもしない。
    p_results = deriveFacts(
        buildMergedLine(),
        buildAmount(SHORT_LINE, 300),
        buildAmount(LONG_LINE, 999),
        buildSchedule(*BORROWING_SCHEDULE),
    )
    assertValue(p_results[SHORT], 300_000_000)
    assertValue(p_results[LONG], 999_000_000)
    assertLacking(p_results[CURRENT], IN_MERGED)


def test_003_AC_14_01_covers_all_three_beside_a_line_merging_only_some_of_them():
    # 003-SPEC-12。短期と1年内だけを含むまとめた行。
    p_results = deriveFacts(
        buildAmount("jpigp_cor:BorrowingsCLIFRS", 300),
        buildSchedule(*BORROWING_SCHEDULE),
    )
    for item in THREE_BORROWINGS:
        assertLacking(p_results[item], "まとめた科目に含まれる：借入金")


@pytest.mark.parametrize(
    "x_totals",
    [
        # 銀行は流動と固定に分かれない。
        {"jppfs_cor:Liabilities": [UNKNOWN_CONCEPT]},
        {"jppfs_cor:NoncurrentLiabilities": [UNKNOWN_CONCEPT]},
        # 区分の下の階層の内訳。
        {
            "jppfs_cor:CurrentLiabilities": ["jppfs_cor:OtherCL"],
            "jppfs_cor:OtherCL": [UNKNOWN_CONCEPT],
        },
    ],
    ids=["liabilities", "noncurrent", "deeper"],
)
def test_003_AC_14_02_does_not_use_the_schedule_beside_an_unknown_line(x_totals):
    p_results = deriveFacts(
        buildUnknownLine(),
        # 下の階層を持つ小計の行。
        buildAmount("jppfs_cor:OtherCL", 50),
        buildSchedule(*BORROWING_SCHEDULE),
        x_sections=buildLinks(x_totals),
    )
    for item in THREE_BORROWINGS:
        assertUnconfirmed(p_results[item])
    # コマーシャル・ペーパーは明細表で決める。
    assertValue(p_results[PAPER], 0)


def test_003_AC_14_02_gives_the_merged_reason_first():
    # 003-SPEC-12
    p_results = deriveFacts(
        buildUnknownLine(),
        buildMergedLine(),
        buildSchedule(*BORROWING_SCHEDULE),
        x_sections=buildLinks({"jppfs_cor:CurrentLiabilities": [UNKNOWN_CONCEPT]}),
    )
    for item in THREE_BORROWINGS:
        assertLacking(p_results[item], IN_MERGED)


def test_003_AC_14_02_looks_for_the_unknown_line_only_in_the_liabilities():
    # 003-SPEC-12。キャッシュフローの借入の行では、明細表を使う。
    p_concept = "jppfs_cor:NetIncreaseDecreaseInShortTermLoansPayableFinCF"
    p_total = "jppfs_cor:NetCashProvidedByUsedInFinancingActivities"
    p_results = deriveFacts(
        builders.buildFact(
            p_concept,
            "50000000",
            "CurrentYearDuration",
            x_name="短期借入金の純増減額",
        ),
        buildSchedule(*BORROWING_SCHEDULE),
        x_sections=buildLinks(
            {p_total: [p_concept]}, "rol_ConsolidatedStatementOfCashFlows"
        ),
    )
    assertValue(p_results[SHORT], 200_000_000)


@pytest.mark.parametrize(
    ("x_line", "x_reason"),
    [(buildMergedLine(), IN_MERGED), (buildUnknownLine(), UNCONFIRMED)],
    ids=["merged", "unknown"],
)
def test_003_AC_14_01_is_not_overridden_by_an_unreadable_schedule(x_line, x_reason):
    # 003-SPEC-11 は、003-SPEC-12 の三つの借入金を除く。明細表はない。
    p_results = deriveFacts(
        x_line,
        buildAmount(SHORT_LINE, 300),
        x_sections=buildLinks({"jppfs_cor:CurrentLiabilities": [UNKNOWN_CONCEPT]}),
    )
    assertValue(p_results[SHORT], 300_000_000)
    for item in (CURRENT, LONG):
        assertLacking(p_results[item], x_reason)
    assertUnreadable(p_results[PAPER])


# 銀行の明細表。「合計」の行がない。
BANK_SCHEDULE = (
    ("借用金", "100"),
    ("リース債務", "30"),
    ("コマーシャル・ペーパー", "20"),
)


def deriveBank(*x_lines):
    """貸借対照表が流動と固定に分かれない、銀行の固定データ。"""
    p_borrowed = "jppfs_cor:BorrowedMoneyLiabilitiesBNK"
    return deriveFacts(
        builders.buildFact(p_borrowed, "100000000", x_name="借用金"),
        buildSchedule(*x_lines),
        x_sections=buildLinks({"jppfs_cor:Liabilities": [p_borrowed]}),
    )


def test_003_AC_15_01_takes_the_lease_and_the_paper_of_a_bank():
    p_results = deriveBank(*BANK_SCHEDULE)
    assertValue(p_results[LEASE], 30_000_000)
    assertValue(p_results[PAPER], 20_000_000)


def test_003_AC_15_02_keeps_the_002_results_for_the_borrowings_of_a_bank():
    p_results = deriveBank(*BANK_SCHEDULE)
    for item in THREE_BORROWINGS:
        assertLacking(p_results[item], NOT_WRITTEN)
    assert 100_000_000 not in [p_results[item].value for item in DEBT_ITEMS]


def test_003_AC_15_02_does_not_use_the_borrowing_rows_of_a_bank():
    # 003-SPEC-13。内訳の「借入金」も、003-SPEC-03 に当てない。
    p_results = deriveBank(("借用金", "－"), ("借入金", "100"), ("合計", "100"))
    for item in THREE_BORROWINGS:
        assertLacking(p_results[item], NOT_WRITTEN)
    assertValue(p_results[PAPER], 0)


def test_003_AC_06_04_applies_the_unreadable_schedule_before_an_unreadable_line():
    # 003-SPEC-11。行がある項目は、読めない行なら 002 の「要確認」のまま。
    p_results = deriveFacts(
        builders.buildFact(SHORT_LINE, "不明"),
        builders.buildFact(LEASE_NCL, "不明"),
        builders.buildFact(PAPER_LINE, "不明"),
    )
    assertUnreadable(p_results[SHORT])
    assertUnreadable(p_results[LEASE])
    assert (p_results[PAPER].value, p_results[PAPER].status) == (None, "要確認")
