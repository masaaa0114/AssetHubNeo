"""借入金等明細表の読み取り（003-SPEC-01、003-SPEC-02、003-SPEC-17）。"""

import builders
import pytest

from assethub.data import debt_schedule, extract

SHORT = "short_term_borrowings"
CURRENT = "current_portion_of_long_term_borrowings"
LONG = "long_term_borrowings"
PAPER = "commercial_papers"
LEASE = "lease_obligations"


def assertLine(x_rowName, x_item, x_term=None):
    p_line = debt_schedule.classify(x_rowName)
    assert p_line == debt_schedule.ScheduleLine(x_item, x_term)


@pytest.mark.parametrize(
    ("x_rowName", "x_term"),
    [
        ("１年以内に返済予定のリース債務", "current"),
        ("リース債務（１年以内に返済予定のものを除く。）", "noncurrent"),
        ("１年以内に返済予定のリース負債", "current"),
        ("リース負債（１年以内に返済予定のものを除く。）", "noncurrent"),
    ],
)
def test_003_AC_03_04_lease_debt_and_lease_liability_rows(x_rowName, x_term):
    assertLine(x_rowName, LEASE, x_term)


@pytest.mark.parametrize(
    ("x_rowName", "x_term"),
    [
        # 9社の明細表にある、ほかの書き方。
        ("1年以内に返済予定のリース債務", "current"),
        ("リース債務(1年以内に返済予定のものを除く。)", "noncurrent"),
        ("リース債務（１年以内に返済予定のものを除きます）", "noncurrent"),
        ("リース債務", "all"),
        # 「1年内」で始まる書き方と、分かれていないリース負債。
        ("１年内返済予定のリース債務", "current"),
        ("リース負債", "all"),
    ],
)
def test_003_AC_03_04_lease_term(x_rowName, x_term):
    assertLine(x_rowName, LEASE, x_term)


@pytest.mark.parametrize(
    "x_rowName",
    [
        "コマーシャル・ペーパー",
        "コマーシャル・ペーパー（１年以内返済予定）",
        "その他の流動負債（コマーシャル・ペーパー（１年以内返済予定））",
        "その他有利子負債コマーシャル・ペーパー（１年以内返済予定）",
        # 半角のカタカナと中黒。
        "ｺﾏｰｼｬﾙ･ﾍﾟｰﾊﾟｰ",
    ],
)
def test_003_AC_03_04_commercial_paper_rows(x_rowName):
    assertLine(x_rowName, PAPER)


@pytest.mark.parametrize(
    ("x_rowName", "x_item"),
    [
        ("１年以内に返済予定の長期借入金", CURRENT),
        ("1年以内に返済予定の長期借入金", CURRENT),
        ("１年内返済予定の長期借入金", CURRENT),
        ("長期借入金（１年以内に返済予定のものを除く。）", LONG),
        ("長期借入金(1年以内に返済予定のものを除く。)", LONG),
        ("長期借入金（１年以内に返済予定のものを除きます）", LONG),
        ("短期借入金", SHORT),
        ("短期 借入金　", SHORT),
        ("合計", "total"),
        ("合　計", "total"),
        ("計", "total"),
    ],
)
def test_003_AC_03_04_borrowing_and_total_rows(x_rowName, x_item):
    assertLine(x_rowName, x_item)


@pytest.mark.parametrize(
    "x_rowName",
    [
        "",
        "区分",
        "小計",
        "借入金",
        "借用金",
        "その他有利子負債",
        "その他固定負債（預り保証金）",
        "その他流動負債（預り保証金）",
        "ノンリコース借入金",
        "短期借入金（注）",
        "社債",
    ],
)
def test_003_AC_03_04_unknown_rows_are_not_items(x_rowName):
    assert debt_schedule.classify(x_rowName) is None


NO_COLUMN = "「当期末残高」の列がある表がない"
BAD_UNIT = "単位が分からない"
BAD_AMOUNT = "金額が数値でない"
AMBIGUOUS = "金額の列が分からない"


def readRows(x_rows, x_which="current", x_header=builders.DEBT_HEADER):
    p_html = builders.buildDebtTable(x_rows, x_header)
    return debt_schedule.readSchedule(p_html, x_which)


def summarize(x_rows):
    """行の (名前, 金額, 書かれた文字) の並び。"""
    return [(x_row.row_name, x_row.value, x_row.written) for x_row in x_rows]


def assertUnreadable(x_html, x_which, x_reason):
    with pytest.raises(debt_schedule.UnreadableSchedule) as p_caught:
        debt_schedule.readSchedule(x_html, x_which)
    assert str(p_caught.value) == x_reason


def test_003_AC_01_03_reads_thousand_yen_as_yen():
    p_header = ("区分", "当期首残高(千円)", "当期末残高(千円)")

    p_rows = readRows(
        [("コマーシャル・ペーパー", "10,000", "20,000")], x_header=p_header
    )

    assert p_rows == [
        extract.Row(
            section=extract.DEBT_SECTION,
            concept="1-2",
            is_total=False,
            row_name="コマーシャル・ペーパー",
            value=20_000_000,
            written=None,
            sign=1,
            unit=1_000,
        )
    ]
    assert type(p_rows[0].value) is int
    assert extract.DEBT_SECTION == "借入金等明細表"


@pytest.mark.parametrize(
    ("x_heading", "x_unit"),
    [
        ("当期末残高(円)", 1),
        ("当期末残高(千円)", 1_000),
        ("当期末残高（百万円）", 1_000_000),
        ("当期末　残高 （百万円）", 1_000_000),
        ("<p><span>当期末残高</span></p><p><span>（百万円）</span></p>", 1_000_000),
    ],
)
def test_003_AC_01_03_reads_the_column_and_unit_from_the_heading(x_heading, x_unit):
    p_rows = readRows([("短期借入金", "1,234")], x_header=("区分", x_heading))

    assert [(x_row.value, x_row.unit) for x_row in p_rows] == [(1_234 * x_unit, x_unit)]


@pytest.mark.parametrize(
    "x_heading",
    ["当期末残高", "当期末残高(億円)", "当期末残高(百万円)(注)1", "当期末残高百万円"],
)
def test_003_AC_01_02_unknown_unit_is_unreadable(x_heading):
    p_html = builders.buildDebtTable([("短期借入金", "1")], ("区分", x_heading))

    assertUnreadable(p_html, "current", BAD_UNIT)


def test_003_AC_01_03_reads_the_prior_balance_column():
    p_rows = readRows(
        [builders.buildDebtRow("短期借入金", "200", "100")], x_which="prior"
    )

    assert [x_row.value for x_row in p_rows] == [100_000_000]


def test_003_AC_06_03_does_not_take_the_prior_balance_for_the_current_one():
    p_header = ("区分", "当期首残高(百万円)")
    p_html = builders.buildDebtTable([("リース債務", "300")], p_header)

    assertUnreadable(p_html, "current", NO_COLUMN)


def test_003_AC_06_03_missing_prior_column_is_unreadable():
    p_header = ("区分", "当期末残高(百万円)")
    p_html = builders.buildDebtTable([("リース債務", "300")], p_header)

    assertUnreadable(p_html, "prior", "「当期首残高」の列がある表がない")


@pytest.mark.parametrize("x_html", ["", "<p>該当事項はありません。</p>"])
def test_003_AC_06_03_no_table_with_the_column_is_unreadable(x_html):
    assertUnreadable(x_html, "current", NO_COLUMN)


def test_003_AC_01_03_reads_every_table_that_has_the_column():
    # 返済予定額の表は読まない。参考のコマーシャル・ペーパーの表は読む。
    p_balances = builders.buildDebtTable(
        [
            builders.buildDebtRow("短期借入金", "100"),
            builders.buildDebtRow("合計", "100"),
        ]
    )
    p_repayment = builders.buildDebtTable(
        [("長期借入金", "未定")], ("区分", "1年超2年以内(百万円)")
    )
    p_reference = builders.buildDebtTable(
        [("コマーシャル・ペーパー", "20")], ("区分", "当期末残高(百万円)")
    )

    p_rows = debt_schedule.readSchedule(
        p_balances + p_repayment + p_reference, "current"
    )

    assert [(x_row.concept, x_row.row_name, x_row.is_total) for x_row in p_rows] == [
        ("1-2", "短期借入金", False),
        ("1-3", "合計", True),
        ("3-2", "コマーシャル・ペーパー", False),
    ]


# 半角の「-」と全角の「－」、ほかの見た目が同じ4つの文字。
@pytest.mark.parametrize(
    "x_dash",
    ["-", "\uff0d", "\u2010", "\u2013", "\u2014", "\u2015", "\u2212"],
)
def test_003_AC_01_02_dashes_have_no_amount(x_dash):
    p_rows = readRows([builders.buildDebtRow("短期借入金", x_dash)])

    assert summarize(p_rows) == [("短期借入金", None, extract.DASH)]


def test_003_AC_01_02_one_half_width_dash_keeps_the_table_readable():
    p_rows = readRows(
        [
            ("その他有利子負債", "", "", "", ""),
            builders.buildDebtRow("短期借入金", "-"),
            builders.buildDebtRow("長期借入金", "500"),
            builders.buildDebtRow("合計", "500"),
        ]
    )

    assert summarize(p_rows) == [
        ("短期借入金", None, extract.DASH),
        ("長期借入金", 500_000_000, None),
        ("合計", 500_000_000, None),
    ]


@pytest.mark.parametrize(
    ("x_text", "x_value"),
    [
        ("0", 0),
        ("999", 999),
        ("1,234,567", 1_234_567),
        ("１，２３４", 1_234),
        ("　1,234 ", 1_234),
        ("<p></p><p>1,234</p>", 1_234),
    ],
)
def test_003_AC_01_03_reads_amounts(x_text, x_value):
    p_rows = readRows([builders.buildDebtRow("短期借入金", x_text)])

    assert [x_row.value for x_row in p_rows] == [x_value * 1_000_000]


@pytest.mark.parametrize(
    "x_text",
    [
        "未定",
        "--",
        "1234",
        "1.5",
        "-100",
        "△100",
        "1,23",
        "1 1,234",
        "<p>\n1 1,234</p>",
        "※1 1,234",
    ],
)
def test_003_AC_01_02_other_text_makes_the_whole_table_unreadable(x_text):
    p_html = builders.buildDebtTable(
        [
            builders.buildDebtRow("短期借入金", "100"),
            builders.buildDebtRow("コマーシャル・ペーパー", x_text),
        ]
    )

    assertUnreadable(p_html, "current", BAD_AMOUNT)


@pytest.mark.parametrize("x_which", ["current", "prior"])
@pytest.mark.parametrize(
    "x_text",
    [
        "<p>1</p><p>1,234</p>",
        "<p>1<br/>1,234</p>",
        "<p><sup>1</sup>1,234</p>",
        "<p><span>※1</span><span>1,234</span></p>",
        "<p><span>1,</span><span>234</span></p>",
    ],
)
def test_003_AC_01_02_a_split_amount_is_not_joined(x_text, x_which):
    p_html = builders.buildDebtTable(
        [builders.buildDebtRow("短期借入金", x_text, x_text)]
    )

    assertUnreadable(p_html, x_which, BAD_AMOUNT)


@pytest.mark.parametrize("x_which", ["current", "prior"])
@pytest.mark.parametrize(
    "x_text",
    [
        # 上付き・下付きの注の番号（¹1,234、²1,234、1,234⁴、₁1,234）。
        "\u00b91,234",
        "\u00b21,234",
        "1,234\u2074",
        "\u20811,234",
        "<p>&sup1;1,234</p>",
        # 注の番号だけの欄（¹）。
        "\u00b9",
        # 丸数字（①、⑩、㉑）。
        "\u24601,234",
        "\u24691,234",
        "\u32511,234",
        # 数字とカンマの1文字（U+1F102）。NFKC では「1,234」になる。
        "\U0001f102234",
        # 太字の数字の形をした文字（U+1D7CF）。
        "\U0001d7cf1,234",
        # ⑴、㈠、⒈。
        "\u24741,234",
        "\u32201,234",
        "\u24881,234",
    ],
)
def test_003_AC_01_02_a_note_mark_character_is_not_read_as_a_digit(x_text, x_which):
    p_html = builders.buildDebtTable(
        [builders.buildDebtRow("短期借入金", x_text, x_text)]
    )

    assertUnreadable(p_html, x_which, BAD_AMOUNT)


@pytest.mark.parametrize(
    "x_name", ["1年以内に返済予定の長期借入金", "リース債務", "合計"]
)
def test_003_AC_01_02_empty_item_row_is_unreadable(x_name):
    p_html = builders.buildDebtTable([(x_name, "", "", "", "")])

    assertUnreadable(p_html, "current", BAD_AMOUNT)


@pytest.mark.parametrize("x_name", ["短期借入金", "その他有利子負債"])
def test_003_AC_01_02_empty_amount_beside_other_text_is_unreadable(x_name):
    p_html = builders.buildDebtTable([(x_name, "1", "", "1.5", "")])

    assertUnreadable(p_html, "current", BAD_AMOUNT)


def test_003_AC_01_02_skips_only_an_empty_row_that_is_no_item():
    p_rows = readRows(
        [
            ("その他有利子負債", "", "", "", ""),
            ("（注）期末残高を記載しています。",),
            builders.buildDebtRow("預り金", "30"),
        ]
    )

    assert summarize(p_rows) == [("預り金", 30_000_000, None)]


def test_003_AC_01_02_reads_a_split_row_name_joined():
    p_name = "<p>1年以内に返済予定の</p><p>長期借入金</p>"

    p_rows = readRows([builders.buildDebtRow(p_name, "100")])

    assert summarize(p_rows) == [("1年以内に返済予定の長期借入金", 100_000_000, None)]


def test_003_AC_01_02_reads_a_row_name_over_two_columns():
    p_header = (("区分", 1, 2), "当期末残高(百万円)")

    p_rows = readRows(
        [
            (("その他有利子負債", 2, 1), "コマーシャル・ペーパー", "20"),
            ("預り金", "30"),
        ],
        x_header=p_header,
    )

    assert summarize(p_rows) == [
        ("その他有利子負債コマーシャル・ペーパー", 20_000_000, None),
        ("預り金", 30_000_000, None),
    ]


@pytest.mark.parametrize(
    "x_header",
    [
        ("区分", ("当期末残高(百万円)", 1, 2), "返済期限"),
        # 文字のない見出しのセルは、見出しに数えない。
        ("区分", "当期末残高(百万円)", "<p></p>", "返済期限"),
        ("区分", "当期末残高(百万円)", "", "返済期限"),
    ],
)
def test_003_AC_01_02_text_under_a_wide_amount_heading_is_unreadable(x_header):
    p_split = builders.buildDebtTable([("短期借入金", "1", "1,234", "－")], x_header)
    p_single = builders.buildDebtTable([("短期借入金", "1,234", "", "－")], x_header)

    assertUnreadable(p_split, "current", AMBIGUOUS)
    p_rows = debt_schedule.readSchedule(p_single, "current")
    assert [x_row.value for x_row in p_rows] == [1_234_000_000]
