"""004: 価格の式（valuation.py）と、1社分のまとめ（evaluation.py）。"""

from contextlib import closing
from dataclasses import fields, is_dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

import pytest

from assethub import db
from assethub.data import item_result, store
from assethub.data.items import ITEMS
from assethub.evaluate import (
    evaluation,
    figures,
    indicators,
    judging,
    saved,
    shares,
    valuation,
)
from tests import evaluate_builders as builders

CODE = "80010"
OKU = 100_000_000
# 2016〜2025年度。
YEARS = tuple(range(2016, 2026))
RECENT_YEARS = YEARS[-5:]
LATEST_DAY = date(2026, 12, 24)
NO_FACTOR_REASON = "株価の調整係数がない"

# 004-AC-10-01 の会社の、毎年の値。
BASE_VALUES = {
    "net_income": 100 * OKU,
    "dividends_paid": 100 * OKU,
    "equity": 1000 * OKU,
    "cash_and_deposits": 150 * OKU,
    "securities": 50 * OKU,
    "short_term_borrowings": 100 * OKU,
    "commercial_papers": 0,
    "current_portion_of_long_term_borrowings": 0,
    "long_term_borrowings": 0,
    "bonds": 0,
    "lease_obligations": 0,
    "shares_issued": 100_000_000,
    "treasury_share_count": 0,
    # FCF は 120億円。
    "operating_cf": 150 * OKU,
    "investing_cf": -30 * OKU,
}

PRICE_FIGURES = ("conservative", "standard", "fair", "tentative", "main")


def makeProfits(x_profits, x_equity=1000, x_dividends=0):
    """YEARS の順の当期純利益（億円）から、年度ごとの値。"""
    return {
        year: {
            "net_income": profit * OKU,
            "equity": x_equity * OKU,
            "dividends_paid": x_dividends * OKU,
        }
        for year, profit in zip(YEARS, x_profits, strict=True)
    }


# 伸びは 2 の7分の1乗−1（10.4%）。
DOUBLED_PROFITS = [100] * 5 + [200] * 5


def valueSaved(
    x_dataDir,
    x_byYear=None,
    x_ruleChanges=None,
    x_years=YEARS,
    x_prices=None,
    x_rows=(),
    x_standard="日本基準",
    x_sector="卸売業",
    x_documentVersion="1.0",
):
    """x_years の年度を保存して、valueCompany の結果を返す。

    x_byYear は {年度: BASE_VALUES から変える値}。x_rows は直近の年度の行。
    """
    p_saved, p_rules = loadSaved(
        x_dataDir,
        x_byYear,
        x_ruleChanges,
        x_years,
        x_prices,
        x_rows,
        x_standard,
        x_sector,
        x_documentVersion,
    )
    with figures.exactContext():
        return valuation.valueCompany(p_saved, p_rules)


def loadSaved(
    x_dataDir,
    x_byYear=None,
    x_ruleChanges=None,
    x_years=YEARS,
    x_prices=None,
    x_rows=(),
    x_standard="日本基準",
    x_sector="卸売業",
    x_documentVersion="1.0",
):
    """x_years の年度を保存して、(SavedCompany, Rules) を返す。"""
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE, x_sector=x_sector)
        for year in x_years:
            p_values = {**BASE_VALUES, **(x_byYear or {}).get(year, {})}
            builders.saveYear(
                p_conn,
                CODE,
                date(year + 1, 3, 31),
                p_values,
                x_rows if year == x_years[-1] else (),
                x_standard,
            )
        builders.savePrices(p_conn, CODE, x_prices or [builders.buildPrice(LATEST_DAY)])
    p_rules = builders.buildRules(x_dataDir, x_ruleChanges, x_documentVersion)
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        p_saved = saved.loadCompany(p_conn, store.load_companies(p_conn), CODE)
    return p_saved, p_rules


def getValue(x_figure):
    assert x_figure.status == item_result.HAS_VALUE
    assert type(x_figure.value) is Decimal
    return x_figure.value


def getValues(x_valuation):
    return {name: getValue(getattr(x_valuation, name)) for name in PRICE_FIGURES}


def roundDown(x_value):
    return x_value.to_integral_value(rounding=ROUND_DOWN)


def test_004_AC_10_01_two_values_and_three_prices(tmp_path):
    p_result = valueSaved(tmp_path)

    p_values = getValues(p_result)
    assert p_values == {
        "conservative": Decimal(1100),
        "standard": Decimal("1558.43707"),
        "fair": Decimal("1558.43707"),
        "tentative": Decimal("1168.82780"),
        "main": Decimal(737),
    }
    # 表示の切り捨てで 736 円にならない。
    assert roundDown(p_values["main"]) == 737
    assert getValue(p_result.baseEarnings) == 100 * OKU
    assert getValue(p_result.growth) == 0


def test_004_AC_19_01_intermediate_values_are_decimal(tmp_path):
    p_result = valueSaved(tmp_path)

    assert getValue(p_result.baseEarnings) == Decimal(100 * OKU)
    assert getValue(p_result.growth) == Decimal(0)
    assert getValue(p_result.shares) == Decimal(100_000_000)
    p_rates = p_result.rates
    assert getValue(p_rates.conservativeDiscount) == Decimal("0.10")
    assert getValue(p_rates.standardDiscount) == Decimal("0.08")
    assert getValue(p_rates.conservativeTerminal) == Decimal("0.00")
    assert getValue(p_rates.standardTerminal) == Decimal("0.02")
    getValues(p_result)


def test_004_AC_25_01_price_uses_the_debt_of_merged_lines(tmp_path):
    p_docId = builders.buildDocId(CODE, date(2026, 3, 31))
    p_current = ("bonds", "short_term_borrowings")
    p_current += ("current_portion_of_long_term_borrowings",)
    p_lines = (
        ("BondsAndBorrowingsCLIFRS", 200, p_current),
        ("BondsAndBorrowingsNCLIFRS", 300, ("bonds", "long_term_borrowings")),
        ("LeaseLiabilitiesCLIFRS", 10, ()),
        ("LeaseLiabilitiesNCLIFRS", 20, ()),
    )
    p_rows = [
        builders.buildLine(
            f"jpigp_cor:{concept}", amount * OKU, p_docId, merged_items=merged
        )
        for concept, amount, merged in p_lines
    ]
    # まとめた行に隠れた個別の借入の項目は「データ不足」。
    p_hidden = dict.fromkeys(
        (*p_current, "long_term_borrowings", "commercial_papers"),
        item_result.notWritten(),
    )
    p_hidden["lease_obligations"] = item_result.notWritten()

    p_result = valueSaved(tmp_path, {2025: p_hidden}, x_rows=p_rows, x_standard="IFRS")

    # （事業の価値 1000億円＋200億円−530億円）÷1億株
    assert getValue(p_result.conservative) == Decimal(670)
    getValues(p_result)


def test_004_AC_25_03_zero_securities_is_added_as_zero(tmp_path):
    p_result = valueSaved(tmp_path, {2025: {"securities": 0}})

    assert getValue(p_result.conservative) == Decimal(1050)


def test_004_AC_10_03_growth_stops_at_the_cap_and_starts_in_year_one(tmp_path):
    # 利益の伸びは 10.4%、ROE×内部留保率は 40%。
    p_result = valueSaved(tmp_path, makeProfits(DOUBLED_PROFITS, x_equity=500))

    assert getValue(p_result.growth) == Decimal("0.10")
    # 割引率と同じ成長率。1〜10年目の現在価値はどれも基準の利益と同じになる。
    # （200億円×20＋200億円−100億円）÷1億株
    assert getValue(p_result.conservative) == Decimal(4100)


def test_004_AC_26_01_growth_is_the_lower_profit_growth(tmp_path):
    p_profits = [100] * 3 + [140] * 7
    # 直近5年は ROE 10%×内部留保率 80%＝8%。
    p_byYear = makeProfits(p_profits, x_equity=1400, x_dividends=28)

    p_result = valueSaved(tmp_path, p_byYear)

    with figures.exactContext():
        p_expected = Decimal("1.4") ** (Decimal(1) / 7) - 1
    assert getValue(p_result.growth) == p_expected
    assert getValue(p_result.baseEarnings) == 140 * OKU


def test_004_SPEC_15_growth_multiplies_average_roe_and_average_retention(tmp_path):
    p_byYear = makeProfits(DOUBLED_PROFITS, x_dividends=200)
    # 直近5年の ROE の平均は 17%、内部留保率の平均は 20%。
    p_byYear[2025] |= {"equity": 4000 * OKU, "dividends_paid": 0}

    p_result = valueSaved(tmp_path, p_byYear)

    assert getValue(p_result.growth) == Decimal("0.034")


@pytest.mark.parametrize("x_first", [(-100, -100, -100), (-100, 0, 100)])
def test_004_AC_26_02_first_average_not_positive_gives_zero_growth(tmp_path, x_first):
    p_result = valueSaved(tmp_path, makeProfits([*x_first, *[100] * 7]))

    assert getValue(p_result.growth) == 0
    getValues(p_result)


@pytest.mark.parametrize(
    ("x_profits", "x_latest"),
    [
        # 利益の伸びが負。
        ([400] * 5 + [200] * 5, {}),
        # 直近5年に赤字の年度がある。
        ([100] * 7 + [-10, 200, 200], {}),
        # 直近5年に当期純利益が0の年度がある。
        ([100] * 7 + [0, 400, 400], {}),
        # 直近5年に自己資本が0以下の年度がある。
        (DOUBLED_PROFITS, {"equity": 0}),
        # 内部留保が負（配当が利益より多い）。
        (DOUBLED_PROFITS, {"dividends_paid": 2000 * OKU}),
    ],
)
def test_004_SPEC_15_negative_or_uncomputable_growth_is_zero(
    tmp_path, x_profits, x_latest
):
    p_byYear = makeProfits(x_profits)
    p_byYear[2025] |= x_latest

    p_result = valueSaved(tmp_path, p_byYear)

    assert getValue(p_result.growth) == 0
    getValues(p_result)


def test_004_SPEC_15_loss_before_the_recent_years_keeps_growth(tmp_path):
    p_profits = [100, 100, 100, -10] + [200] * 6

    p_result = valueSaved(tmp_path, makeProfits(p_profits, x_equity=500))

    assert getValue(p_result.growth) == Decimal("0.10")


def test_004_SPEC_15_growth_from_fewer_long_years_is_marked(tmp_path):
    p_result = valueSaved(tmp_path, x_years=YEARS[-7:])

    assert p_result.growth.notes == ("7年で計算",)
    assert p_result.fair.notes == ("7年で計算",)


def test_004_SPEC_15_too_few_growth_years_is_missing(tmp_path):
    p_result = valueSaved(
        tmp_path, x_ruleChanges={"min_long_years": 8}, x_years=YEARS[-7:]
    )

    for name in ("growth", *PRICE_FIGURES):
        assert getattr(p_result, name).status == figures.MISSING
    assert getValue(p_result.baseEarnings) == 100 * OKU


@pytest.mark.parametrize(
    ("x_item", "x_year"),
    [
        ("cash_and_deposits", RECENT_YEARS[-1]),
        ("shares_issued", RECENT_YEARS[-1]),
    ],
)
@pytest.mark.parametrize(
    ("x_result", "x_status"),
    [
        (item_result.notWritten(), figures.MISSING),
        (
            item_result.ItemResult(None, item_result.NEEDS_REVIEW, "確認の理由"),
            figures.NEEDS_REVIEW,
        ),
    ],
)
def test_004_SPEC_15_input_without_value_stops_all_prices(
    tmp_path, x_item, x_year, x_result, x_status
):
    p_result = valueSaved(tmp_path, {x_year: {x_item: x_result}})

    for name in PRICE_FIGURES:
        p_figure = getattr(p_result, name)
        assert (p_figure.value, p_figure.status) == (None, x_status)
        assert [gap.year for gap in p_figure.gaps] == [x_year]


def test_004_AC_26_03_value_is_divided_by_outstanding_shares(tmp_path):
    p_result = valueSaved(tmp_path, {2025: {"treasury_share_count": 10_000_000}})

    assert getValue(p_result.shares) == 90_000_000
    # 1100億円÷9千万株
    assert getValue(p_result.conservative) == Decimal("1222.22222")


def test_004_SPEC_15_latest_shares_follow_a_later_split(tmp_path):
    p_prices = [
        builders.buildPrice(date(2026, 3, 30)),
        builders.buildPrice(date(2026, 3, 31)),
        builders.buildPrice(date(2026, 6, 1), x_factor="0.5"),
        builders.buildPrice(LATEST_DAY),
    ]

    p_result = valueSaved(tmp_path, x_prices=p_prices)

    assert getValue(p_result.shares) == 200_000_000
    assert getValue(p_result.conservative) == Decimal(550)


def test_004_SPEC_15_missing_adjustment_factor_stops_all_prices(tmp_path):
    p_prices = [
        builders.buildPrice(date(2026, 3, 30)),
        builders.buildPrice(date(2026, 3, 31)),
        builders.buildPrice(date(2026, 6, 1), x_factor=None),
        builders.buildPrice(LATEST_DAY),
    ]

    p_result = valueSaved(tmp_path, x_prices=p_prices)

    for name in ("shares", *PRICE_FIGURES):
        p_figure = getattr(p_result, name)
        assert (p_figure.status, p_figure.reason) == (
            figures.MISSING,
            NO_FACTOR_REASON,
        )
    assert getValue(p_result.baseEarnings) == 100 * OKU


def test_004_SPEC_15_years_come_from_the_price_rule(tmp_path):
    p_byYear = makeProfits(DOUBLED_PROFITS[:7] + [400] * 3, x_equity=500)
    p_rule = builders.buildPriceRule(x_baseYears=3, x_forecastYears=1)

    p_result = valueSaved(tmp_path, p_byYear, x_ruleChanges={"B-501": p_rule})

    assert getValue(p_result.baseEarnings) == 400 * OKU
    # 1年だけ伸ばすと事業の価値は利益の11倍。（4400億円＋100億円）÷1億株
    assert getValue(p_result.conservative) == Decimal(4500)


def test_004_SPEC_15_each_value_stops_at_its_own_growth_cap(tmp_path):
    p_conservative = (
        "{discount_rate: 0.10, bond_spread: 0.04, growth_cap: 0.00, "
        "terminal_growth: 0.00}"
    )
    p_rule = builders.buildPriceRule(x_conservative=p_conservative)

    p_result = valueSaved(
        tmp_path,
        makeProfits(DOUBLED_PROFITS, x_equity=500),
        x_ruleChanges={"B-501": p_rule},
    )

    # （200億円÷0.10＋200億円−100億円）÷1億株
    assert getValue(p_result.conservative) == Decimal(2100)
    # 出す g1 は、適正価格（標準の価値）に使った値。
    assert getValue(p_result.growth) == Decimal("0.10")


def getDiscounts(x_valuation):
    p_rates = x_valuation.rates
    return (
        getValue(p_rates.conservativeDiscount),
        getValue(p_rates.standardDiscount),
    )


def makeYieldRule(x_value, x_date="2026-12-25"):
    return {"bond_yield": f"{{value: {x_value}, date: {x_date}}}"}


def priceAt(x_close):
    return [builders.buildPrice(LATEST_DAY, x_close=x_close)]


def assertNoZone(x_valuation, x_reason):
    assert (x_valuation.zone, x_valuation.zoneRule) == (None, None)
    assert x_valuation.zoneReason == x_reason


def assertPricesStopped(x_valuation, x_status, x_reason):
    for name in PRICE_FIGURES:
        p_figure = getattr(x_valuation, name)
        assert (p_figure.value, p_figure.status) == (None, x_status)
        assert p_figure.reason == x_reason


def test_004_AC_29_01_yield_keeps_the_table_rates_and_is_shown(tmp_path):
    p_result = valueSaved(tmp_path, x_ruleChanges=makeYieldRule("0.02"))

    assert getDiscounts(p_result) == (Decimal("0.10"), Decimal("0.08"))
    assert getValue(p_result.rates.bondYield) == Decimal("0.02")
    assert p_result.rates.bondDate == "2026-12-25"
    assert getValue(p_result.fair) == Decimal("1558.43707")


@pytest.mark.parametrize(
    ("x_yield", "x_conservative", "x_standard"),
    [("0.06", "0.10", "0.08"), ("0.07", "0.11", "0.09")],
)
def test_004_AC_29_02_high_yield_raises_the_discount_rates(
    tmp_path, x_yield, x_conservative, x_standard
):
    p_result = valueSaved(tmp_path, x_ruleChanges=makeYieldRule(x_yield))

    assert getDiscounts(p_result) == (Decimal(x_conservative), Decimal(x_standard))


def test_004_AC_29_02_raised_rates_are_used_for_the_values(tmp_path):
    p_result = valueSaved(tmp_path, x_ruleChanges=makeYieldRule("0.07"))

    # 成長なしの保守的な価値は（100億円÷0.11＋200億円−100億円）÷1億株
    assert getValue(p_result.conservative) == Decimal("1009.09091")


def test_004_AC_29_03_missing_yield_uses_the_table_rates(tmp_path):
    p_result = valueSaved(tmp_path)

    assert [
        roundDown(getValue(x_figure))
        for x_figure in (p_result.fair, p_result.tentative, p_result.main)
    ] == [1558, 1168, 737]
    assert getDiscounts(p_result) == (Decimal("0.10"), Decimal("0.08"))
    p_yield = p_result.rates.bondYield
    assert (p_yield.value, p_yield.status, p_yield.reason) == (
        None,
        figures.MISSING,
        "利回りが未入力",
    )
    assert p_result.rates.bondDate is None


def test_004_AC_29_05_written_yield_is_not_marked_as_missing(tmp_path):
    p_result = valueSaved(tmp_path, x_ruleChanges=makeYieldRule("0.02", ""))

    p_yield = p_result.rates.bondYield
    assert (p_yield.status, p_yield.reason) == (item_result.HAS_VALUE, None)
    assert p_result.rates.bondDate is None


def test_004_SPEC_18_negative_yield_uses_the_table_rates(tmp_path):
    p_result = valueSaved(tmp_path, x_ruleChanges=makeYieldRule("-0.001"))

    assert getValue(p_result.rates.bondYield) == Decimal("-0.001")
    assert getDiscounts(p_result) == (Decimal("0.10"), Decimal("0.08"))
    assert getValue(p_result.fair) == Decimal("1558.43707")


def test_004_AC_29_04_unreadable_yield_stops_only_the_price(tmp_path):
    p_reason = "ルールを読み取れない（context/rules-params.yaml、B-501）"
    p_saved, p_rules = loadSaved(tmp_path, x_ruleChanges=makeYieldRule("二"))

    with figures.exactContext():
        p_result = valuation.valueCompany(p_saved, p_rules)
        p_judgements = judging.judgeCompany(p_saved, p_rules, None)

    assertPricesStopped(p_result, figures.UNREADABLE_RULE, p_reason)
    assertNoZone(p_result, p_reason)
    assert p_result.rates.bondYield.status == figures.UNREADABLE_RULE
    assert p_result.rates.standardDiscount.status == figures.UNREADABLE_RULE
    assert getValue(p_result.baseEarnings) == 100 * OKU
    assert figures.UNREADABLE_RULE not in {
        x_judgement.status for x_judgement in p_judgements
    }


def test_004_AC_04_02_unreadable_discount_rate_stops_the_prices(tmp_path):
    p_reason = "ルールを読み取れない（context/rules-params.yaml、B-501）"
    p_conservative = (
        "{discount_rate: 十, bond_spread: 0.04, growth_cap: 0.10, "
        "terminal_growth: 0.00}"
    )
    p_rule = builders.buildPriceRule(x_conservative=p_conservative)

    p_result = valueSaved(tmp_path, x_ruleChanges={"B-501": p_rule})

    assertPricesStopped(p_result, figures.UNREADABLE_RULE, p_reason)
    assertNoZone(p_result, p_reason)
    for x_figure in (
        p_result.baseEarnings,
        p_result.growth,
        p_result.rates.conservativeDiscount,
        p_result.rates.standardTerminal,
    ):
        assert (x_figure.value, x_figure.status) == (None, figures.UNREADABLE_RULE)


@pytest.mark.parametrize("x_key", ["long_years", "min_long_years", "average_years"])
def test_004_SPEC_19_unreadable_common_years_stop_the_prices(tmp_path, x_key):
    p_reason = f"ルールを読み取れない（context/rules-params.yaml、common.{x_key}）"

    p_result = valueSaved(tmp_path, x_ruleChanges={x_key: "未定"})

    assertPricesStopped(p_result, figures.UNREADABLE_RULE, p_reason)
    assertNoZone(p_result, p_reason)
    assert p_result.growth.status == figures.UNREADABLE_RULE
    assert getValue(p_result.baseEarnings) == 100 * OKU


@pytest.mark.parametrize(
    ("x_options", "x_reason"),
    [
        (
            {"x_ruleChanges": {"excluded_sectors": "銀行業"}},
            "ルールを読み取れない（context/rules-params.yaml、B-306）",
        ),
        (
            {"x_documentVersion": None},
            "版を読み取れない（context/buffett-analysis.md）",
        ),
    ],
)
def test_004_SPEC_19_unreadable_sectors_or_document_stop_the_prices(
    tmp_path, x_options, x_reason
):
    p_result = valueSaved(tmp_path, **x_options)

    assertPricesStopped(p_result, figures.UNREADABLE_RULE, x_reason)
    assertNoZone(p_result, x_reason)


@pytest.mark.parametrize("x_sector", ["銀行業", "保険業"])
def test_004_SPEC_13_excluded_sector_has_no_price(tmp_path, x_sector):
    p_result = valueSaved(tmp_path, x_sector=x_sector)

    assertPricesStopped(p_result, figures.EXCLUDED, None)
    assertNoZone(p_result, figures.EXCLUDED)
    assert p_result.baseEarnings.status == figures.EXCLUDED
    assert p_result.growth.status == figures.EXCLUDED


def test_004_SPEC_13_other_financing_business_is_not_excluded(tmp_path):
    p_result = valueSaved(tmp_path, x_sector="その他金融業")

    assert getValue(p_result.fair) == Decimal("1558.43707")
    assert p_result.zone == "買い"


@pytest.mark.parametrize(
    ("x_close", "x_zone", "x_rule"),
    [
        ("737", "強い買い", "B-502"),
        ("738", "買い", "B-504"),
        ("1168", "買い", "B-504"),
        ("1169", "ウォッチ", "B-505"),
        ("1558", "ウォッチ", "B-505"),
        ("1559", "見送り", "B-506"),
    ],
)
def test_004_AC_20_02_zone_boundaries(tmp_path, x_close, x_zone, x_rule):
    p_result = valueSaved(tmp_path, x_prices=priceAt(x_close))

    assert (p_result.zone, p_result.zoneRule) == (x_zone, x_rule)
    assert p_result.zoneReason is None


def test_004_AC_20_01_price_between_main_and_tentative_is_buy(tmp_path):
    p_result = valueSaved(tmp_path, x_prices=priceAt("1000"))

    assert p_result.zone == "買い"


@pytest.mark.parametrize(
    ("x_close", "x_zone"), [("1168.5", "買い"), ("1168.9", "ウォッチ")]
)
def test_004_AC_31_03_zone_compares_the_value_before_truncation(
    tmp_path, x_close, x_zone
):
    p_result = valueSaved(tmp_path, x_prices=priceAt(x_close))

    assert roundDown(getValue(p_result.tentative)) == 1168
    assert p_result.zone == x_zone


@pytest.mark.parametrize(
    ("x_saved", "x_status"),
    [
        (item_result.notWritten(), figures.MISSING),
        (
            item_result.ItemResult(None, item_result.NEEDS_REVIEW, "確認の理由"),
            figures.NEEDS_REVIEW,
        ),
    ],
)
def test_004_AC_20_03_no_zone_when_the_price_has_no_value(tmp_path, x_saved, x_status):
    p_result = valueSaved(tmp_path, {2025: {"cash_and_deposits": x_saved}})

    assertNoZone(p_result, x_status)


@pytest.mark.parametrize(
    "x_item", ["securities", "short_term_borrowings"], ids=["AC_25_02", "AC_10_02"]
)
def test_004_AC_10_02_004_AC_25_02_missing_part_is_named(tmp_path, x_item):
    p_result = valueSaved(tmp_path, {2025: {x_item: item_result.notWritten()}})

    for name in PRICE_FIGURES:
        p_figure = getattr(p_result, name)
        assert (p_figure.value, p_figure.status) == (None, figures.MISSING)
        assert [(x_gap.label, x_gap.year) for x_gap in p_figure.gaps] == [
            (ITEMS[x_item].label, 2025)
        ]
    assertNoZone(p_result, figures.MISSING)


def test_004_AC_27_02_zero_base_earnings_is_uncomputable(tmp_path):
    p_byYear = {year: {"net_income": 0} for year in RECENT_YEARS}

    p_result = valueSaved(tmp_path, p_byYear)

    assert getValue(p_result.baseEarnings) == 0
    for name in ("fair", "tentative", "main"):
        p_figure = getattr(p_result, name)
        assert (p_figure.value, p_figure.status, p_figure.reason) == (
            None,
            figures.UNCOMPUTABLE,
            "基準オーナー収益が0以下",
        )
    assertNoZone(p_result, figures.UNCOMPUTABLE)


@pytest.mark.parametrize(
    ("x_profit", "x_cash"),
    [
        # 現金が借金より多いので、標準の価値は正。
        (0, 150 * OKU),
        (-10 * OKU, 5000 * OKU),
        # 標準の価値も負。
        (-10 * OKU, 0),
    ],
)
def test_004_AC_27_02_no_safety_margin_without_base_earnings(
    tmp_path, x_profit, x_cash
):
    p_byYear = {year: {"net_income": x_profit} for year in RECENT_YEARS}
    p_byYear[2025]["cash_and_deposits"] = x_cash

    p_result = valueSaved(tmp_path, p_byYear)

    assertState(p_result.safetyMargin, figures.UNCOMPUTABLE, "基準オーナー収益が0以下")


@pytest.mark.parametrize(
    "x_debt",
    [
        # 保守的の価値だけが0以下（事業の価値 1000億円＋200億円）。
        1200 * OKU,
        # 2つの価値とも0以下。
        5000 * OKU,
    ],
)
def test_004_SPEC_17_value_not_positive_is_uncomputable(tmp_path, x_debt):
    p_result = valueSaved(tmp_path, {2025: {"short_term_borrowings": x_debt}})

    assert getValue(p_result.conservative) <= 0
    for name in ("fair", "tentative", "main"):
        p_figure = getattr(p_result, name)
        assert (p_figure.value, p_figure.status, p_figure.reason) == (
            None,
            figures.UNCOMPUTABLE,
            "1株の価値が0以下",
        )
    assertNoZone(p_result, figures.UNCOMPUTABLE)


@pytest.mark.parametrize(
    "x_debt",
    [
        # 保守的の価値だけが0以下で、標準の価値は正。
        1200 * OKU,
        # 2つの価値とも0以下。
        5000 * OKU,
    ],
)
def test_004_AC_27_02_no_safety_margin_of_a_value_not_positive(tmp_path, x_debt):
    p_result = valueSaved(tmp_path, {2025: {"short_term_borrowings": x_debt}})

    assertState(p_result.safetyMargin, figures.UNCOMPUTABLE, "1株の価値が0以下")


# 年度末の株価。YEARS の順に 100円〜1000円。
YEAR_END_CLOSES = tuple(str(100 * step) for step in range(1, 11))


def makeHistoryPrices(x_closes=YEAR_END_CLOSES, x_latestClose="1000"):
    """直近の年度から順にさかのぼる年度末の株価と、最新の株価。

    x_closes は古い順。1株1億株なので、時価総額は「終値」億円になる。
    """
    p_years = YEARS[-len(x_closes) :]
    p_prices = [
        builders.buildPrice(date(year + 1, 3, 31), x_close=close)
        for year, close in zip(p_years, x_closes, strict=True)
    ]
    return [*p_prices, builders.buildPrice(LATEST_DAY, x_close=x_latestClose)]


def listCurrents(x_valuation):
    p_multiples = x_valuation.multiples
    return (p_multiples.per, p_multiples.pbr, p_multiples.fcfYield)


def getDifferences(x_valuation):
    return [getValue(multiple.difference) for multiple in listCurrents(x_valuation)]


def assertState(x_figure, x_status, x_reason=None):
    assert (x_figure.value, x_figure.status) == (None, x_status)
    if x_reason is not None:
        assert x_figure.reason == x_reason


def test_004_SPEC_15_market_cap_multiples_and_safety_margin(tmp_path):
    p_result = valueSaved(tmp_path, x_prices=priceAt("800"))

    assert getValue(p_result.marketCap) == 800 * OKU
    p_multiples = p_result.multiples
    assert getValue(p_multiples.per.current) == 8
    assert getValue(p_multiples.pbr.current) == Decimal("0.8")
    assert getValue(p_multiples.fcfYield.current) == Decimal("0.15")
    assert getValue(p_multiples.oeYield.current) == Decimal("0.125")
    # OE利回りには過去の水準との差がない。
    assert p_multiples.oeYield.difference is None
    with figures.exactContext():
        p_value = Decimal("1558.43707")
        p_expected = (p_value - 800) / p_value
    assert getValue(p_result.safetyMargin) == p_expected


def test_004_SPEC_15_safety_margin_is_negative_above_the_value(tmp_path):
    p_result = valueSaved(tmp_path, x_prices=priceAt("2000"))

    assert getValue(p_result.safetyMargin) < 0


def test_004_SPEC_12_market_cap_uses_shares_after_a_split(tmp_path):
    p_prices = [
        builders.buildPrice(date(2026, 3, 30)),
        builders.buildPrice(date(2026, 3, 31)),
        builders.buildPrice(date(2026, 6, 1), x_factor="0.5"),
        builders.buildPrice(LATEST_DAY, x_close="500"),
    ]

    p_result = valueSaved(tmp_path, x_prices=p_prices)

    assert getValue(p_result.marketCap) == 1000 * OKU


def test_004_SPEC_15_difference_from_the_median_of_year_ends(tmp_path):
    p_result = valueSaved(tmp_path, x_prices=makeHistoryPrices())

    # PER の中央値は 5.5 倍、PBR は 0.55 倍、FCF利回りは 22%。
    assert getDifferences(p_result) == [
        Decimal("4.5"),
        Decimal("0.45"),
        Decimal("-0.10"),
    ]
    for p_multiple in listCurrents(p_result):
        assert p_multiple.difference.notes == ()


@pytest.mark.parametrize("x_count", [5, 9])
def test_004_SPEC_15_difference_from_fewer_years_is_marked(tmp_path, x_count):
    p_prices = makeHistoryPrices(YEAR_END_CLOSES[-x_count:])

    p_result = valueSaved(tmp_path, x_prices=p_prices)

    for p_multiple in listCurrents(p_result):
        getValue(p_multiple.difference)
        assert p_multiple.difference.notes == (f"{x_count}年で計算",)


def test_004_SPEC_15_difference_from_four_years_is_missing(tmp_path):
    p_prices = makeHistoryPrices(YEAR_END_CLOSES[-4:])

    p_result = valueSaved(tmp_path, x_prices=p_prices)

    for p_multiple in listCurrents(p_result):
        getValue(p_multiple.current)
        assertState(p_multiple.difference, figures.MISSING, "値のある年度が5未満")


def test_004_SPEC_15_years_with_a_denominator_not_positive_are_dropped(tmp_path):
    p_byYear = {
        2016: {"net_income": 0},
        2017: {"equity": -1},
        # FCF が負の年度は、分母ではないので残る。
        2018: {"investing_cf": -300 * OKU},
    }

    p_result = valueSaved(tmp_path, p_byYear, x_prices=makeHistoryPrices())

    p_multiples = p_result.multiples
    assert p_multiples.per.difference.notes == ("9年で計算",)
    assert p_multiples.pbr.difference.notes == ("9年で計算",)
    assert p_multiples.fcfYield.difference.notes == ()
    # 2017〜2025年度の PER の中央値は 6 倍。
    assert getValue(p_multiples.per.difference) == 4


def test_004_SPEC_15_latest_loss_makes_per_uncomputable(tmp_path):
    p_byYear = {2025: {"net_income": -1 * OKU, "equity": 0}}

    p_result = valueSaved(tmp_path, p_byYear, x_prices=makeHistoryPrices())

    p_multiples = p_result.multiples
    for p_multiple in (p_multiples.per, p_multiples.pbr):
        assertState(p_multiple.current, figures.UNCOMPUTABLE, "分母が0以下")
        assertState(p_multiple.difference, figures.UNCOMPUTABLE)


def test_004_SPEC_15_missing_shares_leave_the_numbers_missing(tmp_path):
    p_byYear = {2025: {"treasury_share_count": item_result.notWritten()}}

    p_result = valueSaved(tmp_path, p_byYear, x_prices=makeHistoryPrices())

    assertState(p_result.marketCap, figures.MISSING)
    assertState(p_result.safetyMargin, figures.MISSING)
    assertState(p_result.multiples.oeYield.current, figures.MISSING)
    for p_multiple in listCurrents(p_result):
        assertState(p_multiple.current, figures.MISSING)
        assertState(p_multiple.difference, figures.MISSING)


def test_004_SPEC_18_oe_yield_spread_over_the_bond_yield(tmp_path):
    p_result = valueSaved(
        tmp_path, x_ruleChanges=makeYieldRule("0.02"), x_prices=priceAt("2000")
    )

    assert getValue(p_result.multiples.oeYield.current) == Decimal("0.05")
    assert getValue(p_result.oeYieldSpread) == Decimal("0.03")


def test_004_AC_29_03_oe_yield_spread_is_missing_without_the_yield(tmp_path):
    p_result = valueSaved(tmp_path)

    getValue(p_result.multiples.oeYield.current)
    assertState(p_result.oeYieldSpread, figures.MISSING, "利回りが未入力")


def test_004_SPEC_18_unreadable_yield_stops_only_the_comparison(tmp_path):
    p_reason = "ルールを読み取れない（context/rules-params.yaml、B-501）"

    p_result = valueSaved(tmp_path, x_ruleChanges=makeYieldRule("二"))

    assertState(p_result.oeYieldSpread, figures.UNREADABLE_RULE, p_reason)
    assertState(p_result.safetyMargin, figures.UNREADABLE_RULE, p_reason)
    getValue(p_result.multiples.oeYield.current)
    getValue(p_result.marketCap)


def test_004_SPEC_15_unreadable_price_rule_stops_the_numbers_using_it(tmp_path):
    p_reason = "ルールを読み取れない（context/rules-params.yaml、B-501）"

    p_result = valueSaved(tmp_path, x_ruleChanges={"B-501": "未定"})

    for p_figure in (
        p_result.safetyMargin,
        p_result.multiples.oeYield.current,
        p_result.oeYieldSpread,
    ):
        assertState(p_figure, figures.UNREADABLE_RULE, p_reason)
    for p_multiple in listCurrents(p_result):
        getValue(p_multiple.current)


@pytest.mark.parametrize("x_key", ["long_years", "min_long_years"])
def test_004_SPEC_15_unreadable_long_years_stop_the_difference(tmp_path, x_key):
    p_reason = f"ルールを読み取れない（context/rules-params.yaml、common.{x_key}）"

    p_result = valueSaved(
        tmp_path, x_ruleChanges={x_key: "未定"}, x_prices=makeHistoryPrices()
    )

    for p_multiple in listCurrents(p_result):
        getValue(p_multiple.current)
        assertState(p_multiple.difference, figures.UNREADABLE_RULE, p_reason)
    getValue(p_result.marketCap)


def test_004_SPEC_15_excluded_company_has_multiples_but_no_oe_yield(tmp_path):
    p_result = valueSaved(tmp_path, x_sector="銀行業", x_prices=makeHistoryPrices())

    getValue(p_result.marketCap)
    for p_multiple in listCurrents(p_result):
        getValue(p_multiple.current)
        getValue(p_multiple.difference)
    for p_figure in (
        p_result.safetyMargin,
        p_result.multiples.oeYield.current,
        p_result.oeYieldSpread,
    ):
        assertState(p_figure, figures.EXCLUDED)


def evaluateSaved(x_dataDir, x_peerMedians=None, **x_options):
    """loadSaved と同じ保存をして、evaluateCompany の結果を返す。"""
    p_saved, p_rules = loadSaved(x_dataDir, **x_options)
    return evaluation.evaluateCompany(p_saved, p_rules, x_peerMedians)


# 中の値をたどるときの、それ以上分けない型。float は入れない。
LEAF_TYPES = (str, int, Decimal, date, type(None))


def listLeaves(x_value):
    """中の値を全部たどって返す。知らない型は、たどり漏れになるので失敗にする。"""
    if is_dataclass(x_value):
        p_children = [getattr(x_value, field.name) for field in fields(x_value)]
    elif isinstance(x_value, dict):
        p_children = [*x_value.keys(), *x_value.values()]
    elif isinstance(x_value, (tuple, list, set, frozenset)):
        p_children = list(x_value)
    else:
        assert isinstance(x_value, LEAF_TYPES), type(x_value)
        return [x_value]
    return [leaf for child in p_children for leaf in listLeaves(child)]


@pytest.mark.parametrize("x_sector", ["銀行業", "保険業"])
def test_004_AC_08_01_excluded_company_is_evaluated_as_excluded(tmp_path, x_sector):
    # 失敗（CompanyFailure）にならず、結果が返る。
    p_result = evaluateSaved(tmp_path, x_sector=x_sector, x_prices=makeHistoryPrices())

    assert p_result.isExcluded
    assert len(p_result.judgements) == 28
    assert {x_judgement.status for x_judgement in p_result.judgements} == {
        figures.EXCLUDED
    }
    assert p_result.total.status == figures.EXCLUDED
    p_valuation = p_result.valuation
    assertPricesStopped(p_valuation, figures.EXCLUDED, None)
    assertNoZone(p_valuation, figures.EXCLUDED)


def test_004_SPEC_13_excluded_company_keeps_the_item_six_numbers(tmp_path):
    p_result = evaluateSaved(tmp_path, x_sector="銀行業")

    p_indicators = p_result.indicators
    assert getValue(p_indicators.averageReturnOnEquity) == Decimal("0.1")
    assert getValue(p_indicators.ownerEarnings) == 100 * OKU
    assert [getValue(figure) for _, figure in p_indicators.returnsOnEquity.points] == [
        Decimal("0.1")
    ] * 5
    assertState(p_result.valuation.baseEarnings, figures.EXCLUDED)
    assertState(p_result.valuation.growth, figures.EXCLUDED)
    # 1ドル・テストは CF-4 の値を使う。
    p_dollarTest = next(
        x_judgement
        for x_judgement in p_result.judgements
        if x_judgement.rule_id == "CF-4"
    )
    assert (p_dollarTest.status, p_dollarTest.result) == (figures.EXCLUDED, None)


@pytest.mark.parametrize(
    "x_options",
    [
        {},
        {"x_sector": "その他金融業"},
        # 対象外の業種の一覧を読めないときは、対象外とは決めない。
        {"x_sector": "銀行業", "x_ruleChanges": {"excluded_sectors": "銀行業"}},
    ],
)
def test_004_SPEC_13_company_is_not_marked_as_excluded(tmp_path, x_options):
    p_result = evaluateSaved(tmp_path, **x_options)

    assert not p_result.isExcluded


@pytest.mark.parametrize("x_sector", ["卸売業", "銀行業"])
def test_004_AC_19_01_evaluation_holds_no_float(tmp_path, x_sector):
    p_prices = makeHistoryPrices()
    p_prices.insert(-1, builders.buildPrice(date(2026, 6, 1), x_factor="0.5"))

    p_result = evaluateSaved(
        tmp_path,
        x_sector=x_sector,
        x_prices=p_prices,
        x_ruleChanges=makeYieldRule("0.02"),
    )

    p_leaves = listLeaves(p_result)
    assert [leaf for leaf in p_leaves if isinstance(leaf, float)] == []
    assert any(isinstance(leaf, Decimal) for leaf in p_leaves)


def test_004_AC_19_01_evaluation_matches_hand_calculation(tmp_path):
    p_result = evaluateSaved(tmp_path)

    assert getValues(p_result.valuation) == {
        "conservative": Decimal(1100),
        "standard": Decimal("1558.43707"),
        "fair": Decimal("1558.43707"),
        "tentative": Decimal("1168.82780"),
        "main": Decimal(737),
    }
    # 有利子負債 100億円÷FCF 120億円。有効桁34で割る。
    assert getValue(p_result.indicators.debtToFreeCashFlow) == Decimal(
        "0.8333333333333333333333333333333333"
    )


def test_004_SPEC_29_evaluation_puts_the_calculations_together(tmp_path):
    p_saved, p_rules = loadSaved(tmp_path, x_prices=makeHistoryPrices())
    p_years = tuple(range(2021, 2026))
    p_medians = {
        year: judging.PeerMedian(Decimal("0.5"), frozenset((CODE, "80020")))
        for year in p_years
    }

    p_result = evaluation.evaluateCompany(p_saved, p_rules, p_medians)

    with figures.exactContext():
        p_judgements = judging.judgeCompany(p_saved, p_rules, p_medians)
        assert p_result.judgements == p_judgements
        assert p_result.total == judging.judgeTotal(p_judgements, p_rules)
        assert p_result.indicators == indicators.buildIndicators(p_saved, p_rules)
        assert p_result.valuation == valuation.valueCompany(p_saved, p_rules)
    assert p_result.saved == p_saved


def test_004_SPEC_29_used_years_are_the_latest_ten_saved_years(tmp_path):
    # 2014、2015年度は古すぎる。2020年度は保存がない。
    p_years = (2014, 2015, 2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025)

    p_result = evaluateSaved(tmp_path, x_years=p_years)

    assert p_result.usedYears == (2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025)


def test_004_SPEC_29_used_years_are_all_saved_years_without_the_rule(tmp_path):
    p_years = (2014, 2015, *YEARS)

    p_result = evaluateSaved(
        tmp_path, x_years=p_years, x_ruleChanges={"long_years": "未定"}
    )

    assert p_result.usedYears == p_years


def test_004_SPEC_29_derived_values_year_ends_and_splits(tmp_path):
    p_prices = makeHistoryPrices()
    p_prices.insert(-1, builders.buildPrice(date(2026, 6, 1), x_factor="0.5"))

    p_result = evaluateSaved(tmp_path, x_prices=p_prices)

    p_derived = p_result.derivedValues
    assert [(x_series.label, x_series.unit) for x_series in p_derived] == [
        ("有利子負債", figures.YEN),
        ("長期の有利子負債", figures.YEN),
        ("棚卸資産", figures.YEN),
        ("支払利息", figures.YEN),
    ]
    with figures.exactContext():
        for x_series, p_calculate in zip(
            p_derived,
            (
                saved.totalDebt,
                saved.longTermDebt,
                saved.inventories,
                saved.interestExpense,
            ),
            strict=True,
        ):
            assert x_series.points == tuple(
                (year, p_calculate(p_result.saved, year)) for year in YEARS
            )
        assert p_result.yearEnds == tuple(shares.listYearEnds(p_result.saved, YEARS))
    # 出どころ（元の行）が残る。
    assert p_derived[0].points[-1][1].sources
    assert p_result.splits == (shares.Split(date(2026, 6, 1), Decimal("2.00000")),)


@pytest.mark.parametrize(
    ("x_item", "x_year"),
    [
        ("net_income", RECENT_YEARS[0]),
        ("equity", RECENT_YEARS[1]),
        ("dividends_paid", RECENT_YEARS[2]),
    ],
)
def test_004_SPEC_15_averages_use_the_years_with_values(tmp_path, x_item, x_year):
    p_result = valueSaved(tmp_path, {x_year: {x_item: item_result.notWritten()}})

    for name in PRICE_FIGURES:
        p_figure = getattr(p_result, name)
        assert p_figure.status == figures.HAS_VALUE
        assert "4年で計算" in p_figure.notes


def test_004_SPEC_15_one_year_gives_prices_without_growth(tmp_path):
    p_result = valueSaved(
        tmp_path, x_ruleChanges={"min_long_years": 1}, x_years=YEARS[-1:]
    )

    assert p_result.growth.value == 0
    assert p_result.growth.notes == ("1年分では利益の伸びを出せない",)
    for name in PRICE_FIGURES:
        p_figure = getattr(p_result, name)
        assert p_figure.status == figures.HAS_VALUE
        assert "1年で計算" in p_figure.notes
