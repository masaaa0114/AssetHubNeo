"""004: 表示の丸め、表、実行の結果の形（004-SPEC-19、29）。"""

from datetime import datetime
from decimal import Decimal

import pytest

from assethub.clock import JST
from assethub.data import item_result
from assethub.evaluate import figures, markdown, run, valuation


def buildFigure(x_value):
    return figures.Figure(Decimal(x_value), item_result.HAS_VALUE)


def test_004_AC_31_03_price_is_shown_truncated_and_zone_uses_the_full_value():
    p_tentative = buildFigure("1168.82780")

    p_text = markdown.formatFigure(p_tentative, figures.VALUE_PER_SHARE)
    p_zone, _, _ = valuation.decideZone(
        Decimal("1168.5"),
        buildFigure("1558.43707"),
        p_tentative,
        buildFigure("737"),
    )

    assert p_text == "1,168円"
    # 表示の 1,168円より高い終値でも、切り捨てる前の値以下なので「買い」。
    assert p_zone == "買い"


@pytest.mark.parametrize(
    ("x_value", "x_unit", "x_text"),
    [
        ("1234500000", figures.YEN, "1,235百万円"),
        ("-1234500000", figures.YEN, "-1,235百万円"),
        ("499999", figures.YEN, "0百万円"),
        ("-499999", figures.YEN, "0百万円"),
        ("0.12345", figures.PERCENT, "12.3％"),
        ("0.1235", figures.PERCENT, "12.4％"),
        ("12.5", figures.PERCENT, "1,250.0％"),
        ("1.005", figures.TIMES, "1.01倍"),
        ("12.3", figures.YEARS, "12.30年"),
        ("100000000", figures.SHARES, "100,000,000株"),
        ("3", figures.COUNT, "3回"),
        ("1.5", figures.COUNT, "1.5回"),
        ("1234.5", figures.PRICE, "1,234.5円"),
        ("1000", figures.PRICE, "1,000円"),
        ("33.33333333333333333333333333333333", figures.PRICE, "33.33円"),
        ("66.665", figures.PRICE, "66.67円"),
        ("1558.99999", figures.VALUE_PER_SHARE, "1,558円"),
        ("-10.9", figures.VALUE_PER_SHARE, "-10円"),
        ("-0.9", figures.VALUE_PER_SHARE, "0円"),
    ],
)
def test_004_SPEC_29_value_is_rounded_for_its_unit(x_value, x_unit, x_text):
    assert markdown.formatFigure(buildFigure(x_value), x_unit) == x_text


@pytest.mark.parametrize("x_value", ["あり", "なし"])
def test_004_SPEC_29_flag_is_shown_as_saved(x_value):
    p_figure = figures.Figure(x_value, item_result.HAS_VALUE)

    assert markdown.formatFigure(p_figure, figures.FLAG) == x_value


@pytest.mark.parametrize(
    "x_status",
    [
        figures.MISSING,
        figures.NEEDS_REVIEW,
        figures.EXCLUDED,
        figures.UNCOMPUTABLE,
        figures.NOT_JUDGED,
        figures.UNDECIDED,
        figures.UNREADABLE_RULE,
    ],
)
def test_004_SPEC_29_no_value_is_shown_as_the_status(x_status):
    p_figure = figures.Figure(None, x_status, "理由")

    assert markdown.formatFigure(p_figure, figures.YEN) == x_status
    assert markdown.formatDifference(p_figure, figures.PERCENT) == x_status


@pytest.mark.parametrize(
    ("x_value", "x_unit", "x_text"),
    [
        ("0.15", figures.PERCENT, "+15.0ポイント"),
        ("-0.0525", figures.PERCENT, "-5.3ポイント"),
        ("0", figures.PERCENT, "+0.0ポイント"),
        ("-0.0001", figures.PERCENT, "+0.0ポイント"),
        ("0.5", figures.TIMES, "+0.50倍"),
        ("-1234500000", figures.YEN, "-1,235百万円"),
        ("2000000", figures.YEN, "+2百万円"),
        ("-1", figures.COUNT, "-1回"),
    ],
)
def test_004_SPEC_29_difference_has_a_sign(x_value, x_unit, x_text):
    assert markdown.formatDifference(buildFigure(x_value), x_unit) == x_text


def test_004_SPEC_29_table_is_not_broken_by_the_company_name():
    p_lines = markdown.buildTable(
        ("証券コード", "社名"), [("80010", "架空|商事\n本社"), ("80020", None)]
    )

    assert p_lines == [
        "| 証券コード | 社名 |",
        "| --- | --- |",
        r"| 80010 | 架空\|商事 本社 |",
        "| 80020 | - |",
    ]


def test_004_SPEC_29_run_holds_the_results_and_the_failed_companies():
    p_failure = run.FailedCompany("80020", None, None, ("一覧にない",))

    p_run = run.EvaluateRun(
        startedAt=datetime(2026, 12, 25, 10, 0, 0, tzinfo=JST),
        codes=("80020",),
        evaluations=(),
        comparisons=(),
        failures=(p_failure,),
        rules=None,
    )

    assert p_run.failures == (p_failure,)
    assert (p_run.folder, p_run.writeError) == (None, None)
