"""004: 保存データから取る値と、その値の状態を引き継ぐ計算。"""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, getcontext

from assethub.data import item_result
from assethub.evaluate import figures, rules

PERIOD_END = date(2026, 3, 31)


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
