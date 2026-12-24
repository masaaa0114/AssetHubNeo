"""借入金等明細表の行の名前と項目の対応（003-SPEC-02）。"""

import pytest

from assethub.data import debt_schedule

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
