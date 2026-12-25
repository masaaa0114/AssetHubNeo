"""004: 価格の式（valuation.py）。"""

from contextlib import closing
from datetime import date
from decimal import ROUND_DOWN, Decimal

import pytest

from assethub import db
from assethub.data import item_result, store
from assethub.evaluate import figures, saved, valuation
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
):
    """x_years の年度を保存して、valueCompany の結果を返す。

    x_byYear は {年度: BASE_VALUES から変える値}。x_rows は直近の年度の行。
    """
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE)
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
    p_rules = builders.buildRules(x_dataDir, x_ruleChanges)
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        p_saved = saved.loadCompany(p_conn, store.load_companies(p_conn), CODE)
    with figures.exactContext():
        return valuation.valueCompany(p_saved, p_rules)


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
        ("net_income", RECENT_YEARS[0]),
        ("equity", RECENT_YEARS[1]),
        ("dividends_paid", RECENT_YEARS[2]),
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
