"""006: 四半期の業績、会社の予想と修正の履歴、進み具合。"""

from datetime import date
from decimal import Decimal

from assethub.evaluate import figures
from assethub.timing import earnings
from tests import timing_builders

TODAY = date(2026, 12, 25)
FY_END = date(2027, 3, 31)


def build(x_rows, x_today=TODAY):
    p_rows = sorted(x_rows, key=lambda x_row: x_row.disc_date)
    return earnings.buildEarnings(tuple(p_rows), x_today)


def test_006_SPEC_13_single_quarter_is_the_total_minus_the_one_before():
    p_rows = [
        timing_builders.buildStatement(day, period, FY_END, {"Sales": sales, "OP": op})
        for day, period, sales, op in (
            (date(2026, 8, 7), "1Q", 100, 10),
            (date(2026, 11, 7), "2Q", 250, 40),
        )
    ]

    p_second, p_first = build(p_rows).quarters

    assert (p_second.kind, p_first.kind) == ("2Q", "1Q")
    assert p_second.totals[0].value == 250
    assert p_second.singles[0].value == 150
    assert p_second.singleMargin.value == Decimal("0.2")
    assert p_first.singles == p_first.totals
    assert p_second.differences[0].reason == earnings.NO_YEAR_AGO
    # 開示にない経常利益は、0にしない。
    assert p_second.singles[2].status == figures.MISSING


def test_006_SPEC_13_a_missing_quarter_before_is_a_gap():
    p_row = timing_builders.buildStatement(TODAY, "3Q", FY_END, {"Sales": 100})

    p_quarter = build([p_row]).quarters[0]

    assert p_quarter.totals[0].value == 100
    assert p_quarter.singles[0].reason == earnings.NO_PREVIOUS


def test_006_SPEC_13_twelve_quarters_with_the_difference_from_the_year_before():
    p_rows = [
        timing_builders.buildStatement(
            date(year - 1 if period in ("1Q", "2Q") else year, month, 7),
            period,
            date(year, 3, 31),
            {"Sales": (year - 2020) * 100 * count},
        )
        for year in range(2022, 2027)
        for count, (period, month) in enumerate(
            (("1Q", 8), ("2Q", 11), ("3Q", 2), ("FY", 5)), start=1
        )
        # 開示が抜けた四半期。
        if (year, period) != (2025, "2Q")
    ]

    p_quarters = build(p_rows).quarters

    assert len(p_quarters) == 12
    assert (p_quarters[-1].fyEnd, p_quarters[-1].kind) == (date(2024, 3, 31), "1Q")
    assert p_quarters[0].singles[0].value == 600
    assert p_quarters[0].differences[0].value == 100
    p_gap = next(each for each in p_quarters if each.row is None)
    assert (p_gap.fyEnd, p_gap.kind) == (date(2025, 3, 31), "2Q")
    assert p_gap.totals[0].reason == earnings.NO_ROW
    # 抜けた四半期の次は、3か月分を出せない。
    p_after = p_quarters[p_quarters.index(p_gap) - 1]
    assert p_after.singles[0].reason == earnings.NO_PREVIOUS


def test_006_SPEC_13_another_standard_is_not_subtracted():
    p_rows = [
        timing_builders.buildStatement(day, period, FY_END, {"Sales": 100}, docType)
        for day, period, docType in (
            (date(2026, 8, 7), "1Q", "1QFinancialStatements_Consolidated_JP"),
            (date(2026, 11, 7), "2Q", "2QFinancialStatements_Consolidated_IFRS"),
        )
    ]

    p_quarter = build(p_rows).quarters[0]

    assert p_quarter.singles[0].reason == earnings.OTHER_BASIS
    # 日本基準でない決算には、経常利益がない。
    assert p_quarter.totals[2].status == earnings.NOT_APPLICABLE


def test_006_SPEC_13_a_corrected_disclosure_replaces_the_old_one():
    p_rows = [
        timing_builders.buildStatement(day, "1Q", FY_END, {"Sales": sales})
        for day, sales in ((date(2026, 8, 7), 100), (date(2026, 8, 20), 90))
    ]

    p_quarters = build(p_rows).quarters

    assert [each.totals[0].value for each in p_quarters] == [90]


def test_006_SPEC_14_forecast_history_tells_the_direction_and_the_rate():
    p_result = build(timing_builders.listStatements())

    p_changes = [each.change for each in p_result.forecasts if each.fyEnd == FY_END]
    assert p_changes[0] == "営業利益 上方 25.0％（前 48百万円）"
    assert p_changes[1] == earnings.UNCHANGED
    assert p_changes[-1] == earnings.FIRST
    assert earnings.describeDocument(p_result.forecasts[0].row) == "業績予想の修正"


def test_006_SPEC_14_revision_of_the_half_year_only_is_listed():
    p_rows = [
        timing_builders.buildStatement(
            date(2026, 8, 6), "1Q", FY_END, {"FNP": 105, "FNP2Q": 40}
        ),
        timing_builders.buildStatement(
            date(2026, 9, 24), "2Q", FY_END, {"FNP2Q": 58}, "EarnForecastRevision"
        ),
    ]

    p_result = build(p_rows)

    assert [each.change for each in p_result.forecasts] == [earnings.FIRST]
    assert [each.change for each in p_result.halfForecasts] == [
        "純利益 上方 45.0％（前 0百万円）",
        earnings.FIRST,
    ]


def test_006_SPEC_14_next_year_half_forecast_belongs_to_the_next_year():
    p_row = timing_builders.buildStatement(
        date(2026, 5, 12),
        "FY",
        date(2026, 3, 31),
        {"NxFNp2Q": 40, "NxFSales2Q": 700},
        x_nextFyEnd=FY_END,
    )

    p_half = build([p_row]).halfForecasts[0]

    assert p_half.fyEnd == FY_END
    assert [p_half.values[index].value for index in (0, 3)] == [700, 40]


def test_006_SPEC_14_downward_revision_from_a_loss_has_no_rate():
    p_rows = [
        timing_builders.buildStatement(day, "1Q", FY_END, {"FOP": value})
        for day, value in ((date(2026, 8, 7), -100), (date(2026, 8, 20), -200))
    ]

    assert build(p_rows).forecasts[0].change == "営業利益 下方（前 0百万円）"


def test_006_SPEC_14_a_withdrawn_forecast_is_told():
    p_rows = [
        timing_builders.buildStatement(date(2026, 8, 7), "1Q", FY_END, {"FOP": 5}),
        timing_builders.buildStatement(date(2026, 11, 7), "2Q", FY_END, {"OP": 3}),
    ]

    assert build(p_rows).forecasts[0].change == earnings.WITHDRAWN


def test_006_SPEC_14_only_the_last_three_years_are_listed():
    p_rows = [
        timing_builders.buildStatement(day, "1Q", FY_END, {"FOP": value})
        for day, value in ((date(2023, 12, 25), 5), (date(2023, 12, 26), 6))
    ]

    p_forecasts = build(p_rows).forecasts

    assert [each.row.disc_date.day for each in p_forecasts] == [26]
    # 表に出さない古い予想とも比べる。
    assert "上方" in p_forecasts[0].change


def test_006_SPEC_14_half_forecast_ends_with_the_second_quarter():
    p_row = timing_builders.buildStatement(
        date(2026, 11, 7), "2Q", FY_END, {"FNP2Q": 40}
    )

    assert build([p_row]).halfForecasts == ()


def test_006_SPEC_15_progress_uses_the_latest_forecast_of_each_item():
    p_progress = build(timing_builders.listStatements()).progress

    assert p_progress.quarter.kind == "2Q"
    assert p_progress.rates[0].value == Decimal("0.5")
    # 修正後の営業利益の予想は60百万円、累計は24百万円。
    assert p_progress.rates[1].value == Decimal("0.4")
    # 経常利益の予想は開示されていない。
    assert p_progress.rates[2].value is None
    # 修正にない純利益は、前の予想のまま。
    assert p_progress.rates[3].value == Decimal("0.5")


def test_006_SPEC_15_no_progress_after_the_full_year():
    p_rows = [
        row for row in timing_builders.listStatements() if row.fy_end.year == 2026
    ]

    assert build(p_rows).progress is None
