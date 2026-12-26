"""004: 保存データから取る値と、その値の状態を引き継ぐ計算。"""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, Decimal, getcontext

import pytest

from assethub import db
from assethub.clock import JST
from assethub.data import derive, extract, item_result, store
from assethub.data.items import ITEMS
from assethub.evaluate import figures, rules, saved, shares
from tests import evaluate_builders as builders

PERIOD_END = date(2026, 3, 31)
CODE = "99990"


def makeValue(x_value, x_notes=()):
    return figures.Figure(Decimal(x_value), figures.HAS_VALUE, notes=x_notes)


def makeGap(x_label, x_status, x_reason):
    return figures.Gap(x_label, 2025, PERIOD_END, x_status, x_reason)


def makeNoValue(x_status, x_reason, x_gaps=(), x_notes=()):
    return figures.Figure(None, x_status, x_reason, gaps=x_gaps, notes=x_notes)


def addAll(*x_values):
    return sum(x_values)


def test_004_AC_07_01_missing_research_cost_stays_missing_with_its_name():
    p_gap = makeGap("研究開発費", figures.MISSING, "記載がない")
    p_research = makeNoValue(figures.MISSING, "記載がない", x_gaps=(p_gap,))

    p_result = figures.ratio(p_research, makeValue("1000"), 2025)

    assert p_result.value is None
    assert p_result.status == "データ不足"
    assert p_result.reason == "記載がない"
    assert [gap.label for gap in p_result.gaps] == ["研究開発費"]
    assert p_result.gaps[0].year == 2025
    assert p_result.gaps[0].period_end == PERIOD_END


def test_004_SPEC_07_status_words_are_shared_with_saved_data():
    assert figures.HAS_VALUE == item_result.HAS_VALUE
    assert figures.MISSING == item_result.MISSING
    assert figures.NEEDS_REVIEW == item_result.NEEDS_REVIEW
    assert figures.UNDECIDED == rules.UNDECIDED
    assert figures.UNCOMPUTABLE == "計算できない"
    assert figures.EXCLUDED == "対象外"
    assert figures.NOT_JUDGED == "判定なし"
    assert figures.UNREADABLE_RULE == "ルールを読み取れない"


def test_004_SPEC_07_units_are_all_different():
    p_units = [
        figures.YEN,
        figures.PERCENT,
        figures.TIMES,
        figures.YEARS,
        figures.COUNT,
        figures.SHARES,
        figures.PRICE,
        figures.VALUE_PER_SHARE,
        figures.FLAG,
    ]

    assert len(set(p_units)) == len(p_units)


def test_004_SPEC_07_combine_calculates_when_all_inputs_have_values():
    p_result = figures.combine(addAll, makeValue("0"), makeValue("5"))

    assert p_result.value == Decimal(5)
    assert p_result.status == figures.HAS_VALUE
    assert p_result.reason is None
    assert p_result.gaps == ()


def test_004_SPEC_07_combine_takes_strongest_status_and_its_first_reason():
    p_uncomputable = makeNoValue(figures.UNCOMPUTABLE, "分母が0以下")
    p_review = makeNoValue(figures.NEEDS_REVIEW, "確認の理由")
    p_missing = makeNoValue(figures.MISSING, "最初の不足")
    p_other = makeNoValue(figures.MISSING, "次の不足")

    p_all = figures.combine(addAll, p_uncomputable, p_review, p_missing, p_other)
    p_noMissing = figures.combine(addAll, p_uncomputable, makeValue("1"), p_review)
    p_onlyUncomputable = figures.combine(addAll, makeValue("1"), p_uncomputable)

    assert (p_all.status, p_all.reason) == (figures.MISSING, "最初の不足")
    assert (p_noMissing.status, p_noMissing.reason) == (
        figures.NEEDS_REVIEW,
        "確認の理由",
    )
    assert p_onlyUncomputable.status == figures.UNCOMPUTABLE
    assert p_onlyUncomputable.value is None


def test_004_SPEC_07_combine_joins_gaps_and_notes_once_but_not_sources():
    p_first = makeGap("売上高", figures.MISSING, "記載がない")
    p_second = makeGap("仕掛品", figures.NEEDS_REVIEW, "確認の理由")
    p_source = figures.RowSource(
        "社債", "社債の行", Decimal(10), "S100TEST", "EDINET", "2026-12-25"
    )
    p_left = figures.Figure(
        Decimal(1),
        figures.HAS_VALUE,
        notes=("棚卸資産の行を使った",),
        sources=(p_source,),
    )
    p_right = makeValue("2", ("棚卸資産の行を使った", "3年の値"))
    p_noValue = makeNoValue(figures.MISSING, "記載がない", x_gaps=(p_first, p_second))

    p_sum = figures.combine(addAll, p_left, p_right)
    p_blocked = figures.combine(addAll, p_noValue, p_left, p_noValue)

    assert p_sum.notes == ("棚卸資産の行を使った", "3年の値")
    assert p_sum.sources == ()
    assert p_blocked.gaps == (p_first, p_second)
    assert p_blocked.notes == ("棚卸資産の行を使った",)
    assert p_blocked.sources == ()


def test_004_SPEC_10_ratio_is_uncomputable_when_denominator_is_not_positive():
    p_top = makeValue("10", ("8年で計算",))

    p_zero = figures.ratio(p_top, makeValue("0"), 2025)
    p_negative = figures.ratio(p_top, makeValue("-1"))

    assert p_zero.value is None
    assert p_zero.status == figures.UNCOMPUTABLE
    assert p_zero.reason == "2025年度は分母が0以下"
    assert p_zero.notes == ("8年で計算",)
    assert p_negative.reason == "分母が0以下"


def test_004_SPEC_10_ratio_divides_and_keeps_missing_before_zero_denominator():
    p_missing = makeNoValue(figures.MISSING, "記載がない")

    p_quotient = figures.ratio(makeValue("1"), makeValue("4"), 2025)
    p_result = figures.ratio(p_missing, makeValue("0"), 2025)

    assert p_quotient.value == Decimal("0.25")
    assert (p_result.status, p_result.reason) == (figures.MISSING, "記載がない")


def test_004_SPEC_20_exact_context_has_34_digits_and_rounds_half_even():
    p_before = getcontext().prec

    with figures.exactContext():
        p_third = Decimal(1) / Decimal(3)
        p_evenDown = +Decimal("1." + "0" * 32 + "25")
        p_evenUp = +Decimal("1." + "0" * 32 + "35")
        assert getcontext().rounding == ROUND_HALF_EVEN

    assert p_third == Decimal("0." + "3" * 34)
    assert p_evenDown == Decimal("1." + "0" * 32 + "2")
    assert p_evenUp == Decimal("1." + "0" * 32 + "4")
    assert getcontext().prec == p_before


def test_004_SPEC_08_average_of_figures():
    p_result = figures.average([makeValue("1"), makeValue("2"), makeValue("6")])

    assert p_result.value == Decimal(3)
    assert p_result.status == figures.HAS_VALUE


def test_004_SPEC_08_average_with_a_missing_year_is_missing():
    p_zero = figures.ratio(makeValue("1"), makeValue("0"), 2024)
    p_missing = makeNoValue(figures.MISSING, "記載がない")

    p_uncomputable = figures.average([makeValue("1"), p_zero])
    p_result = figures.average([p_zero, p_missing])

    assert p_uncomputable.status == figures.UNCOMPUTABLE
    assert p_uncomputable.reason == "2024年度は分母が0以下"
    assert p_result.status == figures.MISSING


def test_004_SPEC_08_median_of_odd_and_even_counts():
    p_odd = [Decimal(9), Decimal(1), Decimal(4)]
    p_even = [Decimal(9), Decimal(1), Decimal(4), Decimal(2)]

    assert figures.median(p_odd) == Decimal(4)
    assert figures.median(p_even) == Decimal(3)


def test_004_SPEC_08_annual_growth_uses_the_first_and_last_three_year_averages():
    # 最初の3年の平均は100、後の3年の平均は200。中央の年度は2017と2024で n=7。
    p_values = [90, 100, 110, 500, 500, 500, 500, 190, 200, 210]
    p_series = {2016 + index: Decimal(value) for index, value in enumerate(p_values)}

    with figures.exactContext():
        p_result = figures.annualGrowth(p_series, 3)
        p_expected = Decimal(2) ** (Decimal(1) / Decimal(7)) - 1

    assert p_result.status == figures.HAS_VALUE
    assert p_result.value == p_expected


def test_004_SPEC_08_annual_growth_takes_n_from_the_middle_years():
    # 値のある年度だけを渡す。中央の年度は2018と2024で n=6。
    p_years = [2025, 2017, 2024, 2018, 2023, 2019]
    p_series = {year: Decimal(2 if year > 2020 else 1) for year in p_years}

    with figures.exactContext():
        p_result = figures.annualGrowth(p_series, 3)
        p_expected = Decimal(2) ** (Decimal(1) / Decimal(6)) - 1

    assert p_result.value == p_expected


def test_004_SPEC_10_annual_growth_is_uncomputable_when_an_average_is_not_positive():
    p_lossFirst = {2020: Decimal(-3), 2021: Decimal(1), 2022: Decimal(2)}
    p_gainLast = {2023: Decimal(5), 2024: Decimal(5), 2025: Decimal(5)}
    p_lossLast = {2023: Decimal(-5), 2024: Decimal(-5), 2025: Decimal(-5)}
    p_gainFirst = {2020: Decimal(5), 2021: Decimal(5), 2022: Decimal(5)}

    for series in (p_lossFirst | p_gainLast, p_gainFirst | p_lossLast):
        p_result = figures.annualGrowth(series, 3)

        assert p_result.value is None
        assert p_result.status == figures.UNCOMPUTABLE
        assert p_result.reason == "3年の平均が0以下"


def test_004_SPEC_08_annual_growth_is_missing_when_middle_years_do_not_differ():
    p_three = {2023: Decimal(1), 2024: Decimal(2), 2025: Decimal(3)}

    for series in ({}, {2025: Decimal(1)}, p_three):
        p_result = figures.annualGrowth(series, 3)

        assert p_result.value is None
        assert p_result.status == figures.MISSING
        assert p_result.reason == "中央の年度の差が0以下"


def test_004_SPEC_08_series_holds_points_by_year():
    p_point = (2025, makeValue("1"))

    p_series = figures.Series("粗利率", figures.PERCENT, (p_point,))
    p_unreadable = figures.Series("粗利率", figures.PERCENT, (), "読み取れない")

    assert p_series.points == (p_point,)
    assert p_series.problem is None
    assert p_unreadable.problem == "読み取れない"


# ここから保存データの読み取り（004-T-04）。


def saveListedCompany(x_dataDir, x_years, x_prices=None):
    """架空の会社を1社保存する。x_years は {決算期末日: 項目の値}。"""
    p_prices = x_prices
    if p_prices is None:
        p_prices = [builders.buildPrice(date(2026, 12, 24))]
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE)
        builders.savePrices(p_conn, CODE, p_prices)
        for periodEnd, values in x_years.items():
            builders.saveYear(p_conn, CODE, periodEnd, values)


def loadSaved(x_dataDir, x_code=CODE):
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        return saved.loadCompany(p_conn, store.load_companies(p_conn), x_code)


def makeSavedResult(x_status, x_reason, x_value=None):
    p_docId = None if x_value is None else builders.buildDocId(CODE, PERIOD_END)
    return item_result.ItemResult(x_value, x_status, x_reason, doc_id=p_docId)


def test_004_SPEC_01_read_only_connection_reads_but_cannot_write(tmp_path):
    # URI で意味を持つ文字と日本語を含むフォルダでも開ける。
    p_dataDir = tmp_path / "データ #1 %20"
    saveListedCompany(p_dataDir, {})
    p_path = p_dataDir / "assethub.db"
    p_before = p_path.read_bytes()

    with closing(db.connectReadOnly(p_path)) as p_conn:
        p_codes = list(store.load_companies(p_conn))
        with pytest.raises(sqlite3.OperationalError):
            p_conn.execute("DELETE FROM company")

    assert p_codes == [CODE]
    assert p_path.read_bytes() == p_before


def test_004_SPEC_02_read_only_connection_does_not_create_a_missing_file(dataDir):
    with pytest.raises(sqlite3.Error):
        db.connectReadOnly(dataDir / "assethub.db")

    assert not dataDir.exists()


@pytest.mark.parametrize("x_content", [b"", b"not a database. " * 100])
def test_004_SPEC_02_read_only_connection_rejects_other_files(tmp_path, x_content):
    p_path = tmp_path / "assethub.db"
    p_path.write_bytes(x_content)

    with pytest.raises(sqlite3.Error):
        db.connectReadOnly(p_path)

    assert p_path.read_bytes() == x_content
    assert list(tmp_path.iterdir()) == [p_path]


def test_004_SPEC_02_read_only_connection_rejects_another_table_version(dataDir):
    with builders.openSavedDb(dataDir) as p_conn:
        p_conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")

    with pytest.raises(sqlite3.Error):
        db.connectReadOnly(dataDir / "assethub.db")


def test_004_SPEC_01_load_company_reads_the_saved_company(dataDir):
    p_prices = [
        builders.buildPrice(date(2026, 12, 24), None),
        builders.buildPrice(date(2026, 12, 23), "1234.5"),
        builders.buildPrice(date(2026, 12, 22), "1200"),
    ]
    p_years = {date(2025, 3, 31): {}, date(2026, 3, 31): {}}
    saveListedCompany(dataDir, p_years, p_prices)

    p_company = loadSaved(dataDir)

    assert p_company.company.name == "架空商事"
    assert p_company.company.sector33 == "卸売業"
    assert sorted(p_company.years) == [2024, 2025]
    assert p_company.years[2025].rows.period_end == date(2026, 3, 31)
    assert p_company.latestYear == 2025
    assert p_company.latestPeriodEnd == date(2026, 3, 31)
    assert [price.trade_date.day for price in p_company.prices] == [22, 23, 24]
    assert p_company.latestPrice.trade_date == date(2026, 12, 23)
    assert p_company.latestPrice.close == Decimal("1234.5")


@pytest.mark.parametrize(
    ("x_periodEnd", "x_year"),
    [
        (date(2026, 3, 31), 2025),
        (date(2026, 4, 30), 2026),
        (date(2025, 12, 31), 2025),
        (date(2026, 1, 31), 2025),
    ],
)
def test_004_SPEC_06_year_is_the_year_three_months_before_the_period_end(
    dataDir, x_periodEnd, x_year
):
    saveListedCompany(dataDir, {x_periodEnd: {}})

    assert list(loadSaved(dataDir).years) == [x_year]


def test_004_SPEC_06_same_year_uses_the_later_period_end(dataDir):
    p_years = {
        date(2025, 12, 31): {"net_sales": 100},
        date(2026, 3, 31): {"net_sales": 200},
    }
    saveListedCompany(dataDir, p_years)

    p_company = loadSaved(dataDir)

    assert list(p_company.years) == [2025]
    assert p_company.latestPeriodEnd == date(2026, 3, 31)
    assert p_company.item(2025, "net_sales").value == Decimal(200)


@pytest.mark.parametrize(
    ("x_hasYear", "x_closes", "x_reasons"),
    [
        (False, ["1000"], ("保存した財務がない",)),
        (True, [], ("保存した株価がない",)),
        (True, [None], ("保存した株価がない",)),
        (False, [], ("保存した財務がない", "保存した株価がない")),
    ],
)
def test_004_SPEC_02_company_without_saved_data_fails_with_reasons(
    dataDir, x_hasYear, x_closes, x_reasons
):
    p_prices = [builders.buildPrice(date(2026, 12, 24), close) for close in x_closes]
    saveListedCompany(dataDir, {PERIOD_END: {}} if x_hasYear else {}, p_prices)

    with pytest.raises(saved.CompanyFailure) as p_failure:
        loadSaved(dataDir)

    assert p_failure.value.reasons == x_reasons


def test_004_SPEC_02_company_not_in_the_list_fails(dataDir):
    saveListedCompany(dataDir, {PERIOD_END: {}})

    with pytest.raises(saved.CompanyFailure) as p_failure:
        loadSaved(dataDir, "11110")

    assert p_failure.value.reasons == ("一覧にない",)


def test_004_SPEC_06_item_returns_numbers_as_decimal_and_flags_as_text(dataDir):
    p_values = {
        "net_sales": 1_000_000,
        "goodwill": 0,
        "eps": Decimal("12.34"),
        "shares_issued": 500,
        "has_preferred_shares": "あり",
        "has_subordinated_bonds": "なし",
    }
    saveListedCompany(dataDir, {PERIOD_END: p_values})
    p_company = loadSaved(dataDir)

    for name, value in p_values.items():
        p_figure = p_company.item(2025, name)

        assert p_figure.status == figures.HAS_VALUE
        assert p_figure.value == value
        assert type(p_figure.value) is (str if isinstance(value, str) else Decimal)
        assert p_figure.gaps == ()


@pytest.mark.parametrize(
    "x_item", ["capex", "dividends_paid", "share_buybacks", "interest_expense"]
)
@pytest.mark.parametrize("x_saved", [-300, 300])
def test_004_SPEC_06_spending_items_are_absolute_values(dataDir, x_item, x_saved):
    saveListedCompany(dataDir, {PERIOD_END: {x_item: x_saved}})

    assert loadSaved(dataDir).item(2025, x_item).value == Decimal(300)


def test_004_SPEC_06_investing_cash_flow_keeps_its_sign(dataDir):
    saveListedCompany(dataDir, {PERIOD_END: {"investing_cf": -300}})

    assert loadSaved(dataDir).item(2025, "investing_cf").value == Decimal(-300)


@pytest.mark.parametrize(
    ("x_status", "x_reason", "x_savedValue"),
    [
        (item_result.MISSING, "書類に記載がない", None),
        (item_result.NEEDS_REVIEW, "確認の理由", None),
        (item_result.NEEDS_REVIEW, "確認の理由", 100),
    ],
)
def test_004_SPEC_07_item_without_value_keeps_status_reason_and_gap(
    dataDir, x_status, x_reason, x_savedValue
):
    p_result = makeSavedResult(x_status, x_reason, x_savedValue)
    saveListedCompany(dataDir, {PERIOD_END: {"rd_expenses": p_result}})

    p_figure = loadSaved(dataDir).item(2025, "rd_expenses")

    assert p_figure.value is None
    assert (p_figure.status, p_figure.reason) == (x_status, x_reason)
    assert p_figure.gaps == (
        figures.Gap("研究開発費", 2025, PERIOD_END, x_status, x_reason),
    )


def test_004_SPEC_06_item_of_a_year_that_is_not_saved_is_missing(dataDir):
    saveListedCompany(dataDir, {PERIOD_END: {"net_sales": 100}})

    p_figure = loadSaved(dataDir).item(2024, "net_sales")

    assert p_figure.value is None
    assert p_figure.status == figures.MISSING
    assert p_figure.reason == "この年度の保存がない"
    assert p_figure.gaps == (
        figures.Gap("売上高", 2024, None, figures.MISSING, "この年度の保存がない"),
    )


def test_004_AC_07_02_sales_that_need_review_make_the_calculation_need_review(dataDir):
    p_sales = makeSavedResult(item_result.NEEDS_REVIEW, "確認の理由", 1000)
    p_values = {"net_sales": p_sales, "gross_profit": 400}
    saveListedCompany(dataDir, {PERIOD_END: p_values})
    p_company = loadSaved(dataDir)

    p_margin = figures.ratio(
        p_company.item(2025, "gross_profit"), p_company.item(2025, "net_sales"), 2025
    )

    assert p_margin.value is None
    assert p_margin.status == "要確認"
    assert p_margin.reason == "確認の理由"
    assert [(gap.label, gap.year) for gap in p_margin.gaps] == [("売上高", 2025)]


def test_004_SPEC_06_origin_is_taken_from_the_row_of_the_document(dataDir):
    p_correctedAt = datetime(2026, 9, 1, 12, 0, tzinfo=JST)
    p_row = builders.buildLine("Correction", 1, "S100CORR", p_correctedAt)
    with builders.openSavedDb(dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE)
        builders.savePrices(p_conn, CODE, [builders.buildPrice(date(2026, 12, 24))])
        builders.saveYear(p_conn, CODE, PERIOD_END, {}, [p_row])
    p_company = loadSaved(dataDir)

    assert p_company.origin(2025, "S100CORR") == ("EDINET", p_correctedAt)
    # 行のない書類は、年度の取得元と取得日時。
    assert p_company.origin(2025, "S100NONE") == ("EDINET", builders.NOW)
    assert p_company.origin(2025, None) == ("EDINET", builders.NOW)


# ここから有利子負債（004-T-05）。

DOC_ID = builders.buildDocId(CODE, PERIOD_END)
OKU = 100_000_000
# 9433 と 7202 の形の、まとめた行に含まれる項目。
CURRENT_MERGED = (
    "bonds",
    "short_term_borrowings",
    "current_portion_of_long_term_borrowings",
)
NONCURRENT_MERGED = ("bonds", "long_term_borrowings")
CURRENT_CONCEPT = "jpigp_cor:BondsAndBorrowingsCLIFRS"
NONCURRENT_CONCEPT = "jpigp_cor:BondsAndBorrowingsNCLIFRS"
CURRENT_LEASE = "jpigp_cor:LeaseLiabilitiesCLIFRS"
NONCURRENT_LEASE = "jpigp_cor:LeaseLiabilitiesNCLIFRS"
# まとめた行がない年度の、足す6項目。
DEBT_VALUES = {
    "short_term_borrowings": 1,
    "commercial_papers": 2,
    "current_portion_of_long_term_borrowings": 4,
    "long_term_borrowings": 8,
    "bonds": 16,
    "lease_obligations": 32,
}


def makeItem(x_value, x_rowName=None):
    return item_result.ItemResult(
        x_value, item_result.HAS_VALUE, row_name=x_rowName, doc_id=DOC_ID
    )


def makeReview():
    return item_result.ItemResult(None, item_result.NEEDS_REVIEW, "確認の理由")


def makeRow(x_concept, x_amount, x_rowName, x_merged=(), **x_overrides):
    return builders.buildLine(
        x_concept,
        x_amount,
        DOC_ID,
        row_name=x_rowName,
        merged_items=x_merged,
        **x_overrides,
    )


def makeMergedRows(x_current=200 * OKU, x_noncurrent=300 * OKU):
    return [
        makeRow(CURRENT_CONCEPT, x_current, "流動の社債及び借入金", CURRENT_MERGED),
        makeRow(
            NONCURRENT_CONCEPT,
            x_noncurrent,
            "固定の社債及び借入金",
            NONCURRENT_MERGED,
        ),
    ]


def makeLeaseRows(x_current=10 * OKU, x_noncurrent=20 * OKU):
    return [
        makeRow(CURRENT_LEASE, x_current, "流動のリース負債"),
        makeRow(NONCURRENT_LEASE, x_noncurrent, "固定のリース負債"),
    ]


def loadYear(x_dataDir, x_values, x_rows=(), x_standard="日本基準"):
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE)
        builders.savePrices(p_conn, CODE, [builders.buildPrice(date(2026, 12, 24))])
        builders.saveYear(p_conn, CODE, PERIOD_END, x_values, x_rows, x_standard)
    return loadSaved(x_dataDir)


def makeBondRow(x_amount=16):
    """固定負債の社債の行。保存した社債の値は、貸借対照表の行から作られる。"""
    return makeRow("jppfs_cor:BondsPayable", x_amount, "固定の社債")


def listSources(x_figure):
    return [
        (source.item, source.row_name, source.amount, source.doc_id)
        for source in x_figure.sources
    ]


def test_004_AC_25_01_merged_lines_and_lease_rows_make_the_total(dataDir):
    p_rows = makeMergedRows() + makeLeaseRows()
    p_company = loadYear(dataDir, {}, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, 530 * OKU)
    assert listSources(p_total) == [
        ("まとめた行", "流動の社債及び借入金", 200 * OKU, DOC_ID),
        ("まとめた行", "固定の社債及び借入金", 300 * OKU, DOC_ID),
        ("リース負債の行", "流動のリース負債", 10 * OKU, DOC_ID),
        ("リース負債の行", "固定のリース負債", 20 * OKU, DOC_ID),
    ]
    assert p_total.gaps == ()
    assert {source.source for source in p_total.sources} == {"EDINET"}
    assert {source.fetched_at for source in p_total.sources} == {builders.NOW}
    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, 320 * OKU)
    assert listSources(p_long) == [
        ("まとめた行", "固定の社債及び借入金", 300 * OKU, DOC_ID),
        ("1年超のリース", "固定のリース負債", 20 * OKU, DOC_ID),
    ]


def test_004_SPEC_11_without_merged_lines_the_six_items_are_added(dataDir):
    p_values = {
        name: makeItem(value, f"{name}の行") for name, value in DEBT_VALUES.items()
    }
    p_lease = makeRow("jppfs_cor:LeaseObligationsNCL", 20, "固定のリース債務")
    p_company = loadYear(dataDir, p_values, [p_lease, makeBondRow()])

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert p_total.value == Decimal(63)
    assert listSources(p_total) == [
        (ITEMS[name].label, f"{name}の行", value, DOC_ID)
        for name, value in DEBT_VALUES.items()
    ]
    assert p_long.value == Decimal(8 + 16 + 20)
    assert listSources(p_long) == [
        (ITEMS["long_term_borrowings"].label, "long_term_borrowingsの行", 8, DOC_ID),
        ("社債の行", "固定の社債", 16, DOC_ID),
        ("1年超のリース", "固定のリース債務", 20, DOC_ID),
    ]


@pytest.mark.parametrize("x_name", list(DEBT_VALUES))
@pytest.mark.parametrize(
    ("x_result", "x_status"),
    [(item_result.notWritten(), "データ不足"), (makeReview(), "要確認")],
)
def test_004_SPEC_11_without_merged_lines_every_item_needs_a_value(
    dataDir, x_name, x_result, x_status
):
    p_company = loadYear(dataDir, DEBT_VALUES | {x_name: x_result})

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.value, p_total.status) == (None, x_status)
    assert [gap.label for gap in p_total.gaps] == [ITEMS[x_name].label]
    assert p_total.sources == ()


def test_004_SPEC_11_merged_year_adds_only_items_outside_the_merged_lines(dataDir):
    # まとめた行に含まれる項目の値は足さない。含まれないコマーシャル・ペーパーは足す。
    p_values = {
        "short_term_borrowings": 1_000,
        "long_term_borrowings": makeReview(),
        "commercial_papers": makeItem(7, "CPの行"),
    }
    p_rows = makeMergedRows(200, 300) + makeLeaseRows(10, 20)
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert p_total.value == Decimal(537)
    assert (ITEMS["commercial_papers"].label, "CPの行", 7, DOC_ID) in listSources(
        p_total
    )


def test_004_SPEC_11_item_outside_merged_lines_that_needs_review_blocks(dataDir):
    p_values = {"commercial_papers": makeReview()}
    p_rows = makeMergedRows() + makeLeaseRows()
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.status, p_total.reason) == ("要確認", "確認の理由")


def test_004_SPEC_26_only_a_current_merged_line_adds_the_long_term_items(dataDir):
    # 5016 の形。まとめた行は流動だけ。
    p_values = {"long_term_borrowings": 300}
    p_rows = [makeMergedRows(200)[0], *makeLeaseRows(10, 20)]
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(530)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(320)


def test_004_SPEC_11_merged_year_without_lease_rows_uses_the_saved_lease(dataDir):
    p_values = {"lease_obligations": makeItem(30, "注記のリース")}
    p_company = loadYear(dataDir, p_values, makeMergedRows(200, 300), "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert p_total.value == Decimal(530)
    assert listSources(p_total)[-1] == (
        ITEMS["lease_obligations"].label,
        "注記のリース",
        30,
        DOC_ID,
    )


def test_004_SPEC_11_merged_year_without_any_lease_is_missing(dataDir):
    p_company = loadYear(dataDir, {}, makeMergedRows(), "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.value, p_total.status) == (None, "データ不足")
    assert [gap.label for gap in p_total.gaps] == ["リース債務"]


def test_004_SPEC_11_merged_lines_with_lease_do_not_add_lease_again(dataDir):
    p_rows = [
        makeRow(CURRENT_CONCEPT, 200, "流動", (*CURRENT_MERGED, "lease_obligations")),
        makeRow(
            NONCURRENT_CONCEPT,
            300,
            "固定",
            (*NONCURRENT_MERGED, "lease_obligations"),
        ),
        *makeLeaseRows(10, 20),
    ]
    p_company = loadYear(dataDir, {"lease_obligations": 30}, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(500)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(300)


@pytest.mark.parametrize(
    ("x_current", "x_noncurrent", "x_total", "x_long", "x_leaseRow"),
    [
        # 流動のまとめた行だけがリースを含む。固定のリース負債の行を足す。
        (
            (*CURRENT_MERGED, "lease_obligations"),
            NONCURRENT_MERGED,
            200 + 300 + 20,
            300 + 20,
            "固定のリース負債",
        ),
        # 固定のまとめた行だけがリースを含む。流動のリース負債の行を足す。
        (
            CURRENT_MERGED,
            (*NONCURRENT_MERGED, "lease_obligations"),
            200 + 300 + 10,
            300,
            "流動のリース負債",
        ),
    ],
)
def test_004_AC_25_01_lease_row_of_the_side_without_lease_is_added(
    dataDir, x_current, x_noncurrent, x_total, x_long, x_leaseRow
):
    p_rows = [
        makeRow(CURRENT_CONCEPT, 200, "流動", x_current),
        makeRow(NONCURRENT_CONCEPT, 300, "固定", x_noncurrent),
        *makeLeaseRows(10, 20),
    ]
    p_company = loadYear(dataDir, {"lease_obligations": 30}, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert p_total.value == Decimal(x_total)
    assert [source.row_name for source in p_total.sources] == [
        "流動",
        "固定",
        x_leaseRow,
    ]
    assert saved.longTermDebt(p_company, 2025).value == Decimal(x_long)


JAPANESE_LEASES = ("jppfs_cor:LeaseObligationsCL", "jppfs_cor:LeaseObligationsNCL")


@pytest.mark.parametrize(
    ("x_standard", "x_concept", "x_leaseConcepts"),
    [
        ("IFRS", "jpigp_cor:BondsPayableNCLIFRS", (CURRENT_LEASE, NONCURRENT_LEASE)),
        ("日本基準", "jppfs_cor:BondsPayable", JAPANESE_LEASES),
        ("日本基準", "jppfs_cor:ConvertibleBonds", JAPANESE_LEASES),
    ],
)
@pytest.mark.parametrize(
    "x_savedBonds",
    # まとめた行に隠れて決まらない値と、固定の行と同じ金額の値。
    [item_result.notWritten(), makeItem(40, "社債の値")],
)
def test_004_AC_25_01_noncurrent_bond_row_is_added_once(
    dataDir, x_standard, x_concept, x_leaseConcepts, x_savedBonds
):
    # まとめた行は流動だけで社債を含む。固定負債の社債は別の行。
    p_values = {"long_term_borrowings": 300, "bonds": x_savedBonds}
    p_rows = [
        makeMergedRows(200)[0],
        makeRow(x_concept, 40, "固定の社債"),
        makeRow(x_leaseConcepts[0], 10, "流動のリース負債"),
        makeRow(x_leaseConcepts[1], 20, "固定のリース負債"),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, x_standard)

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert p_total.value == Decimal(200 + 300 + 40 + 10 + 20)
    assert p_long.value == Decimal(300 + 40 + 20)
    for figure in (p_total, p_long):
        assert [
            (item, amount)
            for item, rowName, amount, _ in listSources(figure)
            if rowName == "固定の社債"
        ] == [("社債の行", 40)]


def test_004_SPEC_11_noncurrent_bond_row_that_is_not_a_number_needs_review(dataDir):
    p_rows = [
        makeMergedRows()[0],
        makeRow("jpigp_cor:BondsPayableNCLIFRS", None, "固定の社債", written="※1"),
        *makeLeaseRows(),
    ]
    p_company = loadYear(dataDir, {"long_term_borrowings": 300}, p_rows, "IFRS")

    for figure in (
        saved.totalDebt(p_company, 2025),
        saved.longTermDebt(p_company, 2025),
    ):
        assert (figure.value, figure.status) == (None, "要確認")


def test_004_SPEC_11_bond_row_inside_a_noncurrent_merged_year_is_not_added(dataDir):
    # 固定のまとめた行がある年度は、社債の行を足さない（二重にしない）。
    p_rows = makeMergedRows(200, 300) + makeLeaseRows(10, 20)
    p_rows += [makeRow("jpigp_cor:BondsPayableNCLIFRS", 40, "固定の社債")]
    p_company = loadYear(dataDir, {"bonds": 40}, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(530)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(320)


def test_004_SPEC_11_bonds_outside_a_current_merged_line_are_added_once(dataDir):
    # 流動のまとめた行が社債を含まない年度は、保存した社債の値だけを足す。
    p_values = {"long_term_borrowings": 300, "bonds": 40}
    p_rows = [
        makeRow(
            "jpigp_cor:BorrowingsCLIFRS",
            200,
            "流動の借入金",
            ("short_term_borrowings", "current_portion_of_long_term_borrowings"),
        ),
        makeRow("jpigp_cor:BondsPayableNCLIFRS", 40, "固定の社債"),
        *makeLeaseRows(10, 20),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(570)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(360)


def test_004_SPEC_26_one_merged_line_for_both_terms_has_no_long_term(dataDir):
    p_all = (*CURRENT_MERGED, "long_term_borrowings")
    p_rows = [makeRow("CombinedDebt", 500, "社債及び借入金", p_all)]
    p_rows += makeLeaseRows(10, 20)
    p_company = loadYear(dataDir, {}, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert p_total.value == Decimal(530)
    assert (p_long.value, p_long.status) == (None, "データ不足")
    assert [(gap.label, gap.year) for gap in p_long.gaps] == [
        ("長期の有利子負債", 2025)
    ]
    assert p_long.sources == ()


def test_004_AC_34_03_long_term_lease_is_taken_from_the_schedule_rows(dataDir):
    p_values = DEBT_VALUES | {"lease_obligations": 990}
    p_rows = [
        makeRow("jppfs_cor:LeaseObligationsCL", 900, "流動のリース債務"),
        builders.buildScheduleLine(1, "1年以内に返済予定のリース債務", 900, DOC_ID),
        builders.buildScheduleLine(
            2, "リース債務(1年以内に返済予定のものを除く。)", 60, DOC_ID
        ),
        builders.buildScheduleLine(
            3, "リース負債（1年以内に返済予定のものを除く）", 30, DOC_ID
        ),
        makeBondRow(),
    ]
    p_company = loadYear(dataDir, p_values, p_rows)

    p_long = saved.longTermDebt(p_company, 2025)

    assert p_long.value == Decimal(8 + 16 + 90)
    assert listSources(p_long)[2:] == [
        ("1年超のリース", "リース債務(1年以内に返済予定のものを除く。)", 60, DOC_ID),
        ("1年超のリース", "リース負債（1年以内に返済予定のものを除く）", 30, DOC_ID),
    ]


def test_004_SPEC_26_balance_sheet_row_comes_before_the_schedule(dataDir):
    p_rows = [
        makeRow("jppfs_cor:LeaseObligationsNCL", 20, "固定のリース債務"),
        builders.buildScheduleLine(
            1, "リース債務(1年以内に返済予定のものを除く。)", 60, DOC_ID
        ),
        makeBondRow(),
    ]
    p_company = loadYear(dataDir, DEBT_VALUES, p_rows)

    assert saved.longTermDebt(p_company, 2025).value == Decimal(8 + 16 + 20)


def test_004_SPEC_26_zero_lease_makes_the_long_term_lease_zero(dataDir):
    p_values = DEBT_VALUES | {"lease_obligations": 0}
    p_company = loadYear(dataDir, p_values, [makeBondRow()])

    assert saved.longTermDebt(p_company, 2025).value == Decimal(24)


@pytest.mark.parametrize("x_lease", [32, item_result.notWritten(), makeReview()])
def test_004_SPEC_26_unconfirmed_long_term_lease_is_missing(dataDir, x_lease):
    p_values = DEBT_VALUES | {"lease_obligations": x_lease}
    p_company = loadYear(dataDir, p_values, [makeBondRow()])

    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_long.value, p_long.status) == (None, "データ不足")
    assert [gap.label for gap in p_long.gaps] == ["長期のリース債務"]


@pytest.mark.parametrize("x_name", ["long_term_borrowings", "bonds"])
def test_004_SPEC_26_long_term_items_need_a_value(dataDir, x_name):
    p_values = DEBT_VALUES | {x_name: makeReview(), "lease_obligations": 0}
    p_company = loadYear(dataDir, p_values, [makeBondRow()])

    assert saved.longTermDebt(p_company, 2025).status == "要確認"


def test_004_SPEC_11_merged_line_that_is_not_a_number_needs_review(dataDir):
    p_rows = makeMergedRows() + makeLeaseRows()
    p_rows[1] = makeRow(
        NONCURRENT_CONCEPT,
        None,
        "固定の社債及び借入金",
        NONCURRENT_MERGED,
        written="※1",
    )
    p_company = loadYear(dataDir, {}, p_rows, "IFRS")

    for figure in (
        saved.totalDebt(p_company, 2025),
        saved.longTermDebt(p_company, 2025),
    ):
        assert (figure.value, figure.status) == (None, "要確認")
        assert figure.reason == "数値として読めない：※1"
        assert [gap.label for gap in figure.gaps] == ["固定の社債及び借入金"]


def test_004_SPEC_11_a_line_in_two_sections_is_added_once(dataDir):
    p_rows = makeMergedRows(200, 300) + makeLeaseRows(10, 20)
    p_rows += [
        makeRow(
            CURRENT_CONCEPT,
            200,
            "流動の社債及び借入金",
            CURRENT_MERGED,
            section="jpigp_cor:LiabilitiesIFRS",
        )
    ]
    p_company = loadYear(dataDir, {}, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(530)


def test_004_SPEC_11_merged_line_of_inventories_is_not_a_debt_line(dataDir):
    p_inventories = ("finished_goods", "work_in_process", "raw_materials")
    p_row = makeRow("jppfs_cor:Inventories", 500, "棚卸資産", p_inventories)
    p_company = loadYear(dataDir, DEBT_VALUES, [p_row])

    assert saved.totalDebt(p_company, 2025).value == Decimal(63)


@pytest.mark.parametrize("x_function", ["totalDebt", "longTermDebt"])
def test_004_SPEC_11_debt_of_a_year_that_is_not_saved_is_missing(dataDir, x_function):
    p_company = loadYear(dataDir, DEBT_VALUES)

    p_debt = getattr(saved, x_function)(p_company, 2024)

    assert (p_debt.value, p_debt.status) == (None, "データ不足")
    assert p_debt.reason == "この年度の保存がない"
    assert {gap.year for gap in p_debt.gaps} == {2024}


# ここから、まとめた行と別の行の組合せ（004-F-07）。
# 金額は2の累乗にして、抜けと二重の数え方が合計に必ず現れるようにする。
# どの列も (要素名, 金額, 行の名前)。流動、固定の順。
BORROWING_ROWS = (
    (
        ("CurrentShortLoans", 1, "短期借入金"),
        (
            "jpigp_cor:CurrentPortionOfLongTermBorrowingsCLIFRS",
            4,
            "1年内返済予定の長期借入金",
        ),
    ),
    (("jpigp_cor:BorrowingsNCLIFRS", 8, "借入金"),),
)
BOND_ROWS = (
    (("jpigp_cor:BondsPayableCLIFRS", 16, "流動の社債"),),
    (("jpigp_cor:BondsPayableNCLIFRS", 32, "固定の社債"),),
)
LEASE_ROWS = (
    ((CURRENT_LEASE, 64, "流動のリース負債"),),
    ((NONCURRENT_LEASE, 128, "固定のリース負債"),),
)
SHEET_TOTAL = 1 + 4 + 8 + 16 + 32 + 64 + 128
# 長期の分は、固定の借入、社債、リース。
SHEET_LONG_TERM = 8 + 32 + 128
SHEET_ROWS = {"借入": BORROWING_ROWS, "社債": BOND_ROWS, "リース": LEASE_ROWS}
# その区分の、まとめた行に含まれるもの。None は、まとめた行がなく全部が別の行。
CURRENT_SHAPES = (
    None,
    ("借入",),
    ("借入", "社債"),
    ("借入", "リース"),
    ("借入", "社債", "リース"),
)
# 固定の借入は1科目なので、まとめた行には社債が必ず入る。
NONCURRENT_SHAPES = (None, ("借入", "社債"), ("借入", "社債", "リース"))
# 流動と固定が1行にまとまった形。
BOTH_TERMS_SHAPES = (("借入",), ("借入", "社債"), ("借入", "社債", "リース"))
SIDE_SHAPES = [
    (current, noncurrent)
    for current in CURRENT_SHAPES
    for noncurrent in NONCURRENT_SHAPES
    if current or noncurrent
]


def nameShape(x_shape):
    return "別の行" if x_shape is None else "+".join(x_shape)


def listMergedItems(x_subject, x_sides):
    """まとめた行に含まれる項目。x_sides は流動（0）と固定（1）の番号。"""
    if x_subject == "借入":
        p_bySide = (CURRENT_MERGED[1:], NONCURRENT_MERGED[1:])
        return tuple(name for side in x_sides for name in p_bySide[side])
    return ("bonds",) if x_subject == "社債" else ("lease_obligations",)


def buildMergedSheetRow(x_concept, x_shape, x_sides):
    """x_shape の科目を、x_sides の区分についてまとめた1行。"""
    p_amount = sum(
        amount
        for subject in x_shape
        for side in x_sides
        for _, amount, _ in SHEET_ROWS[subject][side]
    )
    p_items = tuple(
        name for subject in x_shape for name in listMergedItems(subject, x_sides)
    )
    return makeRow(x_concept, p_amount, x_concept, p_items)


def buildSeparateRows(x_shape, x_side):
    """その区分で、まとめた行に含まれない科目の行。"""
    return [
        makeRow(concept, amount, rowName)
        for subject, sides in SHEET_ROWS.items()
        if subject not in (x_shape or ())
        for concept, amount, rowName in sides[x_side]
    ]


def loadSheet(x_dataDir, x_rows, x_standard="IFRS"):
    """行から、取得の機能と同じ作りで45項目の値を出して保存する。"""
    p_yearRows = extract.YearRows(
        date(2025, 4, 1), PERIOD_END, x_standard, True, x_rows
    )
    p_values = derive.derive_items(p_yearRows, saved.ITEM_MAP)
    return loadYear(x_dataDir, p_values, x_rows, x_standard)


def buildSheet(x_current, x_noncurrent):
    p_rows = []
    for side, shape in enumerate((x_current, x_noncurrent)):
        if shape is not None:
            p_rows.append(buildMergedSheetRow(f"Merged{side}", shape, (side,)))
        p_rows += buildSeparateRows(shape, side)
    return p_rows


@pytest.mark.parametrize(("x_current", "x_noncurrent"), SIDE_SHAPES, ids=nameShape)
def test_004_AC_25_01_total_matches_the_balance_sheet_rows(
    dataDir, x_current, x_noncurrent
):
    p_company = loadSheet(dataDir, buildSheet(x_current, x_noncurrent))

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, SHEET_TOTAL)
    assert sum(source.amount for source in p_total.sources) == SHEET_TOTAL


@pytest.mark.parametrize(("x_current", "x_noncurrent"), SIDE_SHAPES, ids=nameShape)
def test_004_AC_34_01_long_term_keeps_only_the_noncurrent_rows(
    dataDir, x_current, x_noncurrent
):
    p_company = loadSheet(dataDir, buildSheet(x_current, x_noncurrent))

    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, SHEET_LONG_TERM)


@pytest.mark.parametrize("x_shape", BOTH_TERMS_SHAPES, ids=nameShape)
def test_004_AC_25_01_one_line_for_both_terms_matches_the_balance_sheet_rows(
    dataDir, x_shape
):
    p_rows = [buildMergedSheetRow("MergedBoth", x_shape, (0, 1))]
    p_rows += buildSeparateRows(x_shape, 0) + buildSeparateRows(x_shape, 1)
    p_company = loadSheet(dataDir, p_rows)

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, SHEET_TOTAL)
    assert sum(source.amount for source in p_total.sources) == SHEET_TOTAL


@pytest.mark.parametrize(
    ("x_standard", "x_concept"),
    [
        ("IFRS", "jpigp_cor:BondsPayableCLIFRS"),
        ("日本基準", "jppfs_cor:CurrentPortionOfBonds"),
        ("日本基準", "jppfs_cor:CurrentPortionOfConvertibleBonds"),
        ("日本基準", "jppfs_cor:CurrentPortionOfBondsWithSubscriptionRightsToShares"),
    ],
)
@pytest.mark.parametrize(
    "x_savedBonds",
    # まとめた行に隠れて決まらない値と、流動の行と固定の分の和のような値。
    [item_result.notWritten(), makeItem(340, "社債の値")],
)
def test_004_AC_25_01_current_bond_row_is_added_once(
    dataDir, x_standard, x_concept, x_savedBonds
):
    # まとめた行は固定だけで社債を含む。流動負債の社債は別の行。
    p_values = {
        "short_term_borrowings": 100,
        "bonds": x_savedBonds,
        "lease_obligations": 0,
    }
    p_rows = [
        makeRow(NONCURRENT_CONCEPT, 300, "固定の社債及び借入金", NONCURRENT_MERGED),
        makeRow(x_concept, 40, "流動の社債"),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, x_standard)

    p_total = saved.totalDebt(p_company, 2025)

    assert p_total.value == Decimal(100 + 40 + 300)
    assert [
        (item, amount)
        for item, rowName, amount, _ in listSources(p_total)
        if rowName == "流動の社債"
    ] == [("社債の行", 40)]
    assert saved.longTermDebt(p_company, 2025).value == Decimal(300)


def test_004_AC_25_01_current_bond_row_that_is_not_a_number_needs_review(dataDir):
    p_rows = [
        makeMergedRows()[1],
        makeRow("jpigp_cor:BondsPayableCLIFRS", None, "流動の社債", written="※1"),
        *makeLeaseRows(),
    ]
    p_company = loadYear(dataDir, {"short_term_borrowings": 100}, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.value, p_total.status) == (None, "要確認")


# ここから長期の有利子負債の社債（004-F-11、amendments の 004-REQ-34）。


@pytest.mark.parametrize(
    ("x_standard", "x_current", "x_noncurrent"),
    [
        ("IFRS", "jpigp_cor:BondsPayableCLIFRS", "jpigp_cor:BondsPayableNCLIFRS"),
        ("日本基準", "jppfs_cor:CurrentPortionOfBonds", "jppfs_cor:BondsPayable"),
        (
            "日本基準",
            "jppfs_cor:CurrentPortionOfConvertibleBonds",
            "jppfs_cor:ConvertibleBonds",
        ),
    ],
)
def test_004_AC_34_01_long_term_leaves_out_the_current_bonds(
    dataDir, x_standard, x_current, x_noncurrent
):
    # まとめた行がない年度。保存した社債の値は、流動と固定の和。
    p_values = {
        "short_term_borrowings": 0,
        "commercial_papers": 0,
        "current_portion_of_long_term_borrowings": 0,
        "long_term_borrowings": 200,
        "bonds": 140,
        "lease_obligations": 0,
    }
    p_rows = [
        makeRow(x_current, 40, "流動の社債"),
        makeRow(x_noncurrent, 100, "固定の社債"),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, x_standard)

    p_long = saved.longTermDebt(p_company, 2025)

    assert p_long.value == Decimal(300)
    assert listSources(p_long)[1:-1] == [("社債の行", "固定の社債", 100, DOC_ID)]
    assert saved.totalDebt(p_company, 2025).value == Decimal(340)


def test_004_AC_34_01_only_current_bonds_add_nothing_to_long_term(dataDir):
    p_values = {"long_term_borrowings": 200, "bonds": 40, "lease_obligations": 0}
    p_rows = [makeRow("jppfs_cor:CurrentPortionOfBonds", 40, "流動の社債")]
    p_company = loadYear(dataDir, p_values, p_rows)

    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, Decimal(200))


@pytest.mark.parametrize(
    "x_rows",
    [
        # 流動と固定を分けない行。
        [("jpigp_cor:BondsPayableLiabilitiesIFRS", 140)],
        # 区分なしの行と流動の行。
        [
            ("jpigp_cor:BondsPayableLiabilitiesIFRS", 140),
            ("jpigp_cor:BondsPayableCLIFRS", 140),
        ],
        # 流動の行だけでは、保存した値に足りない。
        [("jpigp_cor:BondsPayableCLIFRS", 40)],
        [],
    ],
)
def test_004_AC_34_01_bonds_that_cannot_be_split_make_long_term_missing(
    dataDir, x_rows
):
    p_values = {"long_term_borrowings": 200, "bonds": 140, "lease_obligations": 0}
    p_rows = [makeRow(concept, amount, concept) for concept, amount in x_rows]
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_long.value, p_long.status) == (None, "データ不足")
    assert [(gap.label, gap.year) for gap in p_long.gaps] == [("固定負債の社債", 2025)]


def test_004_AC_34_01_noncurrent_bond_row_not_a_number_needs_review(dataDir):
    p_values = {"long_term_borrowings": 200, "bonds": 40, "lease_obligations": 0}
    p_rows = [makeRow("jppfs_cor:BondsPayable", None, "固定の社債", written="※1")]
    p_company = loadYear(dataDir, p_values, p_rows)

    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_long.value, p_long.status) == (None, "要確認")


# ここから保存の社債がデータ不足の年度の固定負債の社債の行
# （004-F-12、amendments の 004-SPEC-11）。


@pytest.mark.parametrize(
    ("x_standard", "x_concept", "x_leaseConcepts"),
    [
        ("IFRS", "jpigp_cor:BondsPayableNCLIFRS", (CURRENT_LEASE, NONCURRENT_LEASE)),
        ("日本基準", "jppfs_cor:BondsPayable", JAPANESE_LEASES),
        ("日本基準", "jppfs_cor:ConvertibleBonds", JAPANESE_LEASES),
    ],
)
def test_004_AC_25_01_noncurrent_bond_row_is_added_when_saved_bonds_are_missing(
    dataDir, x_standard, x_concept, x_leaseConcepts
):
    # まとめた行はあるが、どれも社債を含まない年度。
    p_values = {"long_term_borrowings": 300, "bonds": item_result.notWritten()}
    p_rows = [
        makeRow(CURRENT_CONCEPT, 200, "流動の借入金", CURRENT_MERGED[1:]),
        makeRow(x_concept, 40, "固定の社債"),
        makeRow(x_leaseConcepts[0], 10, "流動のリース負債"),
        makeRow(x_leaseConcepts[1], 20, "固定のリース負債"),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, x_standard)

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, Decimal(570))
    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, Decimal(360))
    for figure in (p_total, p_long):
        assert [
            (item, amount)
            for item, rowName, amount, _ in listSources(figure)
            if rowName == "固定の社債"
        ] == [("社債の行", 40)]


def test_004_AC_25_01_missing_bonds_inside_a_merged_line_are_not_added_twice(dataDir):
    # 固定のまとめた行が社債を含む年度。社債の行は足さない。
    p_values = {"bonds": item_result.notWritten()}
    p_rows = makeMergedRows(200, 300) + makeLeaseRows(10, 20)
    p_rows += [makeRow("jpigp_cor:BondsPayableNCLIFRS", 40, "固定の社債")]
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(530)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(320)


def test_004_AC_25_01_missing_bonds_without_merged_lines_keep_the_total_missing(
    dataDir,
):
    # 流動の社債が確かめられないので、全体は出さない。長期の分には固定の行を足す。
    p_values = DEBT_VALUES | {
        "bonds": item_result.notWritten(),
        "lease_obligations": 0,
    }
    p_company = loadYear(dataDir, p_values, [makeBondRow()])

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_total.value, p_total.status) == (None, "データ不足")
    assert [gap.label for gap in p_total.gaps] == [ITEMS["bonds"].label]
    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, Decimal(8 + 16))
    assert ("社債の行", "固定の社債", 16, DOC_ID) in listSources(p_long)


def test_004_AC_25_01_missing_bonds_without_a_noncurrent_row_stay_missing(dataDir):
    p_values = DEBT_VALUES | {
        "bonds": item_result.notWritten(),
        "lease_obligations": 0,
    }
    p_rows = [makeRow("jppfs_cor:CurrentPortionOfBonds", 16, "流動の社債")]
    p_company = loadYear(dataDir, p_values, p_rows)

    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_long.value, p_long.status) == (None, "データ不足")
    assert [gap.label for gap in p_long.gaps] == [ITEMS["bonds"].label]


@pytest.mark.parametrize(
    "x_mergedRows",
    [[], [makeRow(CURRENT_CONCEPT, 200, "流動の借入金", CURRENT_MERGED[1:])]],
    ids=["まとめた行なし", "まとめた行あり"],
)
def test_004_AC_25_01_missing_bonds_with_a_row_not_a_number_need_review(
    dataDir, x_mergedRows
):
    p_values = {
        "long_term_borrowings": 300,
        "bonds": item_result.notWritten(),
        "lease_obligations": 0,
    }
    p_row = makeRow("jpigp_cor:BondsPayableNCLIFRS", None, "固定の社債", written="※1")
    p_company = loadYear(dataDir, p_values, [*x_mergedRows, p_row], "IFRS")

    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_long.value, p_long.status) == (None, "要確認")
    if x_mergedRows:
        p_total = saved.totalDebt(p_company, 2025)
        assert (p_total.value, p_total.status) == (None, "要確認")


# ここから保存の社債がデータ不足の年度の流動負債の社債の行
# （004-F-13、amendments の 004-SPEC-11）。


@pytest.mark.parametrize(
    ("x_standard", "x_concept", "x_leaseConcepts"),
    [
        ("IFRS", "jpigp_cor:BondsPayableCLIFRS", (CURRENT_LEASE, NONCURRENT_LEASE)),
        ("日本基準", "jppfs_cor:CurrentPortionOfBonds", JAPANESE_LEASES),
        ("日本基準", "jppfs_cor:CurrentPortionOfConvertibleBonds", JAPANESE_LEASES),
        (
            "日本基準",
            "jppfs_cor:CurrentPortionOfBondsWithSubscriptionRightsToShares",
            JAPANESE_LEASES,
        ),
    ],
)
def test_004_AC_25_01_current_bond_row_is_added_when_saved_bonds_are_missing(
    dataDir, x_standard, x_concept, x_leaseConcepts
):
    # まとめた行はあるが、どれも社債を含まない年度。
    p_values = {"long_term_borrowings": 300, "bonds": item_result.notWritten()}
    p_rows = [
        makeRow(CURRENT_CONCEPT, 200, "流動の借入金", CURRENT_MERGED[1:]),
        makeRow(x_concept, 40, "流動の社債"),
        makeRow(x_leaseConcepts[0], 10, "流動のリース負債"),
        makeRow(x_leaseConcepts[1], 20, "固定のリース負債"),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, x_standard)

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, Decimal(570))
    assert [
        (item, amount)
        for item, rowName, amount, _ in listSources(p_total)
        if rowName == "流動の社債"
    ] == [("社債の行", 40)]
    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, Decimal(320))


@pytest.mark.parametrize(
    "x_currentMerged",
    [CURRENT_MERGED, (*CURRENT_MERGED, "long_term_borrowings")],
    ids=["流動のまとめた行", "流動と固定が1行"],
)
def test_004_AC_25_01_missing_bonds_in_a_current_merged_line_are_not_added_twice(
    dataDir, x_currentMerged
):
    # 流動のまとめた行が社債を含む年度。流動の社債の行は足さない。
    p_values = {"long_term_borrowings": 0, "bonds": item_result.notWritten()}
    p_rows = [
        makeRow(CURRENT_CONCEPT, 200, "社債及び借入金", x_currentMerged),
        makeRow("jpigp_cor:BondsPayableCLIFRS", 40, "流動の社債"),
        *makeLeaseRows(10, 20),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, Decimal(230))


@pytest.mark.parametrize(
    ("x_mergedRows", "x_values", "x_gap"),
    [
        # まとめた行がない年度は、社債の値がないので全体を出さない。
        (
            [],
            DEBT_VALUES | {"bonds": item_result.notWritten()},
            ITEMS["bonds"].label,
        ),
        # まとめた行がある年度でも、リース債務を確かめられなければ全体を出さない。
        (
            [makeRow(CURRENT_CONCEPT, 200, "流動の借入金", CURRENT_MERGED[1:])],
            {"long_term_borrowings": 300, "bonds": item_result.notWritten()},
            ITEMS["lease_obligations"].label,
        ),
    ],
    ids=["まとめた行なし", "リース債務なし"],
)
def test_004_AC_25_01_current_bond_row_does_not_fill_other_missing_values(
    dataDir, x_mergedRows, x_values, x_gap
):
    p_row = makeRow("jpigp_cor:BondsPayableCLIFRS", 40, "流動の社債")
    p_company = loadYear(dataDir, x_values, [*x_mergedRows, p_row], "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.value, p_total.status) == (None, "データ不足")
    assert [gap.label for gap in p_total.gaps] == [x_gap]


def test_004_AC_25_01_missing_bonds_with_a_current_row_not_a_number_need_review(
    dataDir,
):
    p_values = {
        "long_term_borrowings": 300,
        "bonds": item_result.notWritten(),
        "lease_obligations": 0,
    }
    p_rows = [
        makeRow(CURRENT_CONCEPT, 200, "流動の借入金", CURRENT_MERGED[1:]),
        makeRow("jpigp_cor:BondsPayableCLIFRS", None, "流動の社債", written="※1"),
    ]
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    p_total = saved.totalDebt(p_company, 2025)

    assert (p_total.value, p_total.status) == (None, "要確認")


# ここから、行の区分（section）で流動と固定を決める（004-F-14、review 004-R-06）。

CURRENT_SECTION = "jpigp_cor:TotalCurrentLiabilitiesIFRS"
# 7202 の流動負債の区分。
HELD_FOR_SALE_SECTION = (
    "jpigp_cor:LiabilitiesOtherThanLiabilitiesDirectlyAssociatedWith"
    "AssetsHeldForSaleIFRS"
)
NONCURRENT_SECTION = "jpigp_cor:NonCurrentLabilitiesIFRS"
# 流動と固定に分けない区分。
UNDIVIDED_SECTION = "jpigp_cor:LiabilitiesIFRS"
SIDE_SECTIONS = (CURRENT_SECTION, NONCURRENT_SECTION)
COMPANY_CONCEPT = "jpcrp030000-asr_E00000-000:CompanyDebt"
# 会社独自の要素のまとめた行は、名前で当たる。名前で分かる形はこの2つ。
NAMED_SHAPES = {
    ("借入", "社債"): ("社債及び借入金", "借入金及び社債"),
    ("借入", "社債", "リース"): ("社債、借入金及びリース負債",),
}


def makeNamedRow(x_amount, x_rowName, x_section, x_concept=COMPANY_CONCEPT):
    """会社独自の要素の行。含まれる項目は、取得の機能と同じく名前から決まる。"""
    p_items = saved.ITEM_MAP.mergedItems(x_concept, x_rowName)
    return makeRow(x_concept, x_amount, x_rowName, p_items, section=x_section)


def listSideChoices(x_shapes):
    """その区分の形。None は別の行だけ。ほかは (まとめた行の要素, 科目)。"""
    p_standard = [("標準", shape) for shape in x_shapes if shape is not None]
    p_named = [("独自", shape) for shape in NAMED_SHAPES]
    return [None, *p_standard, *p_named]


NAMED_SIDE_CHOICES = [
    (current, noncurrent)
    for current in listSideChoices(CURRENT_SHAPES)
    for noncurrent in listSideChoices(NONCURRENT_SHAPES)
    if "独自" in {choice[0] for choice in (current, noncurrent) if choice}
]


def nameChoice(x_choice):
    return "別の行" if x_choice is None else x_choice[0] + "+".join(x_choice[1])


def buildSectionSheet(x_current, x_noncurrent):
    """区分の付いた貸借対照表。まとめた行は標準の要素か会社独自の要素。"""
    p_rows = []
    for side, choice in enumerate((x_current, x_noncurrent)):
        p_section = SIDE_SECTIONS[side]
        p_kind, p_shape = choice or (None, None)
        if p_kind == "標準":
            p_merged = buildMergedSheetRow(f"Merged{side}", p_shape, (side,))
            p_rows.append(replace(p_merged, section=p_section))
        if p_kind == "独自":
            p_amount = buildMergedSheetRow("Merged", p_shape, (side,)).value
            p_rows.append(
                makeNamedRow(
                    p_amount,
                    NAMED_SHAPES[p_shape][0],
                    p_section,
                    f"{COMPANY_CONCEPT}{side}",
                )
            )
        p_rows += [
            replace(row, section=p_section) for row in buildSeparateRows(p_shape, side)
        ]
    return p_rows


@pytest.mark.parametrize(
    ("x_current", "x_noncurrent"), NAMED_SIDE_CHOICES, ids=nameChoice
)
def test_004_AC_25_01_named_merged_line_matches_the_balance_sheet_rows(
    dataDir, x_current, x_noncurrent
):
    p_company = loadSheet(dataDir, buildSectionSheet(x_current, x_noncurrent))

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, SHEET_TOTAL)
    assert sum(source.amount for source in p_total.sources) == SHEET_TOTAL
    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, SHEET_LONG_TERM)
    assert sum(source.amount for source in p_long.sources) == SHEET_LONG_TERM


@pytest.mark.parametrize(
    "x_rows",
    [
        # 再現 A。固定だけが会社独自のまとめた行。流動の社債を足す。
        [
            makeRow(
                "jpigp_cor:BorrowingsCLIFRS",
                100,
                "借入金",
                CURRENT_MERGED[1:],
                section=CURRENT_SECTION,
            ),
            makeRow(
                "jpigp_cor:BondsPayableCLIFRS", 50, "社債", section=CURRENT_SECTION
            ),
            makeNamedRow(300, "社債及び借入金", NONCURRENT_SECTION),
        ],
        # 再現 B。流動だけが会社独自のまとめた行。固定の借入金と社債を足す。
        [
            makeNamedRow(150, "社債及び借入金", HELD_FOR_SALE_SECTION),
            makeRow(
                "jpigp_cor:BorrowingsNCLIFRS",
                200,
                "借入金",
                section=NONCURRENT_SECTION,
            ),
            makeRow(
                "jpigp_cor:BondsPayableNCLIFRS",
                100,
                "社債",
                section=NONCURRENT_SECTION,
            ),
        ],
    ],
    ids=["固定だけ独自", "流動だけ独自"],
)
def test_004_AC_25_01_named_line_on_one_side_does_not_hide_the_other_side(
    dataDir, x_rows
):
    p_rows = x_rows + [
        replace(row, section=section)
        for row, section in zip(makeLeaseRows(10, 20), SIDE_SECTIONS)
    ]
    p_company = loadSheet(dataDir, p_rows)

    p_total = saved.totalDebt(p_company, 2025)
    p_long = saved.longTermDebt(p_company, 2025)

    assert (p_total.status, p_total.value) == (figures.HAS_VALUE, 480)
    assert (p_long.status, p_long.value) == (figures.HAS_VALUE, 320)


def test_004_AC_25_01_japanese_named_line_uses_its_section(dataDir):
    p_current = "jppfs_cor:CurrentLiabilities"
    p_noncurrent = "jppfs_cor:NoncurrentLiabilities"
    p_rows = [
        makeRow(
            "jppfs_cor:ShortTermLoansPayable", 100, "短期借入金", section=p_current
        ),
        makeRow("jppfs_cor:CurrentPortionOfBonds", 50, "社債", section=p_current),
        makeNamedRow(300, "社債及び借入金", p_noncurrent),
    ]
    p_values = {"short_term_borrowings": 100, "bonds": 50, "lease_obligations": 0}
    p_company = loadYear(dataDir, p_values, p_rows)

    assert saved.totalDebt(p_company, 2025).value == Decimal(450)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(300)


@pytest.mark.parametrize(
    "x_sections",
    [
        (NONCURRENT_SECTION, UNDIVIDED_SECTION),
        (UNDIVIDED_SECTION, NONCURRENT_SECTION),
    ],
)
def test_004_AC_25_01_section_of_a_line_in_two_places_is_the_divided_one(
    dataDir, x_sections
):
    p_rows = [makeNamedRow(300, "社債及び借入金", section) for section in x_sections]
    p_rows.append(
        makeRow(
            "jpigp_cor:BondsPayableCLIFRS", 50, "流動の社債", section=CURRENT_SECTION
        )
    )
    p_company = loadYear(dataDir, {"lease_obligations": 0}, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(350)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(300)


def test_004_AC_25_01_named_line_without_current_and_noncurrent_has_no_long_term(
    dataDir,
):
    p_rows = [makeNamedRow(500, "社債及び借入金", UNDIVIDED_SECTION)]
    p_company = loadYear(dataDir, {"lease_obligations": 0}, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(500)
    assert saved.longTermDebt(p_company, 2025).status == "データ不足"


@pytest.mark.parametrize(
    ("x_concept", "x_section", "x_long"),
    [
        # 流動と固定を分けない要素でも、区分で分かる。
        ("jpigp_cor:BondsPayableLiabilitiesIFRS", CURRENT_SECTION, 300),
        ("jpigp_cor:BondsPayableLiabilitiesIFRS", NONCURRENT_SECTION, 40),
        # 対応表では固定の要素でも、流動負債の区分にあれば流動。
        ("jpigp_cor:BondsPayableNCLIFRS", CURRENT_SECTION, 300),
        ("jpigp_cor:BondsPayableCLIFRS", NONCURRENT_SECTION, 40),
    ],
)
def test_004_AC_25_01_side_of_a_bond_row_is_its_section(
    dataDir, x_concept, x_section, x_long
):
    # まとめた行は、社債の行と反対の区分だけにある。長期の分は固定の行だけ。
    p_other = NONCURRENT_SECTION if x_section == CURRENT_SECTION else CURRENT_SECTION
    p_rows = [
        makeNamedRow(300, "社債及び借入金", p_other),
        makeRow(x_concept, 40, "別の行の社債", section=x_section),
    ]
    p_values = {
        "short_term_borrowings": 0,
        "long_term_borrowings": 0,
        "lease_obligations": 0,
    }
    p_company = loadYear(dataDir, p_values, p_rows, "IFRS")

    assert saved.totalDebt(p_company, 2025).value == Decimal(340)
    assert saved.longTermDebt(p_company, 2025).value == Decimal(x_long)


# ここから棚卸資産と支払利息（004-T-06）。

INVENTORY_ITEMS = ("finished_goods", "work_in_process", "raw_materials")
INVENTORY_VALUES = {"finished_goods": 1, "work_in_process": 2, "raw_materials": 4}
INVENTORY_NOTE = "棚卸資産の行を使った"
PROFIT_SECTION = "jppfs_cor:NonOperatingExpenses"
OPERATING_SECTIONS = (
    "jppfs_cor:NetCashProvidedByUsedInOperatingActivities",
    "jppfs_cor:SubtotalOpeCF",
    "jpigp_cor:NetCashProvidedByUsedInOperatingActivitiesIFRS",
    "jpigp_cor:SubtotalOpeCFIFRS",
)
FINANCING_SECTION = "jpigp_cor:NetCashProvidedByUsedInFinancingActivitiesIFRS"


def makeInventoryRow(x_amount=500, x_rowName="棚卸資産", **x_overrides):
    return makeRow(
        "jppfs_cor:Inventories", x_amount, x_rowName, INVENTORY_ITEMS, **x_overrides
    )


def makeInterestRow(x_concept, x_amount, x_section, x_rowName="支払利息"):
    return makeRow(x_concept, x_amount, x_rowName, section=x_section)


def test_004_SPEC_23_inventories_add_the_three_items(dataDir):
    p_values = {
        name: makeItem(value, f"{name}の行") for name, value in INVENTORY_VALUES.items()
    }
    p_company = loadYear(dataDir, p_values, [makeInventoryRow()])

    p_figure = saved.inventories(p_company, 2025)

    assert (p_figure.status, p_figure.value) == (figures.HAS_VALUE, Decimal(7))
    assert p_figure.notes == ()
    assert listSources(p_figure) == [
        (ITEMS[name].label, f"{name}の行", value, DOC_ID)
        for name, value in INVENTORY_VALUES.items()
    ]


@pytest.mark.parametrize("x_name", INVENTORY_ITEMS)
@pytest.mark.parametrize("x_result", [item_result.notWritten(), makeReview()])
def test_004_SPEC_23_inventories_use_the_total_line_and_leave_a_note(
    dataDir, x_name, x_result
):
    # 行の名前は「たな卸資産」でも使う（名前では探さない）。
    p_row = makeInventoryRow(500, "たな卸資産")
    p_company = loadYear(dataDir, INVENTORY_VALUES | {x_name: x_result}, [p_row])

    p_figure = saved.inventories(p_company, 2025)

    assert (p_figure.status, p_figure.value) == (figures.HAS_VALUE, Decimal(500))
    assert p_figure.notes == (INVENTORY_NOTE,)
    assert p_figure.gaps == ()
    assert listSources(p_figure) == [("棚卸資産の行", "たな卸資産", 500, DOC_ID)]


@pytest.mark.parametrize(
    "x_row",
    [
        # 名前が「棚卸資産」でも、3つを全部含まない行は使わない。
        makeRow("jppfs_cor:Inventories", 500, "棚卸資産", INVENTORY_ITEMS[:2]),
        makeRow("jppfs_cor:Inventories", 500, "棚卸資産"),
        makeInventoryRow(None, written="－"),
        makeInventoryRow(section=extract.DEBT_SECTION),
    ],
)
def test_004_SPEC_23_inventories_without_a_total_line_are_missing(dataDir, x_row):
    p_values = INVENTORY_VALUES | {"work_in_process": item_result.notWritten()}
    p_company = loadYear(dataDir, p_values, [x_row])

    p_figure = saved.inventories(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (None, "データ不足")
    assert [gap.label for gap in p_figure.gaps] == [ITEMS["work_in_process"].label]
    assert p_figure.notes == ()
    assert p_figure.sources == ()


def test_004_SPEC_23_total_line_that_is_not_a_number_needs_review(dataDir):
    p_company = loadYear(dataDir, {}, [makeInventoryRow(None, written="※1")])

    p_figure = saved.inventories(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (None, "要確認")
    assert p_figure.notes == ()


def test_004_SPEC_21_interest_expense_uses_the_profit_and_loss_value(dataDir):
    p_values = {"interest_expense": makeItem(-70, "支払利息")}
    p_row = makeInterestRow("InterestCF", 90, OPERATING_SECTIONS[0])
    p_company = loadYear(dataDir, p_values, [p_row])

    p_figure = saved.interestExpense(p_company, 2025)

    assert (p_figure.status, p_figure.value) == (figures.HAS_VALUE, Decimal(70))
    assert listSources(p_figure) == [
        (ITEMS["interest_expense"].label, "支払利息", 70, DOC_ID)
    ]


@pytest.mark.parametrize("x_section", OPERATING_SECTIONS)
@pytest.mark.parametrize("x_result", [item_result.notWritten(), makeReview()])
def test_004_SPEC_21_interest_expense_is_taken_from_the_operating_cash_flow(
    dataDir, x_section, x_result
):
    # 名前は全角と半角、空白の違いをそろえて比べる。金額は大きさ。
    p_row = makeInterestRow("InterestCF", -90, x_section, "支払 利息")
    p_company = loadYear(dataDir, {"interest_expense": x_result}, [p_row], "IFRS")

    p_figure = saved.interestExpense(p_company, 2025)

    assert (p_figure.status, p_figure.value) == (figures.HAS_VALUE, Decimal(90))
    assert p_figure.gaps == ()
    assert listSources(p_figure) == [("支払利息の行", "支払 利息", 90, DOC_ID)]


def test_004_SPEC_21_interest_row_in_two_operating_sections_is_added_once(dataDir):
    p_rows = [
        makeInterestRow("InterestCF", 90, section) for section in OPERATING_SECTIONS[:2]
    ]
    p_company = loadYear(dataDir, {}, p_rows)

    assert saved.interestExpense(p_company, 2025).value == Decimal(90)


def test_004_AC_28_02_finance_costs_are_not_used_as_interest_expense(dataDir):
    p_rows = [
        makeInterestRow("FinanceCosts", 10, PROFIT_SECTION, "金融費用"),
        makeInterestRow("FinanceCostsCF", 20, OPERATING_SECTIONS[3], "金融費用"),
        makeInterestRow("InterestPaidCF", 30, OPERATING_SECTIONS[2], "利息の支払額"),
        makeInterestRow("InterestFinCF", 40, FINANCING_SECTION),
    ]
    p_company = loadYear(dataDir, {}, p_rows, "IFRS")

    p_figure = saved.interestExpense(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (None, "データ不足")
    assert [gap.label for gap in p_figure.gaps] == ["支払利息"]
    assert p_figure.sources == ()


def test_004_SPEC_21_interest_row_that_is_not_a_number_needs_review(dataDir):
    p_row = makeRow(
        "InterestCF",
        None,
        "支払利息",
        section=OPERATING_SECTIONS[0],
        written="※1",
    )
    p_company = loadYear(dataDir, {}, [p_row])

    p_figure = saved.interestExpense(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (None, "要確認")


@pytest.mark.parametrize("x_function", ["inventories", "interestExpense"])
def test_004_SPEC_23_row_values_of_a_year_that_is_not_saved_are_missing(
    dataDir, x_function
):
    p_company = loadYear(dataDir, INVENTORY_VALUES)

    p_figure = getattr(saved, x_function)(p_company, 2024)

    assert (p_figure.value, p_figure.status) == (None, "データ不足")
    assert p_figure.reason == "この年度の保存がない"
    assert {gap.year for gap in p_figure.gaps} == {2024}


# ここから分割と株数（004-T-07）。

SPLIT_SIX = "0.1666666666666667"
LATEST_DAY = date(2026, 12, 24)
NO_FACTOR_REASON = "株価の調整係数がない"


def makePrices(x_factors):
    """{取引日: 調整係数}。最新の取引日は、指定がなければ係数1で足す。"""
    p_factors = {LATEST_DAY: "1", **x_factors}
    return [
        builders.buildPrice(day, x_factor=p_factors[day]) for day in sorted(p_factors)
    ]


def loadShares(x_dataDir, x_factors, x_issued=1000, x_treasury=0):
    p_values = {"shares_issued": x_issued, "treasury_share_count": x_treasury}
    saveListedCompany(x_dataDir, {PERIOD_END: p_values}, makePrices(x_factors))
    return loadSaved(x_dataDir)


def loadEps(x_dataDir, x_factors):
    """2023〜2025年度の1株あたり利益が600。提出日は各年の6月25日。"""
    p_years = {date(year, 3, 31): {"eps": Decimal(600)} for year in (2024, 2025, 2026)}
    saveListedCompany(x_dataDir, p_years, makePrices(x_factors))
    return loadSaved(x_dataDir)


def test_004_AC_11_01_split_just_before_the_period_end_multiplies_the_shares(dataDir):
    p_factors = {
        date(2026, 3, 27): "1",
        date(2026, 3, 30): SPLIT_SIX,
        date(2026, 3, 31): "1",
    }
    p_company = loadShares(dataDir, p_factors, x_issued=295_863_421)

    p_splits = shares.listSplits(p_company)
    p_figure = shares.sharesIssued(p_company, 2025, LATEST_DAY)

    assert p_splits == [shares.Split(date(2026, 3, 30), Decimal(6))]
    assert (p_figure.value, p_figure.status) == (Decimal(1_775_180_526), "値あり")


def test_004_AC_11_02_split_already_in_the_year_end_count_is_not_multiplied(dataDir):
    p_factors = {
        date(2025, 3, 28): SPLIT_SIX,
        date(2026, 3, 30): "1",
        date(2026, 3, 31): "1",
    }
    p_company = loadShares(dataDir, p_factors)

    p_figure = shares.sharesIssued(p_company, 2025, LATEST_DAY)

    assert p_figure.value == Decimal(1000)


@pytest.mark.parametrize(
    "x_exDate, x_expected",
    [(date(2026, 3, 30), 2000), (date(2026, 3, 27), 1000)],
)
def test_004_SPEC_12_second_trading_day_from_the_period_end_is_the_first_applied(
    dataDir, x_exDate, x_expected
):
    p_factors = dict.fromkeys(
        (date(2026, 3, 27), date(2026, 3, 30), date(2026, 3, 31), date(2026, 4, 1)),
        "1",
    )
    p_factors[x_exDate] = "0.5"
    p_company = loadShares(dataDir, p_factors)

    p_figure = shares.sharesIssued(p_company, 2025, LATEST_DAY)

    assert p_figure.value == Decimal(x_expected)


def test_004_SPEC_12_every_split_is_applied_when_no_price_is_before_the_period_end(
    dataDir,
):
    p_company = loadShares(dataDir, {date(2026, 4, 1): "0.5"})

    p_figure = shares.sharesIssued(p_company, 2025, LATEST_DAY)

    assert p_figure.value == Decimal(2000)


def test_004_SPEC_12_split_after_the_compared_day_is_not_applied(dataDir):
    p_factors = {date(2026, 6, 1): "0.5", date(2026, 6, 2): "0.5"}
    p_company = loadShares(dataDir, p_factors)

    p_figure = shares.sharesIssued(p_company, 2025, date(2026, 6, 1))

    assert p_figure.value == Decimal(2000)


@pytest.mark.parametrize(
    "x_factor, x_multiplier, x_expected",
    [
        ("0.3333333333333333", "3", 3_000_000),
        ("0.9090909090909091", "1.1", 1_100_000),
        ("2", "0.5", 500_000),
        # 1÷0.7＝1.428571…を、小数第6位で四捨五入する。
        ("0.7", "1.42857", 1_428_570),
    ],
)
def test_004_SPEC_12_multiplier_is_rounded_at_the_sixth_decimal_place(
    dataDir, x_factor, x_multiplier, x_expected
):
    p_company = loadShares(dataDir, {date(2026, 6, 1): x_factor}, x_issued=1_000_000)

    p_splits = shares.listSplits(p_company)
    p_figure = shares.sharesIssued(p_company, 2025, LATEST_DAY)

    assert [split.factor for split in p_splits] == [Decimal(x_multiplier)]
    assert p_figure.value == Decimal(x_expected)


def test_004_SPEC_12_outstanding_shares_drop_fractions_before_subtracting(dataDir):
    p_company = loadShares(
        dataDir, {date(2026, 6, 1): "2"}, x_issued=1001, x_treasury=3
    )

    p_figure = shares.sharesOutstanding(p_company, 2025, LATEST_DAY)

    # 500.5 は 500、1.5 は 1。
    assert (p_figure.value, p_figure.status) == (Decimal(499), "値あり")


@pytest.mark.parametrize("x_function", ["sharesIssued", "sharesOutstanding"])
def test_004_SPEC_12_shares_of_a_year_that_is_not_saved_are_missing(
    dataDir, x_function
):
    p_company = loadShares(dataDir, {})

    p_figure = getattr(shares, x_function)(p_company, 2024, LATEST_DAY)

    assert (p_figure.value, p_figure.status) == (None, "データ不足")
    assert p_figure.reason == "この年度の保存がない"


def test_004_SPEC_12_outstanding_shares_need_the_treasury_count(dataDir):
    p_values = {"shares_issued": 1000}
    saveListedCompany(dataDir, {PERIOD_END: p_values})

    p_figure = shares.sharesOutstanding(loadSaved(dataDir), 2025, LATEST_DAY)

    assert (p_figure.value, p_figure.status) == (None, "データ不足")
    assert [gap.label for gap in p_figure.gaps] == [ITEMS["treasury_share_count"].label]


def test_004_AC_11_03_eps_of_every_year_is_on_the_basis_after_the_splits(dataDir):
    # 2025年度の提出の前の分割（2025年度の値には反映済み）と、後の分割。
    p_factors = {date(2025, 9, 29): "0.5", date(2026, 9, 29): "0.5"}
    p_company = loadEps(dataDir, p_factors)

    p_values = [
        shares.adjustedEps(p_company, year).value for year in (2023, 2024, 2025)
    ]

    assert p_values == [Decimal(150), Decimal(150), Decimal(300)]


def test_004_AC_11_03_split_on_the_submission_day_does_not_divide_eps(dataDir):
    p_company = loadEps(dataDir, {date(2026, 6, 25): "0.5"})

    p_figure = shares.adjustedEps(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (Decimal(600), "値あり")


@pytest.mark.parametrize("x_missingDay", [date(2026, 3, 30), LATEST_DAY])
def test_004_SPEC_12_missing_factor_in_the_period_makes_shares_missing(
    dataDir, x_missingDay
):
    p_factors = {
        date(2026, 3, 27): "1",
        date(2026, 3, 30): "1",
        date(2026, 3, 31): "1",
    }
    p_factors[x_missingDay] = None
    p_company = loadShares(dataDir, p_factors)

    p_figures = [
        shares.sharesIssued(p_company, 2025, LATEST_DAY),
        shares.sharesOutstanding(p_company, 2025, LATEST_DAY),
    ]

    for figure in p_figures:
        assert (figure.value, figure.status) == (None, "データ不足")
        assert figure.reason == NO_FACTOR_REASON
        assert [(gap.year, gap.reason) for gap in figure.gaps] == [
            (2025, NO_FACTOR_REASON)
        ]


@pytest.mark.parametrize("x_missingDay", [date(2026, 3, 27), date(2026, 6, 2)])
def test_004_SPEC_12_missing_factor_outside_the_period_does_not_block_shares(
    dataDir, x_missingDay
):
    p_factors = dict.fromkeys(
        (date(2026, 3, 27), date(2026, 3, 30), date(2026, 3, 31), date(2026, 6, 2)),
        "1",
    )
    p_factors[x_missingDay] = None
    p_company = loadShares(dataDir, p_factors)

    p_figure = shares.sharesOutstanding(p_company, 2025, date(2026, 6, 1))

    assert (p_figure.value, p_figure.status) == (Decimal(1000), "値あり")


def test_004_SPEC_12_missing_factor_after_the_submission_makes_eps_missing(dataDir):
    p_company = loadEps(dataDir, {date(2026, 6, 26): None})

    p_figure = shares.adjustedEps(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (None, "データ不足")
    assert p_figure.reason == NO_FACTOR_REASON
    assert shares.listSplits(p_company) == []


def test_004_SPEC_12_missing_factor_up_to_the_submission_day_does_not_block_eps(
    dataDir,
):
    p_company = loadEps(dataDir, {date(2026, 6, 25): None})

    p_figure = shares.adjustedEps(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (Decimal(600), "値あり")


# ここから年度末の株価と時価総額（004-T-08）。


def loadYearEnd(x_dataDir, x_prices, x_issued=1000, x_treasury=0):
    """x_prices は {取引日: (終値, 調整係数)}。"""
    p_values = {"shares_issued": x_issued}
    if x_treasury is not None:
        p_values["treasury_share_count"] = x_treasury
    p_rows = [
        builders.buildPrice(day, close, factor)
        for day, (close, factor) in sorted(x_prices.items())
    ]
    saveListedCompany(x_dataDir, {PERIOD_END: p_values}, p_rows)
    return loadSaved(x_dataDir)


def makeYearEndPrices(x_changes=None):
    """期末の前後の取引日。終値は1000、調整係数は1で、x_changes の日は差し替える。"""
    p_days = (
        date(2026, 3, 27),
        date(2026, 3, 30),
        date(2026, 3, 31),
        date(2026, 6, 1),
        LATEST_DAY,
    )
    return dict.fromkeys(p_days, ("1000", "1")) | (x_changes or {})


def listYearEndFigures(x_company):
    """2025年度の (株価, 時価総額, 直した後の株価)。"""
    return (
        shares.yearEndPrice(x_company, 2025),
        shares.yearEndMarketCap(x_company, 2025),
        shares.adjustedYearEndPrice(x_company, 2025),
    )


def test_004_AC_11_01_year_end_market_cap_uses_the_shares_after_the_split(dataDir):
    p_prices = makeYearEndPrices({date(2026, 3, 30): ("1000", SPLIT_SIX)})
    p_company = loadYearEnd(dataDir, p_prices, x_issued=295_863_421)

    p_yearEnds = shares.listYearEnds(p_company, [2025])
    p_marketCap = shares.yearEndMarketCap(p_company, 2025)

    assert p_yearEnds == [
        shares.YearEnd(
            year=2025,
            price=makeValue(1000),
            trade_date=date(2026, 3, 31),
            source=p_company.latestPrice.source,
            fetched_at=builders.NOW,
            shares=makeValue(1_775_180_526),
            marketCap=makeValue(1_775_180_526_000),
        )
    ]
    assert p_marketCap == makeValue(1_775_180_526_000)


def test_004_SPEC_22_year_end_market_cap_excludes_the_treasury_shares(dataDir):
    p_company = loadYearEnd(
        dataDir,
        makeYearEndPrices(),
        x_issued=110_000_000,
        x_treasury=10_000_000,
    )

    p_figure = shares.yearEndMarketCap(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (Decimal(100_000_000_000), "値あり")


def test_004_SPEC_22_year_without_treasury_count_has_no_market_cap(dataDir):
    p_company = loadYearEnd(dataDir, makeYearEndPrices(), x_treasury=None)

    p_price, p_marketCap, _ = listYearEndFigures(p_company)

    assert p_price.value == Decimal(1000)
    assert (p_marketCap.value, p_marketCap.status) == (None, "データ不足")
    assert [gap.label for gap in p_marketCap.gaps] == [
        ITEMS["treasury_share_count"].label
    ]


def test_004_SPEC_22_year_end_price_is_the_last_trading_day_of_the_month(dataDir):
    # 決算期末日の取引がない。期末日より後の日は使わない。
    p_prices = {
        date(2026, 3, 27): ("900", "1"),
        date(2026, 3, 30): ("950", "1"),
        date(2026, 4, 1): ("990", "1"),
    }
    p_company = loadYearEnd(dataDir, p_prices)

    p_yearEnd = shares.listYearEnds(p_company, [2025])[0]

    assert p_yearEnd.trade_date == date(2026, 3, 30)
    assert p_yearEnd.price.value == Decimal(950)


def test_004_SPEC_22_no_trading_day_in_the_month_gives_no_price(dataDir):
    p_prices = {date(2026, 2, 27): ("900", "1"), date(2026, 4, 1): ("990", "1")}
    p_company = loadYearEnd(dataDir, p_prices)

    p_yearEnd = shares.listYearEnds(p_company, [2025])[0]

    assert (p_yearEnd.trade_date, p_yearEnd.source, p_yearEnd.fetched_at) == (
        None,
        None,
        None,
    )
    for figure in listYearEndFigures(p_company):
        assert (figure.value, figure.status) == (None, "データ不足")
        assert figure.reason == "決算期末の月に取引日がない"
        assert [(gap.label, gap.year) for gap in figure.gaps] == [
            ("年度末の株価", 2025)
        ]


def test_004_SPEC_22_last_trading_day_without_close_gives_no_price(dataDir):
    # 前の取引日の終値は使わない。
    p_prices = makeYearEndPrices({date(2026, 3, 31): (None, "1")})
    p_company = loadYearEnd(dataDir, p_prices)
    p_row = next(
        price for price in p_company.prices if price.trade_date == date(2026, 3, 31)
    )

    p_yearEnd = shares.listYearEnds(p_company, [2025])[0]

    assert p_yearEnd.trade_date == date(2026, 3, 31)
    for figure in listYearEndFigures(p_company):
        assert (figure.value, figure.status) == (None, p_row.close_status)
        assert figure.reason == p_row.close_reason


def test_004_SPEC_22_year_end_of_a_year_that_is_not_saved_is_missing(dataDir):
    p_company = loadYearEnd(dataDir, makeYearEndPrices())

    p_yearEnd = shares.listYearEnds(p_company, [2024])[0]
    p_adjusted = shares.adjustedYearEndPrice(p_company, 2024)

    assert (p_yearEnd.year, p_yearEnd.trade_date) == (2024, None)
    for figure in (
        p_yearEnd.price,
        p_yearEnd.shares,
        p_yearEnd.marketCap,
        p_adjusted,
    ):
        assert (figure.value, figure.status) == (None, "データ不足")
        assert figure.reason == "この年度の保存がない"


def test_004_SPEC_12_year_end_price_is_divided_by_the_later_splits(dataDir):
    # 年度末の日までの分割は終値に反映されている。後の分割だけで割る。
    p_prices = makeYearEndPrices(
        {
            date(2026, 3, 31): ("1000", "0.5"),
            date(2026, 6, 1): ("500", "0.5"),
        }
    )
    p_company = loadYearEnd(dataDir, p_prices)

    p_price, p_marketCap, p_adjusted = listYearEndFigures(p_company)

    assert p_price.value == Decimal(1000)
    assert p_marketCap.value == Decimal(2_000_000)
    assert (p_adjusted.value, p_adjusted.status) == (Decimal(500), "値あり")


def test_004_SPEC_12_split_after_the_latest_close_does_not_divide_the_price(dataDir):
    p_prices = makeYearEndPrices({date(2026, 12, 25): (None, "0.5")})
    p_company = loadYearEnd(dataDir, p_prices)

    p_figure = shares.adjustedYearEndPrice(p_company, 2025)

    assert p_figure.value == Decimal(1000)


@pytest.mark.parametrize("x_missingDay", [date(2026, 3, 30), date(2026, 3, 31)])
def test_004_SPEC_12_missing_factor_up_to_the_year_end_blocks_market_cap(
    dataDir, x_missingDay
):
    p_company = loadYearEnd(dataDir, makeYearEndPrices({x_missingDay: ("1000", None)}))

    p_figure = shares.yearEndMarketCap(p_company, 2025)

    assert (p_figure.value, p_figure.status) == (None, "データ不足")
    assert p_figure.reason == NO_FACTOR_REASON


@pytest.mark.parametrize("x_missingDay", [date(2026, 6, 1), LATEST_DAY])
def test_004_SPEC_12_missing_factor_after_the_year_end_blocks_the_adjusted_price(
    dataDir, x_missingDay
):
    p_company = loadYearEnd(dataDir, makeYearEndPrices({x_missingDay: ("1000", None)}))

    p_price, p_marketCap, p_adjusted = listYearEndFigures(p_company)

    assert (p_adjusted.value, p_adjusted.status) == (None, "データ不足")
    assert p_adjusted.reason == NO_FACTOR_REASON
    assert p_price.value == Decimal(1000)
    assert p_marketCap.value == Decimal(1_000_000)


def test_004_SPEC_12_missing_factor_before_the_period_does_not_block_year_end(dataDir):
    p_prices = makeYearEndPrices({date(2026, 3, 27): ("1000", None)})
    p_company = loadYearEnd(dataDir, p_prices)

    p_figures = listYearEndFigures(p_company)

    assert [figure.value for figure in p_figures] == [1000, 1_000_000, 1000]
