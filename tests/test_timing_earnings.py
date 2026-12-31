"""006: 四半期の業績と、会社の予想の履歴（006-SPEC-20、006-SPEC-21）。"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from assethub.integrations import jquants
from assethub.timing import earnings
from tests import builders

TODAY = date(2026, 12, 24)
KINDS = {1: "1Q", 2: "2Q", 3: "3Q", 4: "FY"}
# 四半期の終わりから公表まで。
DELAY = timedelta(days=40)
JAPAN = "FinancialStatements_Consolidated_JP"
IFRS = "FinancialStatements_Consolidated_IFRS"
FORECAST_REVISION = "EarnForecastRevision"
_counter = iter(range(1, 10_000))


def buildRow(x_date, x_docType, x_periodType, x_fyEnd, **x_overrides):
    """公表1件。書かない数は値なし。"""
    p_numbers = dict.fromkeys(
        [
            *("Sales", "OP", "OdP", "NP", "FSales", "FOP", "FOdP", "FNP"),
            *("NxFSales", "NxFOP", "NxFOdP", "NxFNp"),
        ],
        "",
    )
    p_record = builders.buildStatement(
        "80350",
        str(next(_counter)),
        x_date.isoformat(),
        DocType=x_docType,
        CurPerType=x_periodType,
        CurFYEn=x_fyEnd.isoformat(),
        **(p_numbers | {name: str(value) for name, value in x_overrides.items()}),
    )
    return jquants.parseStatement(p_record, "8035")


def buildQuarter(x_fyYear, x_quarter, x_sales, x_docType=JAPAN, x_days=0, **x_values):
    """x_fyYear 年3月期の四半期。x_sales は累計。ほかの項目は、その 1/10。"""
    p_month = {1: (-1, 6), 2: (-1, 9), 3: (-1, 12), 4: (0, 3)}[x_quarter]
    p_end = date(x_fyYear + p_month[0], p_month[1], 30)
    p_values = {name: x_sales // 10 for name in ("OP", "OdP", "NP")} | x_values
    return buildRow(
        p_end + DELAY + timedelta(days=x_days),
        KINDS[x_quarter] + x_docType,
        KINDS[x_quarter],
        date(x_fyYear, 3, 31),
        Sales=x_sales,
        **p_values,
    )


def buildYears(x_years, x_skipped=()):
    """年ごとに、四半期の売上高が 100、200、300、400 に年の番号を足した公表。"""
    p_rows = []
    for number, year in enumerate(x_years):
        p_total = 0
        for quarter in KINDS:
            p_total += quarter * 100 + number
            if (year, quarter) not in x_skipped:
                p_rows.append(buildQuarter(year, quarter, p_total))
    return p_rows


def getSales(x_quarter):
    return x_quarter.items[0]


def test_006_AC_25_01_twelve_quarters_with_the_difference_from_a_year_ago():
    p_quarters = earnings.buildQuarters(buildYears([2024, 2025, 2026]))

    assert len(p_quarters) == 12
    assert [each.label for each in p_quarters][:5] == [
        "2024年3月期 第1四半期",
        "2024年3月期 第2四半期",
        "2024年3月期 第3四半期",
        "2024年3月期 第4四半期",
        "2025年3月期 第1四半期",
    ]
    p_last = getSales(p_quarters[-1])
    # 3か月分は、通期の累計から第3四半期までの累計を引く。
    assert p_last.cumulative.value == 1008
    assert p_last.threeMonths.value == 402
    assert p_last.difference.value == 1
    assert p_quarters[-1].discDate == date(2026, 3, 30) + DELAY
    # 最も古い年は、比べる前の年がない。
    p_first = getSales(p_quarters[0])
    assert p_first.threeMonths.value == p_first.cumulative.value == 100
    assert p_first.difference.status == "データ不足"
    assert "前の年" in p_first.difference.reason


def test_006_AC_25_02_only_the_newest_twelve_quarters():
    p_rows = [buildQuarter(2023, 4, 900), *buildYears([2024, 2025, 2026])]

    p_quarters = earnings.buildQuarters(p_rows)

    assert len(p_quarters) == 12
    assert p_quarters[0].label == "2024年3月期 第1四半期"


def test_006_AC_25_03_quarter_not_disclosed_is_missing():
    p_quarters = earnings.buildQuarters(buildYears([2025, 2026], x_skipped=[(2026, 2)]))

    assert len(p_quarters) == 8
    p_missing = p_quarters[5]
    assert (p_missing.label, p_missing.discDate) == ("2026年3月期 第2四半期", None)
    for item in p_missing.items:
        for figure in (item.cumulative, item.threeMonths, item.difference):
            assert (figure.value, figure.status) == (None, "データ不足")
    # 次の四半期は、累計は出て、3か月分は出ない。
    p_next = getSales(p_quarters[6])
    assert p_next.cumulative.value == 603
    assert p_next.threeMonths.status == "データ不足"
    assert "2026年3月期 第2四半期" in p_next.threeMonths.reason
    assert getSales(p_quarters[7]).threeMonths.value == 401


def test_006_SPEC_20_newest_correction_is_used():
    p_rows = [
        buildQuarter(2026, 1, 150, x_days=20),
        buildQuarter(2026, 1, 100),
    ]

    [p_quarter] = earnings.buildQuarters(p_rows)

    assert getSales(p_quarter).cumulative.value == 150
    assert p_quarter.discDate == date(2025, 6, 30) + DELAY + timedelta(days=20)


@pytest.mark.parametrize("x_docType", [IFRS, "FinancialStatements_NonConsolidated_JP"])
def test_006_SPEC_20_different_basis_is_not_subtracted(x_docType):
    p_rows = [
        buildQuarter(2025, 2, 300),
        buildQuarter(2026, 1, 100),
        buildQuarter(2026, 2, 300, x_docType),
    ]

    p_last = getSales(earnings.buildQuarters(p_rows)[-1])

    assert p_last.cumulative.value == 300
    for figure in (p_last.threeMonths, p_last.difference):
        assert figure.status == "データ不足"
        assert "会計基準か連結・単体が違う" in figure.reason


def test_006_SPEC_20_ordinary_income_is_not_applicable_under_ifrs():
    p_rows = [
        buildQuarter(2026, quarter, quarter * 100, IFRS, OdP="") for quarter in (1, 2)
    ]

    p_last = earnings.buildQuarters(p_rows)[-1]

    p_ordinary = p_last.items[2]
    assert p_ordinary.label == "経常利益"
    for figure in (p_ordinary.cumulative, p_ordinary.threeMonths):
        assert figure.status == "該当なし"
    assert p_last.items[1].threeMonths.value == 10


def test_006_SPEC_20_empty_value_of_japanese_standard_is_missing():
    [p_quarter] = earnings.buildQuarters([buildQuarter(2026, 1, 100, OdP="")])

    assert p_quarter.items[2].cumulative.status == "データ不足"


def test_006_SPEC_20_revisions_are_not_quarters():
    p_fyEnd = date(2026, 3, 31)
    p_rows = [
        buildQuarter(2026, 1, 100),
        buildRow(date(2026, 1, 20), FORECAST_REVISION, "FY", p_fyEnd, FSales=999),
        buildRow(date(2026, 1, 21), "DividendForecastRevision", "FY", p_fyEnd),
    ]

    p_quarters = earnings.buildQuarters(p_rows)

    assert [each.label for each in p_quarters] == ["2026年3月期 第1四半期"]
    assert earnings.buildQuarters([]) == ()


def test_006_SPEC_20_leap_day_fiscal_year_is_one_year_apart():
    p_rows = [
        buildRow(date(2024, 4, 10), f"FY{JAPAN}", "FY", date(2024, 2, 29), Sales=100),
        buildRow(date(2025, 4, 10), f"FY{JAPAN}", "FY", date(2025, 2, 28), Sales=130),
    ]

    p_quarters = earnings.buildQuarters(p_rows)

    assert [p_quarters[0].label, p_quarters[-1].label] == [
        "2024年2月期 第4四半期",
        "2025年2月期 第4四半期",
    ]
    assert len(p_quarters) == 5


# 予想


FY = date(2027, 3, 31)


def buildForecast(x_date, x_operating, x_docType=f"1Q{JAPAN}", x_type="1Q", x_fyEnd=FY):
    p_values = {"FSales": 4000, "FOP": x_operating, "FOdP": 820, "FNP": 560}
    if x_operating == "":
        p_values = {}
    return buildRow(x_date, x_docType, x_type, x_fyEnd, **p_values)


def test_006_AC_26_01_raised_forecast_shows_the_date_and_both_values():
    p_rows = [
        buildForecast(date(2026, 8, 7), 800),
        buildForecast(date(2026, 10, 30), 900, FORECAST_REVISION, "FY"),
    ]

    [p_year] = earnings.buildForecasts(p_rows, TODAY)

    assert p_year.label == "2027年3月期"
    p_first, p_second = p_year.entries
    assert not any(item.isChanged for item in p_first.items)
    assert p_second.discDate == date(2026, 10, 30)
    assert p_second.kind == "業績予想の修正"
    p_sales, p_operating, *_ = p_second.items
    assert not p_sales.isChanged
    assert p_operating.isChanged
    assert (p_operating.before, p_operating.value) == (800, 900)
    assert p_operating.difference == Decimal(100)


@pytest.mark.parametrize("x_hasStatement", [True, False])
def test_006_AC_26_02_company_without_a_forecast(x_hasStatement):
    p_rows = [buildForecast(date(2026, 8, 7), "")] if x_hasStatement else []

    assert earnings.buildForecasts(p_rows, TODAY) == ()


def test_006_SPEC_21_withdrawn_forecast_is_a_change():
    p_rows = [
        buildForecast(date(2026, 8, 7), 800),
        buildForecast(date(2026, 10, 30), "", FORECAST_REVISION, "FY"),
    ]

    [p_year] = earnings.buildForecasts(p_rows, TODAY)

    p_operating = p_year.entries[-1].items[1]
    assert p_operating.isChanged
    assert (p_operating.before, p_operating.value) == (800, None)
    assert p_operating.difference is None


def test_006_SPEC_21_dividend_revision_is_not_a_withdrawal():
    p_rows = [
        buildForecast(date(2026, 8, 7), 800),
        buildForecast(date(2026, 9, 1), "", "DividendForecastRevision", "FY"),
    ]

    [p_year] = earnings.buildForecasts(p_rows, TODAY)

    assert len(p_year.entries) == 1


def test_006_SPEC_21_full_year_results_carry_the_next_forecast():
    p_results = buildRow(
        date(2026, 5, 10),
        f"FY{JAPAN}",
        "FY",
        date(2026, 3, 31),
        NxtFYEn="2027-03-31",
        NxFSales=3900,
        NxFOP=700,
        NxFOdP=700,
        NxFNp=500,
    )
    p_rows = [buildForecast(date(2026, 8, 7), 800), p_results]

    [p_year] = earnings.buildForecasts(p_rows, TODAY)

    assert [each.items[1].value for each in p_year.entries] == [700, 800]
    assert p_year.entries[1].items[1].before == 700


def test_006_SPEC_21_only_the_latest_three_years_are_shown():
    p_fyEnd = date(2024, 3, 31)
    p_rows = [
        buildForecast(date(2023, 12, 24), 700, x_fyEnd=p_fyEnd),
        buildForecast(date(2023, 12, 25), 800, x_fyEnd=p_fyEnd),
        buildForecast(date(2026, 8, 7), 800),
    ]

    p_years = earnings.buildForecasts(p_rows, TODAY)

    assert [each.label for each in p_years] == ["2024年3月期", "2027年3月期"]
    [p_entry] = p_years[0].entries
    # 期間より前の予想は出さないが、変わったかどうかは比べる。
    assert (p_entry.discDate, p_entry.items[1].before) == (date(2023, 12, 25), 700)


HALF_LABEL = "2027年3月期 第2四半期累計（半期）"


def buildHalf(x_date, x_operating, x_docType=f"1Q{JAPAN}", x_type="1Q", **x_values):
    p_values = {"FSales2Q": 1900, "FOP2Q": x_operating, "FOdP2Q": 410, "FNP2Q": 280}
    return buildRow(x_date, x_docType, x_type, FY, **(p_values | x_values))


def test_006_AC_26_03_half_year_forecast_is_shown_without_a_full_year_forecast():
    p_results = buildRow(
        date(2026, 4, 30),
        f"FY{JAPAN}",
        "FY",
        date(2026, 3, 31),
        NxtFYEn="2027-03-31",
        NxFSales2Q=1800,
        NxFOP2Q=380,
        NxFOdP2Q=400,
        NxFNp2Q=270,
    )
    p_rows = [p_results, buildHalf(date(2026, 7, 30), 390)]

    [p_half] = earnings.buildForecasts(p_rows, TODAY)

    assert p_half.label == HALF_LABEL
    p_first, p_second = p_half.entries
    assert p_first.discDate == date(2026, 4, 30)
    assert [item.value for item in p_first.items] == [1800, 380, 400, 270]
    assert p_second.discDate == date(2026, 7, 30)
    assert [item.value for item in p_second.items] == [1900, 390, 410, 280]
    p_operating = p_second.items[1]
    assert (p_operating.before, p_operating.difference) == (380, 10)


def test_006_AC_26_04_half_year_results_are_not_a_withdrawal():
    p_full = {"FSales": 4000, "FOP": 800, "FOdP": 820, "FNP": 560}
    p_rows = [
        buildHalf(date(2026, 7, 30), 390, **p_full),
        buildHalf(date(2026, 10, 10), 400, FORECAST_REVISION, "FY", **p_full),
        buildRow(date(2026, 10, 30), f"2Q{JAPAN}", "2Q", FY, **p_full),
        # 半期が終わった後の修正は、半期の欄が空になる。
        buildRow(date(2026, 12, 1), FORECAST_REVISION, "FY", FY, **p_full),
    ]

    p_year, p_half = earnings.buildForecasts(p_rows, TODAY)

    assert (p_year.label, len(p_year.entries)) == ("2027年3月期", 4)
    assert p_half.label == HALF_LABEL
    assert [each.discDate for each in p_half.entries] == [
        date(2026, 7, 30),
        date(2026, 10, 10),
    ]


def test_006_SPEC_21_withdrawn_half_year_forecast_is_a_change():
    p_empty = dict.fromkeys(("FSales2Q", "FOdP2Q", "FNP2Q"), "")
    p_rows = [
        buildHalf(date(2026, 7, 30), 390),
        buildHalf(date(2026, 9, 1), "", FORECAST_REVISION, "FY", **p_empty),
    ]

    [p_half] = earnings.buildForecasts(p_rows, TODAY)

    assert all(item.isChanged for item in p_half.entries[-1].items)
