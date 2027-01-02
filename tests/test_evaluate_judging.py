"""004: 判定（judging.py）。"""

from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

from assethub import db
from assethub.data import item_result, store
from assethub.evaluate import figures, judging, saved
from tests import evaluate_builders as builders

CODE = "80010"
YEAR = 2025
YEARS = (2021, 2022, 2023, 2024, 2025)
OPERATING_SECTION = "jppfs_cor:NetCashProvidedByUsedInOperatingActivities"
PEER_CODE = "80020"
OTHER_CODE = "80030"
NOT_JUDGED_REASON = "同じ業種の指定がない"
BS_IDS = ["BS-1", "BS-2", "BS-3", "BS-4", "BS-5", "BS-6", "BS-7", "BS-8"]
BS_IDS += ["BS-9", "BS-10", "BS-11", "BS-12", "BS-13", "BS-14"]
PL_IDS = ["PL-1", "PL-2", "PL-3", "PL-4", "PL-5", "PL-6", "PL-7", "PL-8"]
RULE_IDS = [*BS_IDS, *PL_IDS, "CF-1", "CF-2", "CF-3", "CF-4", "CF-5", "CF-6"]
# 数字だけを出す項目。CF-6 は使う年度が長いので別に確かめる。
SHOWN_IDS = ("BS-4", "BS-7", "BS-8", "PL-3", "CF-5")
NUMBER_IDS = (*SHOWN_IDS, "CF-6")
# 10年で見る項目。CF-4 は年度末ごとの株価が要るので、別に確かめる。
LONG_IDS = ("BS-3", "BS-6", "BS-12", "PL-7", "CF-2")
LONG_YEARS = tuple(range(2016, 2026))
INVENTORY_NOTE = "棚卸資産の行を使った"
OKU = 100_000_000
# 有利子負債の6項目がすべて 0。
NO_DEBT = {
    "short_term_borrowings": 0,
    "commercial_papers": 0,
    "current_portion_of_long_term_borrowings": 0,
    "long_term_borrowings": 0,
    "bonds": 0,
    "lease_obligations": 0,
}

# どの項目も目安を満たす値。
VALUES = {
    "cash_and_deposits": 300,
    "securities": 100,  # BS-1 は 400÷300
    "short_term_borrowings": 50,
    "commercial_papers": 0,
    "current_portion_of_long_term_borrowings": 50,
    "long_term_borrowings": 100,
    "bonds": 100,  # BS-9 は 200÷250
    "lease_obligations": 0,
    "capex": -200,  # BS-5 は 200÷300
    "property_plant_equipment": 700,
    "total_liabilities": 500,
    "net_assets": 900,
    "treasury_shares": -100,  # BS-10 は 500÷1000
    "equity": 1000,  # ROE は 0.25
    "net_sales": 1000,
    "trade_receivables": 100,  # BS-2 の比率は 0.1
    "gross_profit": 500,  # PL-1 は 0.5
    "sga_expenses": 100,  # PL-2 は 0.2
    "depreciation": 20,  # PL-4 は 0.04
    "operating_income": 300,
    "interest_expense": 30,  # PL-5 は 0.1
    "net_income": 250,  # PL-6 は 0.25
    "operating_cf": 300,  # CF-3 は 1.2
    "finished_goods": 60,  # BS-3 の棚卸資産は 100
    "work_in_process": 30,
    "raw_materials": 10,
    "retained_earnings": 600,  # BS-12 は減った年がない
    "eps": 25,
    "goodwill": 100,  # BS-6 は増えた年がない
    "total_assets": 1400,
    "has_preferred_shares": "なし",
    "has_subordinated_bonds": "なし",
    "extraordinary_loss": 5,  # PL-8 は 0.02
    "income_before_tax": 250,
    "current_assets": 600,  # BS-4 は 600÷200
    "current_liabilities": 200,
    "intangible_assets": 50,  # BS-7
    "rd_expenses": 25,  # PL-3 は 25÷500。BS-8 は 100÷200
}


def buildYears(x_changesByYear=None, x_years=YEARS, x_values=VALUES):
    """{年度: 値}。x_changesByYear は {年度: 変える値}。値が None の項目は書かない。"""
    p_changesByYear = x_changesByYear or {}
    p_years = {}
    for year in x_years:
        p_values = {**x_values, **p_changesByYear.get(year, {})}
        p_years[year] = {
            key: value for key, value in p_values.items() if value is not None
        }
    return p_years


def addBondRow(x_values, x_rows, x_docId):
    """社債の値は行から作られるので、社債の行がなければ固定負債の行を足す。"""
    p_amount = x_values.get("bonds")
    if not p_amount or any("Bonds" in row.concept for row in x_rows):
        return x_rows
    p_row = builders.buildLine("jppfs_cor:BondsPayable", p_amount, x_docId)
    return [*x_rows, p_row]


def judge(
    x_dataDir,
    x_valuesByYear,
    x_changes=None,
    x_rowsByYear=None,
    x_prices=None,
    x_sector="卸売業",
    x_documentVersion="1.0",
):
    """保存して judgeCompany を呼び、{番号: Judgement} を返す。"""
    p_rowsByYear = x_rowsByYear or {}
    p_prices = x_prices or [builders.buildPrice(date(2026, 3, 31))]
    with builders.openSavedDb(x_dataDir) as p_conn:
        builders.saveCompany(p_conn, CODE, x_sector=x_sector)
        for year, values in x_valuesByYear.items():
            p_periodEnd = date(year + 1, 3, 31)
            p_rows = addBondRow(
                values,
                p_rowsByYear.get(year, ()),
                builders.buildDocId(CODE, p_periodEnd),
            )
            builders.saveYear(p_conn, CODE, p_periodEnd, values, p_rows)
        builders.savePrices(p_conn, CODE, p_prices)
    p_rules = builders.buildRules(x_dataDir, x_changes, x_documentVersion)
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        p_saved = saved.loadCompany(p_conn, store.load_companies(p_conn), CODE)
    with figures.exactContext():
        p_judgements = judging.judgeCompany(p_saved, p_rules, None)
    return {judgement.rule_id: judgement for judgement in p_judgements}


def buildCashRows(x_name):
    """各年度のキャッシュ・フロー計算書の、営業活動の区分の行。"""
    return {
        year: [
            builders.buildLine(
                "InterestExpensesOpeCF",
                30,
                builders.buildDocId(CODE, date(year + 1, 3, 31)),
                section=OPERATING_SECTION,
                row_name=x_name,
            )
        ]
        for year in YEARS
    }


def listReasonsAndNotes(x_judgement):
    p_figures = [figure for series in x_judgement.series for _, figure in series.points]
    return [
        *x_judgement.reasons,
        *x_judgement.notes,
        *(figure.reason for figure in p_figures if figure.reason),
    ]


def test_004_SPEC_09_judgements_are_listed_in_rule_order(tmp_path):
    p_results = judge(tmp_path, buildYears())

    assert list(p_results) == RULE_IDS
    assert [
        (result.label, result.mark, result.status, result.view)
        for result in p_results.values()
    ] == [
        ("現金と有利子負債", "○", item_result.HAS_VALUE, ("安全", "堀")),
        ("売掛金の比率", None, figures.NOT_JUDGED, ("堀",)),
        ("棚卸資産の推移", "○", item_result.HAS_VALUE, ("堀",)),
        ("流動比率（参考）", None, figures.NOT_JUDGED, ("安全",)),
        ("有形固定資産と設備投資", "○", item_result.HAS_VALUE, ("堀", "安全")),
        ("のれんの推移", "○", item_result.HAS_VALUE, ("配分",)),
        ("無形資産", None, figures.NOT_JUDGED, ("堀",)),
        ("短期と長期の負債", None, figures.NOT_JUDGED, ("安全",)),
        ("長期負債の返済年数", "○", item_result.HAS_VALUE, ("安全", "堀")),
        ("調整後 負債資本比率", "○", item_result.HAS_VALUE, ("安全", "堀")),
        ("優先株・種類株", "○", item_result.HAS_VALUE, ("安全", "配分")),
        ("利益剰余金の推移", "○", item_result.HAS_VALUE, ("堀", "配分")),
        # 自己株式の取得の額を書いていない。
        ("自己株式", None, item_result.MISSING, ("配分",)),
        ("ROE", "○", item_result.HAS_VALUE, ("堀",)),
        ("粗利率", "○", item_result.HAS_VALUE, ("堀",)),
        ("販管費率", "○", item_result.HAS_VALUE, ("堀",)),
        ("研究開発費", None, figures.NOT_JUDGED, ("堀",)),
        ("減価償却費", "○", item_result.HAS_VALUE, ("堀",)),
        ("支払利息", "○", item_result.HAS_VALUE, ("安全", "堀")),
        ("純利益率", "○", item_result.HAS_VALUE, ("堀",)),
        # 純利益が毎年同じなので、後の3年の平均は大きくならない。
        ("純利益・EPSの推移", "×", item_result.HAS_VALUE, ("堀",)),
        ("特別損益の頻度", "○", item_result.HAS_VALUE, ("配分",)),
        ("オーナー・アーニングス", "○", item_result.HAS_VALUE, ("堀",)),
        # 設備投資 200 は、当期純利益 250 の半分以上。
        ("設備投資比率", "×", item_result.HAS_VALUE, ("堀",)),
        ("利益の現金化", "○", item_result.HAS_VALUE, ("安全",)),
        # 株数を書いていないので、時価総額を出せる年度末がない。
        ("1ドル・テスト", None, item_result.MISSING, ("配分",)),
        # 配当と自己株式の取得の額を書いていない。
        ("株主還元の内容", None, item_result.MISSING, ("配分",)),
        ("留保利益の再投資効率", None, item_result.MISSING, ("配分",)),
    ]


def test_004_SPEC_09_judgement_keeps_the_recent_series_and_inputs(tmp_path):
    p_years = buildYears(x_years=range(2019, 2026))

    p_judgements = judge(tmp_path, p_years)
    # BS-11 は直近の年だけを見る。
    p_results = {
        key: value
        for key, value in p_judgements.items()
        if key not in (*LONG_IDS, *NUMBER_IDS, "BS-11", "BS-13", "CF-4")
    }

    assert [result.inputs for result in p_results.values()] == [
        ("現金及び預金", "有価証券", "有利子負債"),
        ("売上債権", "売上高"),
        ("有形固定資産の取得による支出", "営業CF", "有形固定資産"),
        ("長期の有利子負債", "当期純利益"),
        ("負債合計", "純資産合計", "自己株式"),
        ("当期純利益", "自己資本", "負債合計", "純資産合計", "自己株式"),
        ("売上総利益", "売上高"),
        ("販売費及び一般管理費", "売上総利益"),
        ("減価償却費", "売上総利益"),
        ("支払利息", "営業利益"),
        ("当期純利益", "売上高"),
        ("特別損失", "税引前利益"),
        ("当期純利益",),
        ("営業CF", "当期純利益"),
    ]
    p_units = [figures.TIMES, figures.PERCENT, figures.TIMES, figures.YEARS]
    p_units += [figures.PERCENT] * 8 + [figures.YEN, figures.TIMES]
    assert [result.series[0].unit for result in p_results.values()] == p_units
    for result in p_results.values():
        assert result.usedYears == YEARS
        assert tuple(year for year, _ in result.series[0].points) == YEARS
        assert result.result is None
        assert result.gaps == ()
    p_points = p_results["PL-1"].series[0].points
    assert [figure.value for _, figure in p_points] == [Decimal("0.5")] * 5


@pytest.mark.parametrize(
    ("x_ruleId", "x_item", "x_value", "x_mark"),
    [
        ("PL-1", "gross_profit", 400, "○"),
        ("PL-1", "gross_profit", 399, "×"),
        ("PL-2", "sga_expenses", 150, "×"),
        ("PL-2", "sga_expenses", 149, "○"),
        ("PL-4", "depreciation", 50, "×"),
        ("PL-4", "depreciation", 49, "○"),
        ("PL-5", "interest_expense", 45, "×"),
        ("PL-5", "interest_expense", 44, "○"),
        ("PL-6", "net_income", 200, "×"),
        ("PL-6", "net_income", 201, "○"),
        ("CF-3", "operating_cf", 225, "○"),
        ("CF-3", "operating_cf", 224, "×"),
    ],
)
def test_004_SPEC_09_boundaries_of_each_rule(
    tmp_path, x_ruleId, x_item, x_value, x_mark
):
    p_years = buildYears(x_values={**VALUES, x_item: x_value})

    p_results = judge(tmp_path, p_years)

    assert p_results[x_ruleId].mark == x_mark


def test_004_SPEC_09_boundary_is_compared_before_rounding(tmp_path):
    p_values = {**VALUES, "net_sales": 1_000_000, "gross_profit": 399_999}

    p_results = judge(tmp_path, buildYears(x_values=p_values))

    assert p_results["PL-1"].mark == "×"


def test_004_SPEC_09_threshold_and_years_come_from_the_rules(tmp_path):
    p_years = buildYears({2021: {"gross_profit": 700}, 2025: {"gross_profit": 700}})
    p_changes = {
        "PL-1": "{view: [堀], min: 0.60}",
        "judge_years": 3,
        "pass_years": 2,
        "border_years": 1,
    }

    p_results = judge(tmp_path, p_years, p_changes)

    # 直近3年で 60% 以上は 2025 の1年だけ。
    assert p_results["PL-1"].mark == "△"
    assert p_results["PL-1"].usedYears == (2023, 2024, 2025)


def test_004_AC_21_01_four_of_five_years_pass(tmp_path):
    p_years = buildYears({2023: {"gross_profit": 300}})

    p_results = judge(tmp_path, p_years)

    assert p_results["PL-1"].mark == "○"


def test_004_AC_21_02_three_years_are_border_and_exact_threshold_passes(tmp_path):
    p_low = {"gross_profit": 300}
    p_threeDir = tmp_path / "three"
    p_exactDir = tmp_path / "exact"
    p_threeDir.mkdir()
    p_exactDir.mkdir()

    p_three = judge(p_threeDir, buildYears({2022: p_low, 2024: p_low}))
    p_exact = judge(p_exactDir, buildYears(x_values={**VALUES, "gross_profit": 400}))

    assert p_three["PL-1"].mark == "△"
    assert p_exact["PL-1"].mark == "○"


def test_004_AC_21_03_older_years_are_not_counted(tmp_path):
    p_low = {"gross_profit": 300}
    p_years = buildYears(
        {2021: p_low, 2022: p_low, 2023: p_low}, x_years=range(2016, 2026)
    )

    p_results = judge(tmp_path, p_years)

    assert p_results["PL-1"].mark == "×"


def test_004_AC_22_16_cash_conversion_of_exactly_point_nine_in_four_years(tmp_path):
    p_values = {**VALUES, "net_income": 100, "operating_cf": 90}
    p_years = buildYears({2021: {"operating_cf": 50}}, x_values=p_values)

    p_results = judge(tmp_path, p_years)

    assert p_results["CF-3"].mark == "○"


def test_004_AC_22_17_cash_conversion_below_point_nine_in_three_years(tmp_path):
    p_values = {**VALUES, "net_income": 100, "operating_cf": 89}
    p_exact = {"operating_cf": 90}
    p_years = buildYears({2024: p_exact, 2025: p_exact}, x_values=p_values)

    p_results = judge(tmp_path, p_years)

    assert p_results["CF-3"].mark == "×"


def test_004_SPEC_08_one_missing_year_is_left_out_of_the_judgement(tmp_path):
    p_years = buildYears({2022: {"operating_cf": None}})

    p_results = judge(tmp_path, p_years)

    p_result = p_results["CF-3"]
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.mark == "○"
    assert p_result.usedYears == (2021, 2023, 2024, 2025)
    assert p_result.notes == ("4年で計算",)
    assert p_result.gaps == ()
    # 推移には、値のない年度も残す。
    assert [year for year, _ in p_result.series[0].points] == list(YEARS)
    assert p_results["PL-1"].notes == ()


def test_004_SPEC_08_years_that_are_not_saved_are_left_out(tmp_path):
    p_results = judge(tmp_path, buildYears(x_years=(2023, 2024, 2025)))

    for ruleId in ("BS-1", "BS-5", "BS-9", "BS-10", "PL-1", "PL-2", "PL-5", "CF-3"):
        assert p_results[ruleId].status == item_result.HAS_VALUE, ruleId
        assert p_results[ruleId].usedYears == (2023, 2024, 2025)
        assert "3年で計算" in p_results[ruleId].notes
        assert p_results[ruleId].gaps == ()
    # 10年で見る項目の下限は、ルールの min_long_years（ここでは5）のまま。
    for ruleId in LONG_IDS:
        assert p_results[ruleId].status == item_result.MISSING


@pytest.mark.parametrize(
    ("x_yearCount", "x_badYears", "x_mark"),
    [
        (1, 0, "○"),
        (1, 1, "×"),
        (2, 0, "○"),
        (2, 1, "×"),
        (3, 0, "○"),
        (3, 1, "△"),
        (3, 2, "×"),
        (4, 0, "○"),
        (4, 1, "△"),
        (4, 2, "×"),
    ],
)
def test_004_SPEC_09_fewer_years_are_graded_by_the_same_share(
    tmp_path, x_yearCount, x_badYears, x_mark
):
    """5年のうち4年で○、3年で△の割合を、そのまま使う。"""
    p_used = YEARS[-x_yearCount:]
    p_changes = {year: {"operating_cf": 1} for year in p_used[:x_badYears]}

    p_result = judge(tmp_path, buildYears(p_changes, x_years=p_used))["CF-3"]

    assert p_result.mark == x_mark
    assert p_result.notes == (f"{x_yearCount}年で計算",)


def test_004_SPEC_08_trends_are_not_judged_from_one_year(tmp_path):
    p_results = judgeFull(tmp_path, x_years=YEARS[-1:], x_changes={"min_long_years": 1})

    for ruleId in ("BS-3", "BS-6", "BS-12", "PL-7"):
        assert p_results[ruleId].status == item_result.MISSING, ruleId
        assert p_results[ruleId].mark is None
        assert p_results[ruleId].reasons
    for ruleId in ("BS-1", "PL-1", "PL-8", "CF-1", "CF-2"):
        assert p_results[ruleId].status == item_result.HAS_VALUE, ruleId


def test_004_SPEC_08_trends_are_judged_from_two_years(tmp_path):
    p_results = judgeFull(tmp_path, x_years=YEARS[-2:], x_changes={"min_long_years": 1})

    for ruleId in ("BS-3", "BS-6", "BS-12", "PL-7"):
        assert p_results[ruleId].status == item_result.HAS_VALUE, ruleId
        assert "2年で計算" in p_results[ruleId].notes


def test_004_SPEC_08_falling_in_every_compared_year_fails(tmp_path):
    """減った回数が上限の中でも、比べた年の全部で減っていれば×。"""
    p_years = buildYears(
        {2024: {"retained_earnings": 900}, 2025: {"retained_earnings": 800}},
        x_years=(2024, 2025),
    )

    p_result = judge(tmp_path, p_years, {"min_long_years": 1})["BS-12"]

    assert p_result.mark == "×"


def test_004_AC_07_02_needs_review_value_is_neither_pass_nor_fail(tmp_path):
    """確かめる値しかなければ「要確認」。ほかの年度があれば、その年度を除いて数える。"""
    p_review = item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある")
    for name in ("one", "all"):
        (tmp_path / name).mkdir()
    p_one = judge(tmp_path / "one", buildYears({2023: {"net_sales": p_review}}))
    p_all = judge(
        tmp_path / "all", buildYears({year: {"net_sales": p_review} for year in YEARS})
    )

    for ruleId in ("PL-1", "PL-6"):
        assert p_one[ruleId].usedYears == (2021, 2022, 2024, 2025)
        assert p_all[ruleId].status == item_result.NEEDS_REVIEW
        assert p_all[ruleId].mark is None
        assert [(gap.label, gap.year, gap.reason) for gap in p_all[ruleId].gaps] == [
            ("売上高", year, "候補が2つある") for year in YEARS
        ]


def test_004_SPEC_07_missing_is_stronger_than_needs_review(tmp_path):
    p_review = item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある")
    p_changes = {year: {"net_sales": None} for year in YEARS}
    p_changes[2022] = {"net_sales": p_review}

    p_result = judge(tmp_path, buildYears(p_changes))["PL-1"]

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert [(gap.year, gap.status) for gap in p_result.gaps] == [
        (
            year,
            item_result.NEEDS_REVIEW if year == 2022 else item_result.MISSING,
        )
        for year in YEARS
    ]


def test_004_AC_27_01_operating_losses_in_all_years_fail_with_reason(tmp_path):
    p_years = buildYears(x_values={**VALUES, "operating_income": -100})

    p_results = judge(tmp_path, p_years)

    p_result = p_results["PL-5"]
    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.reasons == tuple(f"{year}年度は分母が0以下" for year in YEARS)


def test_004_SPEC_10_one_year_without_positive_denominator_is_not_met(tmp_path):
    p_years = buildYears({2023: {"gross_profit": 0}})

    p_results = judge(tmp_path, p_years)

    p_result = p_results["PL-2"]
    assert p_result.mark == "○"
    assert p_result.reasons == ("2023年度は分母が0以下",)


def test_004_AC_27_03_positive_denominators_show_no_denominator_reason(tmp_path):
    p_results = judge(tmp_path, buildYears())

    for result in p_results.values():
        assert not any("分母が0以下" in text for text in listReasonsAndNotes(result))


def test_004_AC_28_01_interest_comes_from_the_cash_flow_row(tmp_path):
    p_years = buildYears(x_values={**VALUES, "interest_expense": None})

    p_results = judge(tmp_path, p_years, x_rowsByYear=buildCashRows("支払利息"))

    p_result = p_results["PL-5"]
    assert p_result.mark == "○"
    assert [figure.value for _, figure in p_result.series[0].points] == [
        Decimal("0.1")
    ] * 5


def test_004_AC_28_02_finance_costs_are_not_used_as_interest(tmp_path):
    p_years = buildYears(x_values={**VALUES, "interest_expense": None})

    p_results = judge(tmp_path, p_years, x_rowsByYear=buildCashRows("金融費用"))

    p_result = p_results["PL-5"]
    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert {gap.label for gap in p_result.gaps} == {"支払利息"}


@pytest.mark.parametrize(
    ("x_changes", "x_ruleId"),
    [
        ({"PL-1": "{view: [堀], min: '0.40'}"}, "PL-1"),
        ({"judge_years": "五"}, "common.judge_years"),
        ({"pass_years": "五"}, "common.pass_years"),
        ({"border_years": "五"}, "common.border_years"),
    ],
)
def test_004_SPEC_09_unreadable_rule_stops_the_judgement(tmp_path, x_changes, x_ruleId):
    p_results = judge(tmp_path, buildYears(), x_changes)

    p_result = p_results["PL-1"]
    assert p_result.status == figures.UNREADABLE_RULE
    assert p_result.mark is None
    assert p_result.reasons == (
        f"ルールを読み取れない（context/rules-params.yaml、{x_ruleId}）",
    )
    # 年数のルールが読めないときは、ほかの項目も止まる。番号のときはその項目だけ。
    p_expected = None if x_ruleId.startswith("common.") else "○"
    assert p_results["PL-6"].mark == p_expected
    if x_ruleId == "common.judge_years":
        assert p_result.usedYears == ()
        assert p_result.series[0].points == ()
        assert p_result.series[0].problem == p_result.reasons[0]
    else:
        assert len(p_result.series[0].points) == 5


def test_004_SPEC_09_undecided_rule_shows_only_numbers(tmp_path):
    p_changes = {"PL-1": "{view: [堀], min: 未定}"}

    p_results = judge(tmp_path, buildYears(), p_changes)

    p_result = p_results["PL-1"]
    assert p_result.status == figures.UNDECIDED
    assert p_result.mark is None
    assert p_result.gaps == ()
    assert len(p_result.series[0].points) == 5
    assert p_results["PL-6"].mark == "○"


def judgeSplit(x_dataDir, x_first, x_second, x_changes=None):
    """2つの会社の値を、別のフォルダに保存して判定する。"""
    p_results = []
    for name, values in (("first", x_first), ("second", x_second)):
        p_dir = x_dataDir / name
        p_dir.mkdir()
        p_results.append(judge(p_dir, values, x_changes))
    return p_results


def listValues(x_series):
    return [figure.value for _, figure in x_series.points]


def test_004_AC_03_02_roe_threshold_comes_from_the_rules(tmp_path):
    p_years = buildYears(x_values={**VALUES, "net_income": 150})
    p_exactDir = tmp_path / "exact"
    p_raisedDir = tmp_path / "raised"
    p_exactDir.mkdir()
    p_raisedDir.mkdir()
    p_changes = {"BS-14": "{view: [堀], roe_min: 0.16, debt_ratio_below: 0.80}"}

    p_exact = judge(p_exactDir, p_years)
    p_raised = judge(p_raisedDir, p_years, p_changes)

    p_roe, p_debtRatio = p_exact["BS-14"].series
    assert listValues(p_roe) == [Decimal("0.15")] * 5
    assert listValues(p_debtRatio) == [Decimal("0.5")] * 5
    assert p_exact["BS-14"].mark == "○"
    assert p_raised["BS-14"].mark == "×"


def test_004_AC_22_01_capex_up_to_operating_cash_flow_is_met(tmp_path):
    p_equal = buildYears(x_values={**VALUES, "capex": -300})
    p_over = buildYears(x_values={**VALUES, "capex": -301})

    p_equalResults, p_overResults = judgeSplit(tmp_path, p_equal, p_over)

    assert p_equalResults["BS-5"].mark == "○"
    assert p_overResults["BS-5"].mark == "×"


@pytest.mark.parametrize("x_operatingCf", [0, -100])
def test_004_SPEC_10_operating_cash_flow_not_positive_is_not_met(
    tmp_path, x_operatingCf
):
    p_values = {**VALUES, "capex": 0, "operating_cf": x_operatingCf}

    p_result = judge(tmp_path, buildYears(x_values=p_values))["BS-5"]

    assert p_result.mark == "×"
    assert p_result.reasons == tuple(f"{year}年度は分母が0以下" for year in YEARS)


def test_004_SPEC_09_tangible_assets_are_shown_but_not_judged(tmp_path):
    p_years = buildYears({2023: {"property_plant_equipment": None}})

    p_result = judge(tmp_path, p_years)["BS-5"]

    p_ratio, p_assets = p_result.series
    assert (p_assets.label, p_assets.unit) == ("有形固定資産", figures.YEN)
    assert listValues(p_assets) == [700, 700, None, 700, 700]
    assert len(p_ratio.points) == 5
    assert p_result.mark == "○"
    assert p_result.gaps == ()


def buildDebtYears(x_longTermLease, x_currentLease=0):
    """長期借入金 200億円、社債 100億円、当期純利益 100億円の5年。"""
    return buildYears(
        x_values={
            **VALUES,
            "long_term_borrowings": 200 * OKU,
            "bonds": 100 * OKU,
            "lease_obligations": x_longTermLease + x_currentLease,
            "net_income": 100 * OKU,
        }
    )


def buildLeaseRows(x_buildRows):
    """{年度: 行}。x_buildRows は書類 ID から行の並びを作る。"""
    return {
        year: x_buildRows(builders.buildDocId(CODE, date(year + 1, 3, 31)))
        for year in YEARS
    }


def buildLeaseLineRows(x_amount):
    return buildLeaseRows(
        lambda x_docId: [
            builders.buildLine("jppfs_cor:LeaseObligationsNCL", x_amount, x_docId)
        ]
    )


@pytest.mark.parametrize(
    ("x_lease", "x_mark"),
    [(100 * OKU, "○"), (101 * OKU, "×")],
    ids=["004-AC-34-01", "004-AC-34-02"],
)
def test_004_AC_34_01_and_004_AC_34_02_four_years_include_the_lease(
    tmp_path, x_lease, x_mark
):
    p_rows = buildLeaseLineRows(x_lease)

    p_results = judge(tmp_path, buildDebtYears(x_lease), x_rowsByYear=p_rows)

    assert p_results["BS-9"].mark == x_mark


def test_004_AC_34_01_current_bonds_are_not_counted(tmp_path):
    # 保存した社債は流動50億円と固定100億円の和。固定だけならちょうど4年。
    p_years = buildYears(
        x_values={
            **VALUES,
            "long_term_borrowings": 200 * OKU,
            "bonds": 150 * OKU,
            "lease_obligations": 100 * OKU,
            "net_income": 100 * OKU,
        }
    )
    p_rows = buildLeaseRows(
        lambda x_docId: [
            builders.buildLine("jppfs_cor:CurrentPortionOfBonds", 50 * OKU, x_docId),
            builders.buildLine("jppfs_cor:BondsPayable", 100 * OKU, x_docId),
            builders.buildLine("jppfs_cor:LeaseObligationsNCL", 100 * OKU, x_docId),
        ]
    )

    p_result = judge(tmp_path, p_years, x_rowsByYear=p_rows)["BS-9"]

    assert listValues(p_result.series[0]) == [Decimal(4)] * 5
    assert p_result.mark == "○"


def test_004_AC_34_03_long_term_lease_comes_from_the_schedule(tmp_path):
    p_rows = buildLeaseRows(
        lambda x_docId: [
            builders.buildLine("jppfs_cor:LeaseObligationsCL", 900 * OKU, x_docId),
            builders.buildScheduleLine(
                1, "1年以内に返済予定のリース債務", 900 * OKU, x_docId
            ),
            builders.buildScheduleLine(
                2, "リース債務(1年以内に返済予定のものを除く。)", 100 * OKU, x_docId
            ),
        ]
    )
    p_years = buildDebtYears(100 * OKU, 900 * OKU)

    p_result = judge(tmp_path, p_years, x_rowsByYear=p_rows)["BS-9"]

    assert listValues(p_result.series[0]) == [Decimal(4)] * 5
    assert p_result.mark == "○"


def test_004_SPEC_26_unconfirmed_long_term_lease_is_missing(tmp_path):
    p_years = buildYears(x_values={**VALUES, "lease_obligations": 50})

    p_result = judge(tmp_path, p_years)["BS-9"]

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert {gap.label for gap in p_result.gaps} == {"長期のリース債務"}


def test_004_SPEC_26_merged_line_without_separation_is_missing(tmp_path):
    p_merged = (
        "short_term_borrowings",
        "current_portion_of_long_term_borrowings",
        "long_term_borrowings",
        "bonds",
    )
    p_rows = buildLeaseRows(
        lambda x_docId: [
            builders.buildLine(
                "BondsAndBorrowings", 300, x_docId, merged_items=p_merged
            )
        ]
    )

    p_results = judge(tmp_path, buildYears(), x_rowsByYear=p_rows)

    assert p_results["BS-9"].status == item_result.MISSING
    assert p_results["BS-9"].mark is None
    assert p_results["BS-1"].mark == "○"


def test_004_SPEC_10_loss_makes_the_repayment_years_not_met(tmp_path):
    p_years = buildYears(x_values={**VALUES, "net_income": -10})

    p_result = judge(tmp_path, p_years)["BS-9"]

    assert p_result.mark == "×"
    assert p_result.reasons == tuple(f"{year}年度は分母が0以下" for year in YEARS)


@pytest.mark.parametrize(("x_liabilities", "x_mark"), [(800, "×"), (799, "○")])
def test_004_SPEC_09_boundary_of_adjusted_debt_ratio(tmp_path, x_liabilities, x_mark):
    p_years = buildYears(x_values={**VALUES, "total_liabilities": x_liabilities})

    p_results = judge(tmp_path, p_years)

    assert p_results["BS-10"].mark == x_mark


def test_004_AC_22_09_roe_and_debt_ratio_met_in_four_years(tmp_path):
    p_years = buildYears({2023: {"equity": 2000}})

    p_result = judge(tmp_path, p_years)["BS-14"]

    assert [(series.label, series.unit) for series in p_result.series] == [
        ("ROE", figures.PERCENT),
        ("調整後 負債資本比率", figures.PERCENT),
    ]
    assert p_result.mark == "○"


def test_004_SPEC_09_both_values_must_be_met_in_the_same_year(tmp_path):
    p_lowRoe = {"equity": 2000}
    p_highDebt = {"total_liabilities": 900}
    p_years = buildYears(
        {2021: p_lowRoe, 2022: p_lowRoe, 2023: p_highDebt, 2024: p_highDebt}
    )

    p_results = judge(tmp_path, p_years)

    assert p_results["BS-14"].mark == "×"


def test_004_AC_22_10_debt_ratio_of_exactly_point_eight_fails(tmp_path):
    p_values = {**VALUES, "net_income": 200, "total_liabilities": 800}

    p_result = judge(tmp_path, buildYears(x_values=p_values))["BS-14"]

    assert listValues(p_result.series[0]) == [Decimal("0.2")] * 5
    assert listValues(p_result.series[1]) == [Decimal("0.8")] * 5
    assert p_result.mark == "×"


def test_004_SPEC_09_year_without_the_second_value_is_left_out(tmp_path):
    p_years = buildYears({2022: {"treasury_shares": None}})

    p_result = judge(tmp_path, p_years)["BS-14"]

    assert p_result.status == item_result.HAS_VALUE
    assert p_result.usedYears == (2021, 2023, 2024, 2025)


def test_004_AC_27_04_no_debt_is_met_with_reason(tmp_path):
    p_values = {**VALUES, **NO_DEBT, "cash_and_deposits": 0, "securities": 0}

    p_result = judge(tmp_path, buildYears(x_values=p_values))["BS-1"]

    assert p_result.mark == "○"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.reasons == ("借金がない",)
    assert not any("分母が0以下" in text for text in listReasonsAndNotes(p_result))


def test_004_AC_27_05_missing_debt_is_not_treated_as_no_debt(tmp_path):
    p_values = {**VALUES, **NO_DEBT, "long_term_borrowings": None}

    p_result = judge(tmp_path, buildYears(x_values=p_values))["BS-1"]

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert {gap.label for gap in p_result.gaps} == {"長期借入金"}
    assert "借金がない" not in listReasonsAndNotes(p_result)


@pytest.mark.parametrize(("x_cash", "x_mark"), [(200, "○"), (199, "×")])
def test_004_SPEC_09_boundary_of_cash_to_debt(tmp_path, x_cash, x_mark):
    p_years = buildYears(x_values={**VALUES, "cash_and_deposits": x_cash})

    p_results = judge(tmp_path, p_years)

    assert p_results["BS-1"].mark == x_mark


def loadSector(x_dataDir, x_valuesByCode, x_changes=None):
    """同じ業種の会社を1つの保存データに入れる。({証券コード: 会社}, ルール)。"""
    with builders.openSavedDb(x_dataDir) as p_conn:
        for code, valuesByYear in x_valuesByCode.items():
            builders.saveCompany(p_conn, code)
            for year, values in valuesByYear.items():
                builders.saveYear(p_conn, code, date(year + 1, 3, 31), values)
            p_price = builders.buildPrice(date(2026, 3, 31))
            builders.savePrices(p_conn, code, [p_price])
    p_rules = builders.buildRules(x_dataDir, x_changes)
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        p_listed = store.load_companies(p_conn)
        p_companies = {
            code: saved.loadCompany(p_conn, p_listed, code) for code in x_valuesByCode
        }
    return p_companies, p_rules


def judgeReceivables(x_dataDir, x_own, *x_peers, x_changes=None):
    """x_own と x_peers を同じ業種の会社として、x_own の BS-2 を判定する。"""
    p_valuesByCode = dict(zip((CODE, PEER_CODE, OTHER_CODE), (x_own, *x_peers)))
    p_companies, p_rules = loadSector(x_dataDir, p_valuesByCode, x_changes)
    with figures.exactContext():
        p_medians = judging.peerMedians(tuple(p_companies.values()), p_rules)
        p_judgements = judging.judgeCompany(p_companies[CODE], p_rules, p_medians)
    return next(item for item in p_judgements if item.rule_id == "BS-2")


def buildReceivables(x_amount, x_changesByYear=None, x_years=YEARS):
    """売上高 1000 で、売上債権が x_amount の会社の {年度: 値}。"""
    p_values = {**VALUES, "trade_receivables": x_amount}
    return buildYears(x_changesByYear, x_years=x_years, x_values=p_values)


@pytest.mark.parametrize(
    ("x_lowYears", "x_mark"),
    [((2021,), "○"), ((2021, 2022), "△"), ((2021, 2022, 2023), "×")],
)
def test_004_AC_06_04_each_year_is_compared_with_the_median_of_that_year(
    tmp_path, x_lowYears, x_mark
):
    # 自社は 0.1。ほかの2社が 0.05 と 0.06 の年度は中央値が 0.06、
    # 0.05 と 0.2 の年度は中央値が 0.1（中央値と同じは満たす）。
    p_high = {year: {"trade_receivables": 200} for year in YEARS}
    for year in x_lowYears:
        p_high[year] = {"trade_receivables": 60}

    p_result = judgeReceivables(
        tmp_path,
        buildReceivables(100),
        buildReceivables(50),
        buildReceivables(200, p_high),
    )

    assert p_result.mark == x_mark
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.reasons == ()
    assert p_result.gaps == ()
    assert listValues(p_result.series[0]) == [Decimal("0.1")] * 5


def test_004_AC_06_04_the_median_includes_the_company_itself(tmp_path):
    # 自社 0.25、ほか 0.1 と 0.3。自社を含む中央値は 0.25、含まなければ 0.2。
    p_result = judgeReceivables(
        tmp_path,
        buildReceivables(250),
        buildReceivables(100),
        buildReceivables(300),
    )

    assert p_result.mark == "○"


def test_004_SPEC_27_median_uses_only_companies_with_a_value_in_the_year(tmp_path):
    p_companies, p_rules = loadSector(
        tmp_path,
        {
            CODE: buildReceivables(100),
            PEER_CODE: buildReceivables(
                200, {2022: {"net_sales": 0}}, x_years=range(2022, 2027)
            ),
            OTHER_CODE: buildReceivables(400, {2023: {"trade_receivables": None}}),
        },
    )

    with figures.exactContext():
        p_medians = judging.peerMedians(tuple(p_companies.values()), p_rules)

    # 対象は、どれかの会社の直近5年に入る年度。
    assert sorted(p_medians) == list(range(2021, 2027))
    assert {year: peer.median for year, peer in p_medians.items()} == {
        2021: Decimal("0.25"),
        2022: Decimal("0.25"),
        2023: Decimal("0.15"),
        2024: Decimal("0.2"),
        2025: Decimal("0.2"),
        2026: Decimal("0.2"),
    }
    assert p_medians[2022].codes == {CODE, OTHER_CODE}
    assert p_medians[2023].codes == {CODE, PEER_CODE}
    assert p_medians[2026].codes == {PEER_CODE}


def test_004_SPEC_27_value_outside_the_peers_recent_years_is_still_used(tmp_path):
    # 相手の直近は 2027 年度。自社の 2021・2022 年度は、相手の直近5年より前。
    p_result = judgeReceivables(
        tmp_path,
        buildReceivables(100),
        buildReceivables(50, x_years=range(2021, 2028)),
    )

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE


def test_004_SPEC_27_one_company_alone_has_no_median(tmp_path):
    p_companies, p_rules = loadSector(tmp_path, {CODE: buildReceivables(100)})

    with figures.exactContext():
        p_medians = judging.peerMedians(tuple(p_companies.values()), p_rules)

    assert p_medians is None


def test_004_SPEC_27_without_peers_only_the_values_are_shown(tmp_path):
    p_years = buildYears({2023: {"trade_receivables": None}})

    p_result = judge(tmp_path, p_years)["BS-2"]

    assert p_result.status == figures.NOT_JUDGED
    assert p_result.mark is None
    assert p_result.reasons == (NOT_JUDGED_REASON,)
    assert p_result.gaps == ()
    assert listValues(p_result.series[0]) == [
        Decimal("0.1"),
        Decimal("0.1"),
        None,
        Decimal("0.1"),
        Decimal("0.1"),
    ]


def test_004_SPEC_27_year_with_only_the_company_itself_is_left_out(tmp_path):
    p_result = judgeReceivables(
        tmp_path,
        buildReceivables(100),
        buildReceivables(200, {2023: {"trade_receivables": None}}),
    )

    assert p_result.status == item_result.HAS_VALUE
    assert p_result.usedYears == (2021, 2022, 2024, 2025)
    assert p_result.notes == ("4年で計算",)
    assert listValues(p_result.series[0]) == [Decimal("0.1")] * 5


def test_004_SPEC_27_no_year_with_a_peer_is_missing(tmp_path):
    p_changes = {year: {"trade_receivables": None} for year in YEARS}

    p_result = judgeReceivables(
        tmp_path, buildReceivables(100), buildReceivables(200, p_changes)
    )

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert p_result.reasons[0] == "2021年度は値のある会社が自社だけ"
    assert [(gap.label, gap.year) for gap in p_result.gaps] == [
        ("同じ業種の会社の売掛金の比率", year) for year in YEARS
    ]


def test_004_SPEC_27_year_without_the_own_value_is_left_out(tmp_path):
    p_result = judgeReceivables(
        tmp_path,
        buildReceivables(100, {2022: {"trade_receivables": None}}),
        buildReceivables(200),
    )

    assert p_result.status == item_result.HAS_VALUE
    assert p_result.usedYears == (2021, 2023, 2024, 2025)


def test_004_SPEC_27_own_year_without_positive_sales_is_not_met(tmp_path):
    p_noSales = {"net_sales": 0}

    p_result = judgeReceivables(
        tmp_path,
        buildReceivables(100, {2021: p_noSales, 2022: p_noSales}),
        buildReceivables(200),
    )

    assert p_result.mark == "△"
    assert p_result.reasons == ("2021年度は分母が0以下", "2022年度は分母が0以下")


def test_004_SPEC_27_unreadable_years_stop_the_comparison(tmp_path):
    p_result = judgeReceivables(
        tmp_path,
        buildReceivables(100),
        buildReceivables(200),
        x_changes={"judge_years": "五"},
    )

    assert p_result.status == figures.UNREADABLE_RULE
    assert p_result.mark is None


def buildColumns(x_years=LONG_YEARS, **x_columns):
    """{年度: 値}。x_columns は {項目名: x_years の順の値の並び}。None は書かない。"""
    p_years = {year: {} for year in x_years}
    for name, values in x_columns.items():
        for year, value in zip(x_years, values, strict=True):
            if value is not None:
                p_years[year][name] = value
    return p_years


def buildStock(x_amounts, x_netIncomes=None, x_years=LONG_YEARS):
    """棚卸資産が x_amounts、当期純利益が x_netIncomes（省くと毎年 1000）の会社。"""
    p_count = len(x_years)
    return buildColumns(
        x_years,
        finished_goods=x_amounts,
        work_in_process=[0] * p_count,
        raw_materials=[0] * p_count,
        net_income=x_netIncomes or [1000] * p_count,
    )


# 最初の3年と後の3年の中央の年度の差は7年。
@pytest.mark.parametrize(
    ("x_rate", "x_mark"),
    [("1.049", "○"), ("1.051", "×")],
    ids=["004-AC-22-02", "004-AC-22-03"],
)
def test_004_AC_22_02_and_004_AC_22_03_inventory_growth_gap(tmp_path, x_rate, x_mark):
    p_base = 10**12
    p_grown = int(Decimal(x_rate) ** 7 * p_base)
    p_years = buildStock([p_base] * 7 + [p_grown] * 3)

    p_result = judge(tmp_path, p_years)["BS-3"]

    assert p_result.mark == x_mark
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.resultLabel == "棚卸資産と当期純利益の年平均の伸びの差"
    assert p_result.resultUnit == figures.PERCENT
    assert round(p_result.result.value, 6) == Decimal(x_rate) - 1
    assert p_result.usedYears == LONG_YEARS
    assert p_result.inputs == ("棚卸資産", "当期純利益")
    assert [(series.label, series.unit) for series in p_result.series] == [
        ("棚卸資産", figures.YEN),
        ("当期純利益", figures.YEN),
    ]
    assert len(p_result.series[0].points) == 10


def test_004_AC_22_24_growth_uses_three_year_averages(tmp_path):
    # 最初と最後の年どうしは年 7% 台の伸び、3年平均どうしは年 3% 弱。
    p_years = buildStock([700, *[1000] * 8, 1300])

    p_result = judge(tmp_path, p_years)["BS-3"]

    assert p_result.mark == "○"


def test_004_SPEC_23_note_of_the_total_line_remains(tmp_path):
    # 2016年度は内訳がなく、合計の行だけがある。
    p_years = buildStock([None, *[1000] * 9])
    p_row = builders.buildLine(
        "Inventories",
        1000,
        builders.buildDocId(CODE, date(2017, 3, 31)),
        merged_items=("finished_goods", "work_in_process", "raw_materials"),
    )

    p_result = judge(tmp_path, p_years, x_rowsByYear={2016: [p_row]})["BS-3"]

    assert p_result.mark == "○"
    assert p_result.notes == (INVENTORY_NOTE,)
    assert p_result.usedYears == LONG_YEARS


def test_004_SPEC_23_year_without_inventory_is_not_used(tmp_path):
    p_years = buildStock([None, None, *[1000] * 8])

    p_result = judge(tmp_path, p_years)["BS-3"]

    assert p_result.mark == "○"
    assert p_result.usedYears == LONG_YEARS[2:]
    assert p_result.notes == ("8年で計算",)


def test_004_SPEC_08_average_without_positive_value_fails_inventory_rule(tmp_path):
    p_years = buildStock([1000] * 10, [1000] * 7 + [-100] * 3)

    p_result = judge(tmp_path, p_years)["BS-3"]

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.reasons == ("分母が0以下",)


@pytest.mark.parametrize(("x_count", "x_mark"), [(1, "○"), (2, "×")])
def test_004_AC_22_08_years_with_lower_retained_earnings(tmp_path, x_count, x_mark):
    p_amounts = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]
    for index in (3, 6)[:x_count]:
        p_amounts[index] = 50
    p_years = buildColumns(retained_earnings=p_amounts)

    p_result = judge(tmp_path, p_years)["BS-12"]

    assert p_result.mark == x_mark
    assert p_result.result.value == x_count
    assert p_result.resultUnit == figures.COUNT
    assert p_result.inputs == ("利益剰余金",)
    assert p_result.series[0].label == "利益剰余金"


def test_004_SPEC_08_only_consecutive_years_are_compared(tmp_path):
    # 2019年度の値がない。2018年度の 400 と 2020年度の 50 は比べない。
    p_amounts = [100, 200, 400, None, 50, 60, 70, 80, 90, 100]

    p_result = judge(tmp_path, buildColumns(retained_earnings=p_amounts))["BS-12"]

    assert p_result.result.value == 0
    assert p_result.notes == ("9年で計算",)


def test_004_AC_33_01_eight_years_are_marked(tmp_path):
    p_years = buildColumns(
        range(2018, 2026),
        retained_earnings=[100, 200, 150, 400, 500, 600, 700, 800],
    )

    p_result = judge(tmp_path, p_years)["BS-12"]

    assert p_result.mark == "○"
    assert p_result.notes == ("8年で計算",)
    assert p_result.usedYears == tuple(range(2018, 2026))
    assert len(p_result.series[0].points) == 10


def test_004_AC_33_02_five_years_are_judged_and_four_years_are_missing(tmp_path):
    p_fiveDir = tmp_path / "five"
    p_fourDir = tmp_path / "four"
    p_fiveDir.mkdir()
    p_fourDir.mkdir()
    p_five = buildColumns(range(2021, 2026), retained_earnings=[1, 2, 3, 4, 5])
    p_four = buildColumns(range(2022, 2026), retained_earnings=[1, 2, 3, 4])

    p_fiveResult = judge(p_fiveDir, p_five)["BS-12"]
    p_fourResult = judge(p_fourDir, p_four)["BS-12"]

    assert p_fiveResult.mark == "○"
    assert p_fiveResult.notes == ("5年で計算",)
    assert p_fiveResult.gaps == ()
    assert p_fourResult.status == item_result.MISSING
    assert p_fourResult.mark is None
    assert p_fourResult.reasons == ("値のある年度が5未満",)
    assert [gap.year for gap in p_fourResult.gaps] == list(range(2016, 2022))


def test_004_AC_33_04_ten_years_have_no_mark_of_years(tmp_path):
    p_results = judge(tmp_path, buildYears(x_years=LONG_YEARS))

    for ruleId in LONG_IDS:
        assert p_results[ruleId].mark is not None
        assert p_results[ruleId].notes == ()


def test_004_AC_06_03_the_eleventh_year_is_not_used(tmp_path):
    # 使うと、BS-12 は減った年が1回増え、PL-7 は赤字の年になる。
    p_years = buildColumns(
        range(2015, 2026),
        retained_earnings=[9999, 100, 200, 150, 400, 500, 600, 700, 800, 900, 1000],
        net_income=[-100, 100, 100, 100, 100, 100, 100, 100, 200, 200, 200],
    )

    p_results = judge(tmp_path, p_years)

    for ruleId in ("BS-12", "PL-7"):
        p_result = p_results[ruleId]
        assert p_result.mark == "○"
        assert p_result.usedYears == LONG_YEARS
        assert tuple(year for year, _ in p_result.series[0].points) == LONG_YEARS
    assert p_results["BS-12"].result.value == 1


def test_004_AC_22_11_profit_without_loss_that_grew(tmp_path):
    p_years = buildColumns(net_income=[100] * 7 + [100, 100, 101])

    p_result = judge(tmp_path, p_years)["PL-7"]

    assert p_result.mark == "○"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.inputs == ("当期純利益",)


@pytest.mark.parametrize(
    "x_netIncomes",
    [
        [100, 100, 100, 100, -1, 100, 100, 200, 200, 200],
        # 最初の3年と後の3年の平均が、どちらも 100。
        [90, 100, 110, 500, 500, 500, 500, 110, 100, 90],
    ],
    ids=["loss", "same-average"],
)
def test_004_AC_22_12_loss_or_equal_averages_fail(tmp_path, x_netIncomes):
    p_result = judge(tmp_path, buildColumns(net_income=x_netIncomes))["PL-7"]

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE


def test_004_AC_22_11_years_of_the_averages_come_from_the_rules(tmp_path):
    # 3年の平均では後の方が小さいが、1年にすると後の方が大きい。
    p_years = buildColumns(net_income=[100] * 7 + [10, 10, 101])

    p_result = judge(tmp_path, p_years, {"average_years": 1})["PL-7"]

    assert p_result.mark == "○"


def test_004_AC_11_03_eps_series_uses_the_same_split_basis(tmp_path):
    # 2024-01-15 の分割は 2022年度までの提出より後、2023年度の提出より前。
    # 2026-09-28 の分割は、全部の年度の提出より後。
    p_years = buildColumns(net_income=[100] * 10, eps=[200] * 7 + [100] * 3)
    p_prices = [
        builders.buildPrice(date(2024, 1, 15), x_factor="0.5"),
        builders.buildPrice(date(2026, 9, 28), x_factor="0.5"),
        builders.buildPrice(date(2026, 12, 24)),
    ]

    p_result = judge(tmp_path, p_years, x_prices=p_prices)["PL-7"]

    p_netIncomes, p_eps = p_result.series
    assert (p_eps.label, p_eps.unit) == ("1株あたり利益", figures.PRICE)
    assert listValues(p_eps) == [Decimal(50)] * 10
    assert listValues(p_netIncomes) == [Decimal(100)] * 10


def test_004_SPEC_08_years_of_the_long_rules_come_from_the_rules(tmp_path):
    p_years = buildColumns(retained_earnings=[9, 8, 1, 2, 3, 4, 5, 6, 7, 8])
    p_changes = {"long_years": 8, "min_long_years": 8}

    p_result = judge(tmp_path, p_years, p_changes)["BS-12"]

    assert p_result.usedYears == LONG_YEARS[2:]
    assert p_result.notes == ()
    assert p_result.mark == "○"


@pytest.mark.parametrize(
    ("x_changes", "x_ruleId", "x_stopped"),
    [
        ({"long_years": "十"}, "common.long_years", LONG_IDS),
        ({"min_long_years": "五"}, "common.min_long_years", LONG_IDS),
        ({"average_years": "三"}, "common.average_years", ("BS-3", "PL-7")),
        ({"BS-12": "{view: [堀, 配分]}"}, "BS-12", ("BS-12",)),
    ],
)
def test_004_SPEC_08_unreadable_rule_stops_the_long_rules(
    tmp_path, x_changes, x_ruleId, x_stopped
):
    p_results = judge(tmp_path, buildYears(x_years=LONG_YEARS), x_changes)

    for ruleId in LONG_IDS:
        p_result = p_results[ruleId]
        assert (p_result.status == figures.UNREADABLE_RULE) == (ruleId in x_stopped)
        if ruleId in x_stopped:
            assert p_result.mark is None
            assert p_result.reasons == (
                f"ルールを読み取れない（context/rules-params.yaml、{x_ruleId}）",
            )
    assert p_results["PL-1"].mark == "○"


def test_004_SPEC_08_undecided_long_rule_shows_only_numbers(tmp_path):
    p_changes = {"BS-12": "{view: [堀, 配分], max_decreases: 未定}"}

    p_result = judge(tmp_path, buildYears(x_years=LONG_YEARS), p_changes)["BS-12"]

    assert p_result.status == figures.UNDECIDED
    assert p_result.mark is None
    assert len(p_result.series[0].points) == 10


def buildGoodwill(x_amounts, x_totalAssets=None, x_years=LONG_YEARS):
    """のれんが x_amounts、資産合計が x_totalAssets（省くと毎年 10000）の会社。"""
    return buildColumns(
        x_years,
        goodwill=x_amounts,
        total_assets=x_totalAssets or [10000] * len(x_years),
    )


def test_004_AC_07_03_goodwill_of_zero_is_a_value(tmp_path):
    p_result = judge(tmp_path, buildGoodwill([0] * 10))["BS-6"]

    assert p_result.mark == "○"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.gaps == ()
    assert p_result.inputs == ("のれん", "資産合計")
    assert [(series.label, series.unit) for series in p_result.series] == [
        ("のれん", figures.YEN),
        ("資産合計", figures.YEN),
    ]
    assert listValues(p_result.series[0]) == [Decimal(0)] * 10
    assert p_result.usedYears == LONG_YEARS


def test_004_SPEC_28_increase_from_zero_is_over_the_times(tmp_path):
    p_result = judge(tmp_path, buildGoodwill([0] * 9 + [500]))["BS-6"]

    assert p_result.mark == "×"


def test_004_AC_22_04_one_jump_of_exactly_five_percent_of_assets_fails(tmp_path):
    # 2020年度に 1000 が 1600（1.6倍）。増えた 600 は資産合計 12000 の 5%。
    p_years = buildGoodwill([1000] * 4 + [1600] * 6, [12000] * 10)

    p_result = judge(tmp_path, p_years)["BS-6"]

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE


def test_004_AC_22_05_jumps_that_meet_only_one_condition_pass(tmp_path):
    # 1000→1500 は 1.5倍ちょうどで 5%。490→980 は 2倍で 4.9%。
    p_amounts = [1000, 1500, 1500, 1500, 490, 980, 980, 980, 980, 980]

    p_result = judge(tmp_path, buildGoodwill(p_amounts))["BS-6"]

    assert p_result.mark == "○"


def test_004_SPEC_28_assets_of_the_increased_year_are_used(tmp_path):
    # 増えた年の資産合計に対しては 1%。前の年の資産合計なら 10%。
    p_totals = [1000] * 4 + [10000] * 6

    p_result = judge(tmp_path, buildGoodwill([100] * 4 + [200] * 6, p_totals))["BS-6"]

    assert p_result.mark == "○"


def test_004_SPEC_28_thresholds_come_from_the_rules(tmp_path):
    p_years = buildGoodwill([1000] * 4 + [1400] * 6)
    p_changes = {"BS-6": "{view: [配分], max_times: 1.3, min_asset_share: 0.04}"}

    p_result = judge(tmp_path, p_years, p_changes)["BS-6"]

    assert p_result.mark == "×"


def test_004_SPEC_28_years_apart_are_not_compared(tmp_path):
    # 2019年度の値がない。2018年度の 100 と 2020年度の 5000 は比べない。
    p_amounts = [100, 100, 100, None, 5000, 5000, 5000, 5000, 5000, 5000]

    p_result = judge(tmp_path, buildGoodwill(p_amounts))["BS-6"]

    assert p_result.mark == "○"
    assert p_result.notes == ("9年で計算",)


def test_004_SPEC_28_four_years_of_goodwill_are_missing(tmp_path):
    p_amounts = [None] * 6 + [100] * 4

    p_result = judge(tmp_path, buildGoodwill(p_amounts))["BS-6"]

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert p_result.reasons == ("値のある年度が5未満",)
    assert [gap.year for gap in p_result.gaps] == list(LONG_YEARS[:6])


@pytest.mark.parametrize(
    ("x_total", "x_status"),
    [
        (None, item_result.MISSING),
        (
            item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある"),
            item_result.NEEDS_REVIEW,
        ),
    ],
    ids=["missing", "needs-review"],
)
def test_004_SPEC_28_assets_of_a_compared_year_are_needed(tmp_path, x_total, x_status):
    p_totals = [10000] * 10
    p_totals[5] = x_total
    p_years = buildColumns(goodwill=[100] * 10)
    for year, total in zip(LONG_YEARS, p_totals, strict=True):
        if total is not None:
            p_years[year]["total_assets"] = total

    p_result = judge(tmp_path, p_years)["BS-6"]

    assert p_result.status == x_status
    assert p_result.mark is None
    assert [(gap.label, gap.year) for gap in p_result.gaps] == [("資産合計", 2021)]


def test_004_SPEC_28_assets_of_the_first_year_are_not_needed(tmp_path):
    p_years = buildGoodwill([100] * 10, [None] + [10000] * 9)

    p_result = judge(tmp_path, p_years)["BS-6"]

    assert p_result.mark == "○"
    assert p_result.gaps == ()


PREFERRED = "has_preferred_shares"
SUBORDINATED = "has_subordinated_bonds"


def judgeFlags(x_dataDir, x_preferred, x_subordinated, x_changes=None):
    """直近の年の有無だけを変え、それより前の年は「あり」にして BS-11 を判定する。"""
    p_older = {PREFERRED: "あり", SUBORDINATED: "あり"}
    p_changesByYear = {year: p_older for year in YEARS[:-1]}
    p_changesByYear[YEAR] = {PREFERRED: x_preferred, SUBORDINATED: x_subordinated}
    return judge(x_dataDir, buildYears(p_changesByYear), x_changes)["BS-11"]


def test_004_AC_22_06_neither_in_the_latest_year_passes(tmp_path):
    p_result = judgeFlags(tmp_path, "なし", "なし")

    assert p_result.mark == "○"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.usedYears == (YEAR,)
    assert p_result.inputs == ("優先株・種類株の有無", "劣後債の有無")
    p_preferred, p_subordinated = p_result.series
    assert p_preferred.unit == p_subordinated.unit == figures.FLAG
    assert listValues(p_preferred) == ["あり"] * 4 + ["なし"]


@pytest.mark.parametrize(
    ("x_preferred", "x_subordinated"),
    [("あり", "なし"), ("なし", "あり"), ("あり", None), (None, "あり")],
)
def test_004_AC_22_07_either_one_in_the_latest_year_fails(
    tmp_path, x_preferred, x_subordinated
):
    p_result = judgeFlags(tmp_path, x_preferred, x_subordinated)

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE


@pytest.mark.parametrize(
    ("x_preferred", "x_subordinated", "x_labels"),
    [
        ("なし", None, ["劣後債の有無"]),
        (None, "なし", ["優先株・種類株の有無"]),
        (None, None, ["優先株・種類株の有無", "劣後債の有無"]),
    ],
)
def test_004_SPEC_07_unknown_flag_without_any_yes_is_missing(
    tmp_path, x_preferred, x_subordinated, x_labels
):
    p_result = judgeFlags(tmp_path, x_preferred, x_subordinated)

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert [gap.label for gap in p_result.gaps] == x_labels


def test_004_SPEC_07_flag_that_needs_review_is_neither_pass_nor_fail(tmp_path):
    p_review = item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある")

    p_result = judgeFlags(tmp_path, p_review, "なし")

    assert p_result.status == item_result.NEEDS_REVIEW
    assert p_result.mark is None


def test_004_SPEC_09_counting_years_do_not_stop_the_latest_year_rule(tmp_path):
    p_result = judgeFlags(tmp_path, "なし", "なし", {"judge_years": "五"})

    assert p_result.mark == "○"
    assert p_result.series[0].points == ()
    assert p_result.series[0].problem is not None


def buildLosses(x_losses, x_values=VALUES):
    """税引前利益 100 で、特別損失が YEARS の順に x_losses の会社。"""
    p_changesByYear = {
        year: {"extraordinary_loss": loss}
        for year, loss in zip(YEARS, x_losses, strict=True)
    }
    return buildYears(p_changesByYear, x_values={**x_values, "income_before_tax": 100})


@pytest.mark.parametrize(
    ("x_losses", "x_mark"),
    [([11, 11, 10, 10, 10], "○"), ([11, 11, 11, 10, 10], "×")],
    ids=["twice", "three-times"],
)
def test_004_AC_22_13_years_with_large_extraordinary_loss(tmp_path, x_losses, x_mark):
    p_result = judge(tmp_path, buildLosses(x_losses))["PL-8"]

    assert p_result.mark == x_mark
    assert p_result.status == item_result.HAS_VALUE


def test_004_SPEC_10_year_without_profit_before_tax_is_over_the_share(tmp_path):
    p_years = buildLosses([11, 0, 0, 0, 0])
    p_years[2022]["income_before_tax"] = 0
    p_years[2023]["income_before_tax"] = -100

    p_result = judge(tmp_path, p_years)["PL-8"]

    assert p_result.mark == "×"
    assert p_result.reasons == ("2022年度は分母が0以下", "2023年度は分母が0以下")


def test_004_SPEC_09_share_and_count_of_losses_come_from_the_rules(tmp_path):
    p_changes = {"PL-8": "{view: [配分], loss_share: 0.20, max_count: 0}"}
    p_exactDir = tmp_path / "exact"
    p_overDir = tmp_path / "over"
    p_exactDir.mkdir()
    p_overDir.mkdir()

    p_exact = judge(p_exactDir, buildLosses([20] * 5), p_changes)["PL-8"]
    p_over = judge(p_overDir, buildLosses([21, 0, 0, 0, 0]), p_changes)["PL-8"]

    assert p_exact.mark == "○"
    assert p_over.mark == "×"


def test_004_AC_22_14_owner_earnings_positive_in_all_years(tmp_path):
    p_result = judge(tmp_path, buildYears())["CF-1"]

    assert p_result.mark == "○"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.usedYears == YEARS


def test_004_AC_22_15_one_year_of_zero_owner_earnings_fails(tmp_path):
    p_years = buildYears({2023: {"net_income": 0}})

    p_result = judge(tmp_path, p_years)["CF-1"]

    assert p_result.mark == "×"


@pytest.mark.parametrize(
    ("x_ruleId", "x_item", "x_label"),
    [("PL-8", "extraordinary_loss", "特別損失"), ("CF-1", "net_income", "当期純利益")],
)
def test_004_SPEC_08_missing_years_of_the_recent_years(
    tmp_path, x_ruleId, x_item, x_label
):
    """1年だけなら除いて数え、全部の年度になければ「データ不足」。"""
    for name in ("one", "all"):
        (tmp_path / name).mkdir()
    p_one = judge(tmp_path / "one", buildYears({2022: {x_item: None}}))[x_ruleId]
    p_all = judge(
        tmp_path / "all", buildYears({year: {x_item: None} for year in YEARS})
    )[x_ruleId]

    assert p_one.status == item_result.HAS_VALUE
    assert p_one.usedYears == (2021, 2023, 2024, 2025)
    assert p_all.status == item_result.MISSING
    assert p_all.mark is None
    assert [(gap.label, gap.year) for gap in p_all.gaps] == [
        (x_label, year) for year in YEARS
    ]


@pytest.mark.parametrize("x_key", ["pass_years", "border_years"])
def test_004_SPEC_08_passing_years_do_not_stop_rules_without_them(tmp_path, x_key):
    p_results = judge(tmp_path, buildYears(), {x_key: "五"})

    assert p_results["PL-8"].mark == "○"
    assert p_results["CF-1"].mark == "○"


def test_004_SPEC_08_no_recent_year_is_not_judged_as_passing(tmp_path):
    p_changes = {"judge_years": 0, "pass_years": 0, "border_years": 0}

    p_results = judge(tmp_path, buildYears(), p_changes)

    for ruleId in ("PL-8", "CF-1"):
        assert p_results[ruleId].status == item_result.MISSING
        assert p_results[ruleId].mark is None


def buildCapex(x_capexes, x_netIncomes=None):
    """設備投資の支出が x_capexes、当期純利益が x_netIncomes（省くと毎年 100）の会社。"""
    return buildColumns(
        capex=[None if capex is None else -capex for capex in x_capexes],
        net_income=x_netIncomes or [100] * len(LONG_YEARS),
    )


@pytest.mark.parametrize(
    ("x_lastCapex", "x_mark"), [(140, "×"), (139, "○")], ids=["half", "below-half"]
)
def test_004_SPEC_08_capex_total_against_net_income_total(
    tmp_path, x_lastCapex, x_mark
):
    # 年度ごとでは半分を超える年があっても、合計どうしで比べる。
    p_years = buildCapex([40] * 9 + [x_lastCapex])

    p_result = judge(tmp_path, p_years)["CF-2"]

    assert p_result.mark == x_mark
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.result.value == Decimal(360 + x_lastCapex) / 1000
    assert p_result.resultLabel == "設備投資の合計÷当期純利益の合計"
    assert p_result.resultUnit == figures.PERCENT
    assert p_result.inputs == ("有形固定資産の取得による支出", "当期純利益")
    assert [(series.label, series.unit) for series in p_result.series] == [
        ("設備投資", figures.YEN),
        ("当期純利益", figures.YEN),
    ]
    assert p_result.usedYears == LONG_YEARS
    assert p_result.notes == ()


def test_004_SPEC_08_capex_totals_use_years_with_both_values(tmp_path):
    # 2016年度は当期純利益がないので、設備投資 1000 も足さない。
    p_years = buildCapex([1000] + [40] * 9, [None] + [100] * 9)

    p_result = judge(tmp_path, p_years)["CF-2"]

    assert p_result.mark == "○"
    assert p_result.result.value == Decimal("0.4")
    assert p_result.usedYears == LONG_YEARS[1:]
    assert p_result.notes == ("9年で計算",)


def test_004_AC_33_03_capex_of_only_two_years_is_missing(tmp_path):
    p_result = judge(tmp_path, buildCapex([None] * 8 + [10, 10]))["CF-2"]

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert p_result.reasons == ("値のある年度が5未満",)
    assert [gap.year for gap in p_result.gaps] == list(LONG_YEARS[:8])


@pytest.mark.parametrize("x_netIncome", [0, -100])
def test_004_SPEC_10_net_income_total_not_positive_fails_capex_rule(
    tmp_path, x_netIncome
):
    p_years = buildCapex([10] * 10, [x_netIncome] * 10)

    p_result = judge(tmp_path, p_years)["CF-2"]

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.reasons == ("分母が0以下",)


def buildDollar(x_closes, x_years, **x_columns):
    """(年度の値, 株価)。外の株数は 100 株で、年度末の終値が x_closes の会社。

    内部留保は毎年 10000（当期純利益 11000、配当 1000）。x_columns で項目を差し替える。
    """
    p_count = len(x_years)
    p_columns = {
        "shares_issued": [110] * p_count,
        "treasury_share_count": [10] * p_count,
        "net_income": [11000] * p_count,
        "dividends_paid": [-1000] * p_count,
        **x_columns,
    }
    p_prices = [
        builders.buildPrice(date(year + 1, 3, 31), str(close))
        for year, close in zip(x_years, x_closes, strict=True)
    ]
    return buildColumns(x_years, **p_columns), p_prices


def judgeDollar(x_dataDir, x_closes, x_years=YEARS, x_changes=None, **x_columns):
    p_years, p_prices = buildDollar(x_closes, x_years, **x_columns)
    return judge(x_dataDir, p_years, x_changes, x_prices=p_prices)["CF-4"]


@pytest.mark.parametrize(
    ("x_lastClose", "x_ratio", "x_mark"),
    [(1400, "1", "○"), (1396, "0.99", "×")],
    ids=["exactly-one", "below-one"],
)
def test_004_AC_22_18_market_cap_growth_against_retained_earnings(
    tmp_path, x_lastClose, x_ratio, x_mark
):
    # 内部留保は最も古い年度末の後の4年で 40000。
    p_result = judgeDollar(tmp_path, [1000, 1100, 900, 1200, x_lastClose])

    assert p_result.mark == x_mark
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.result.value == Decimal(x_ratio)
    assert p_result.resultLabel == "時価総額の増加÷内部留保の合計"
    assert p_result.resultUnit == figures.TIMES
    assert p_result.inputs == ("年度末の時価総額", "当期純利益", "配当金の支払額")
    p_marketCaps, p_retained = p_result.series
    assert (p_marketCaps.label, p_marketCaps.unit) == ("年度末の時価総額", figures.YEN)
    assert (p_retained.label, p_retained.unit) == ("内部留保", figures.YEN)
    assert listValues(p_marketCaps)[-1] == x_lastClose * 100
    assert listValues(p_retained)[-1] == 10000
    assert p_result.usedYears == YEARS
    assert p_result.notes == ("5年で計算",)


def test_004_AC_22_19_market_cap_of_four_years_is_missing(tmp_path):
    p_result = judgeDollar(tmp_path, [1000, 1100, 1200, 2000], YEARS[1:])

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert p_result.reasons == ("値のある年度が5未満",)


def test_004_AC_22_23_years_without_treasury_share_count_are_not_used(tmp_path):
    # 2019、2021年度は時価総額を出せないが、内部留保は9年分を足して 90000。
    p_treasury = [10] * 10
    p_treasury[3] = p_treasury[5] = None
    p_closes = [1000] * 9 + [1900]

    p_result = judgeDollar(
        tmp_path, p_closes, LONG_YEARS, treasury_share_count=p_treasury
    )

    assert p_result.mark == "○"
    assert p_result.result.value == 1
    assert p_result.usedYears == (2016, 2017, 2018, 2020, 2022, 2023, 2024, 2025)
    assert p_result.notes == ("8年で計算",)


def test_004_SPEC_08_retained_earnings_of_the_oldest_year_are_not_needed(tmp_path):
    p_result = judgeDollar(
        tmp_path,
        [1000, 1100, 900, 1200, 1400],
        net_income=[None, *[11000] * 4],
        dividends_paid=[None, *[-1000] * 4],
    )

    assert p_result.mark == "○"
    assert p_result.gaps == ()


@pytest.mark.parametrize(
    ("x_item", "x_value", "x_status", "x_label"),
    [
        ("net_income", None, item_result.MISSING, "当期純利益"),
        ("dividends_paid", None, item_result.MISSING, "配当金の支払額"),
        (
            "dividends_paid",
            item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある"),
            item_result.NEEDS_REVIEW,
            "配当金の支払額",
        ),
    ],
    ids=["net-income", "dividends", "needs-review"],
)
def test_004_SPEC_08_retained_earnings_between_the_year_ends_are_needed(
    tmp_path, x_item, x_value, x_status, x_label
):
    # 2019年度は時価総額を出せないが、間の年度なので内部留保は要る。
    p_treasury = [10] * 10
    p_treasury[3] = None
    p_values = [11000] * 10 if x_item == "net_income" else [-1000] * 10
    p_values[3] = x_value

    p_result = judgeDollar(
        tmp_path,
        [1000] * 9 + [2000],
        LONG_YEARS,
        treasury_share_count=p_treasury,
        **{x_item: p_values},
    )

    assert p_result.status == x_status
    assert p_result.mark is None
    assert [(gap.label, gap.year) for gap in p_result.gaps] == [(x_label, 2019)]


@pytest.mark.parametrize("x_dividends", [11000, 12000], ids=["zero", "negative"])
def test_004_SPEC_10_retained_earnings_total_not_positive_fails(tmp_path, x_dividends):
    p_result = judgeDollar(
        tmp_path, [1000, 1100, 900, 1200, 9000], dividends_paid=[-x_dividends] * 5
    )

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.reasons == ("分母が0以下",)


@pytest.mark.parametrize(
    ("x_ruleId", "x_line"),
    [
        ("CF-2", "{view: [堀], below: 0.90}"),
        ("CF-4", "{view: [配分], min: 1.1}"),
    ],
)
def test_004_SPEC_08_lines_of_the_total_rules_come_from_the_rules(
    tmp_path, x_ruleId, x_line
):
    p_years, p_prices = buildDollar(
        [1000, 1100, 900, 1200, 1400], YEARS, capex=[-8800] * 5
    )

    p_result = judge(tmp_path, p_years, {x_ruleId: x_line}, x_prices=p_prices)

    # 既定の線では CF-2 は ×（0.8）、CF-4 は ○（1.0）。
    assert p_result[x_ruleId].mark == ("○" if x_ruleId == "CF-2" else "×")


def test_004_SPEC_08_one_year_end_has_no_growth_of_market_cap(tmp_path):
    p_changes = {"min_long_years": 1}

    p_result = judgeDollar(tmp_path, [1000], (YEAR,), p_changes)

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert p_result.reasons == ("年度末が2つ未満",)


BUYBACK_LABEL = "自己株式の取得による支出"
# 年度末の時価総額は、外の株数 1億株×1,000円で 1,000億円。
BUYBACK_VALUES = {"shares_issued": 110_000_000, "treasury_share_count": 10_000_000}


def judgeBuybacks(
    x_dataDir, x_buybacks, x_years=LONG_YEARS, x_changes=None, **x_columns
):
    """自己株式の取得の支出が x_buybacks の会社の BS-13。年度末の終値は毎年 1,000円。

    None の取得額は、書類に記載がない。x_columns で株数の列を差し替える。
    """
    p_count = len(x_years)
    p_columns = {key: [value] * p_count for key, value in BUYBACK_VALUES.items()}
    p_columns.update(x_columns)
    p_columns["share_buybacks"] = [
        -amount if isinstance(amount, int) else amount for amount in x_buybacks
    ]
    p_prices = [builders.buildPrice(date(year + 1, 3, 31)) for year in x_years]
    p_years = buildColumns(x_years, **p_columns)
    return judge(x_dataDir, p_years, x_changes, x_prices=p_prices)["BS-13"]


@pytest.mark.parametrize(
    ("x_largest", "x_mark"),
    [(5 * OKU, "○"), (490_000_000, "×")],
    ids=["exactly-half-percent", "below"],
)
def test_004_AC_22_20_one_year_of_half_percent_of_market_cap(
    tmp_path, x_largest, x_mark
):
    p_result = judgeBuybacks(
        tmp_path,
        [OKU] * 4 + [x_largest] + [OKU] * 5,
        shares_issued=[100_000_000] * 10,
        treasury_share_count=[0] * 10,
    )

    assert p_result.mark == x_mark
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.gaps == ()
    assert p_result.usedYears == LONG_YEARS
    assert p_result.view == ("配分",)
    assert p_result.label == "自己株式"
    assert p_result.inputs == (BUYBACK_LABEL, "年度末の時価総額")
    p_ratios, p_amounts = p_result.series
    assert (p_ratios.label, p_ratios.unit) == (
        "自己株式の取得÷年度末の時価総額",
        figures.PERCENT,
    )
    assert (p_amounts.label, p_amounts.unit) == ("自己株式の取得", figures.YEN)
    assert listValues(p_ratios)[4] == Decimal(x_largest) / (1000 * OKU)
    assert listValues(p_amounts)[4] == x_largest


def test_004_AC_22_22_treasury_shares_are_taken_from_the_market_cap(tmp_path):
    p_result = judgeBuybacks(tmp_path, [0] * 9 + [5 * OKU])

    assert p_result.mark == "○"


def test_004_AC_22_25_met_year_passes_even_with_unknown_years(tmp_path):
    p_result = judgeBuybacks(tmp_path, [0] * 6 + [10 * OKU] + [None] * 3)

    assert p_result.mark == "○"
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.gaps == ()
    assert p_result.usedYears == LONG_YEARS[:7]


def test_004_AC_22_26_unknown_years_are_left_out(tmp_path):
    p_result = judgeBuybacks(tmp_path, [OKU] * 7 + [None] * 3)

    assert p_result.status == item_result.HAS_VALUE
    assert p_result.mark == "×"
    assert p_result.usedYears == LONG_YEARS[:7]
    assert p_result.notes == ("7年で計算",)


def test_004_AC_22_26_no_known_year_is_missing(tmp_path):
    p_result = judgeBuybacks(tmp_path, [None] * 10)

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert [(gap.label, gap.year) for gap in p_result.gaps] == [
        (BUYBACK_LABEL, year) for year in LONG_YEARS
    ]


@pytest.mark.parametrize(
    ("x_largest", "x_mark"), [(5 * OKU, "○"), (OKU, "×")], ids=["met", "not-met"]
)
def test_004_AC_22_27_only_three_saved_years(tmp_path, x_largest, x_mark):
    p_result = judgeBuybacks(tmp_path, [OKU, x_largest, OKU], LONG_YEARS[-3:])

    assert p_result.mark == x_mark
    assert p_result.status == item_result.HAS_VALUE
    assert p_result.gaps == ()


def test_004_AC_22_28_zero_buyback_without_treasury_count_is_known(tmp_path):
    p_treasury = [10_000_000] * 10
    p_treasury[1] = None
    p_buybacks = [OKU] * 10
    p_buybacks[1] = 0

    p_result = judgeBuybacks(tmp_path, p_buybacks, treasury_share_count=p_treasury)

    assert p_result.mark == "×"
    assert p_result.status == item_result.HAS_VALUE


def test_004_AC_22_29_shares_issued_are_used_without_treasury_count(tmp_path):
    # 株価×発行済株式数は 1,100億円。その 0.5% ちょうど。
    p_treasury = [10_000_000] * 10
    p_treasury[1] = None
    p_buybacks = [OKU] * 10
    p_buybacks[1] = 550_000_000

    p_result = judgeBuybacks(tmp_path, p_buybacks, treasury_share_count=p_treasury)

    assert p_result.mark == "○"
    assert p_result.status == item_result.HAS_VALUE


def test_004_AC_22_30_below_the_line_without_treasury_count_is_unknown(tmp_path):
    p_treasury = [10_000_000] * 10
    p_treasury[1] = None
    p_buybacks = [OKU] * 10
    p_buybacks[1] = 539_000_000

    p_result = judgeBuybacks(tmp_path, p_buybacks, treasury_share_count=p_treasury)

    # 分からない2017年度は除き、残りの9年で決める。
    assert p_result.mark == "×"
    assert 2017 not in p_result.usedYears
    assert p_result.notes == ("9年で計算",)


BUYBACK_REVIEW = item_result.ItemResult(None, item_result.NEEDS_REVIEW, "候補が2つある")


@pytest.mark.parametrize(
    ("x_first", "x_second", "x_status", "x_mark"),
    [
        (BUYBACK_REVIEW, OKU, item_result.HAS_VALUE, "×"),
        (BUYBACK_REVIEW, None, item_result.HAS_VALUE, "×"),
        (BUYBACK_REVIEW, 5 * OKU, item_result.HAS_VALUE, "○"),
    ],
    ids=["only-needs-review", "with-missing", "with-a-met-year"],
)
def test_004_SPEC_22_years_that_need_review(
    tmp_path, x_first, x_second, x_status, x_mark
):
    p_result = judgeBuybacks(tmp_path, [x_first, x_second] + [OKU] * 8)

    assert p_result.status == x_status
    assert p_result.mark == x_mark


def test_004_SPEC_22_year_without_market_cap_is_unknown(tmp_path):
    # 2017年度は発行済株式数もないので、どちらの時価総額も出せない。
    p_issued = [110_000_000] * 10
    p_issued[1] = None

    p_result = judgeBuybacks(tmp_path, [OKU] * 10, shares_issued=p_issued)

    assert p_result.mark == "×"
    assert 2017 not in p_result.usedYears


def test_004_SPEC_22_line_and_years_come_from_the_rules(tmp_path):
    # 10年より前の年度の取得は数えない。8年にすると 2017年度も数えない。
    p_years = (2015, *LONG_YEARS)
    p_buybacks = [50 * OKU, 0, 6 * OKU] + [OKU] * 8
    p_changes = {"long_years": 8, "BS-13": "{view: [配分], min: 0.001}"}
    p_tenDir = tmp_path / "ten"
    p_eightDir = tmp_path / "eight"
    p_tenDir.mkdir()
    p_eightDir.mkdir()

    p_ten = judgeBuybacks(p_tenDir, p_buybacks, p_years)
    p_eight = judgeBuybacks(p_eightDir, p_buybacks, p_years, {"long_years": 8})
    p_low = judgeBuybacks(tmp_path, p_buybacks, p_years, p_changes)

    assert p_ten.mark == "○"
    assert p_ten.usedYears == LONG_YEARS
    assert p_eight.mark == "×"
    # 線を 0.1% にすると、毎年の 1億円でも満たす。
    assert p_low.mark == "○"


@pytest.mark.parametrize(
    ("x_changes", "x_ruleId"),
    [
        ({"long_years": "十"}, "common.long_years"),
        ({"min_long_years": "五"}, "common.min_long_years"),
        ({"BS-13": "{view: [配分]}"}, "BS-13"),
    ],
)
def test_004_SPEC_22_unreadable_rule_stops_the_judgement(tmp_path, x_changes, x_ruleId):
    p_result = judgeBuybacks(tmp_path, [5 * OKU] * 10, x_changes=x_changes)

    assert p_result.status == figures.UNREADABLE_RULE
    assert p_result.mark is None
    assert p_result.reasons == (
        f"ルールを読み取れない（context/rules-params.yaml、{x_ruleId}）",
    )


def test_004_SPEC_22_undecided_line_shows_only_numbers(tmp_path):
    p_changes = {"BS-13": "{view: [配分], min: 未定}"}

    p_result = judgeBuybacks(tmp_path, [5 * OKU] * 10, x_changes=p_changes)

    assert p_result.status == figures.UNDECIDED
    assert p_result.mark is None
    assert len(p_result.series[0].points) == 10


def test_004_SPEC_22_no_year_is_not_judged(tmp_path):
    p_result = judgeBuybacks(tmp_path, [5 * OKU] * 10, x_changes={"long_years": 0})

    assert p_result.status == item_result.MISSING
    assert p_result.mark is None


# 数字だけの項目が全部そろう値。
NUMBER_VALUES = {**VALUES, "share_buybacks": -20, "dividends_paid": -50}
# 当期純利益が毎年10ずつ増える。増えた額は90、内部留保は2017〜2025年度で900。
GROWING_PROFITS = {
    year: {"net_income": 100 + 10 * index} for index, year in enumerate(LONG_YEARS)
}


def judgeNumbers(x_dataDir, x_changesByYear=None, x_years=LONG_YEARS, x_changes=None):
    """NUMBER_VALUES で、年度末の終値が毎年 1,000円の会社の判定。"""
    p_years = buildYears(x_changesByYear, x_years, NUMBER_VALUES)
    p_prices = [builders.buildPrice(date(year + 1, 3, 31)) for year in x_years]
    return judge(x_dataDir, p_years, x_changes, x_prices=p_prices)


def test_004_AC_23_01_numbers_only_items_show_values_without_marks(tmp_path):
    p_results = judgeNumbers(tmp_path, GROWING_PROFITS)

    for ruleId in NUMBER_IDS:
        assert p_results[ruleId].mark is None
        assert p_results[ruleId].status == figures.NOT_JUDGED
        assert p_results[ruleId].gaps == ()
        assert p_results[ruleId].reasons == ()
    p_shown = [p_results[ruleId] for ruleId in SHOWN_IDS]
    assert [
        [
            (series.label, series.unit, series.points[-1][1].value)
            for series in result.series
        ]
        for result in p_shown
    ] == [
        [("流動比率（参考）", figures.TIMES, 3)],
        [("無形固定資産", figures.YEN, 50)],
        [("短期と長期の負債", figures.TIMES, Decimal("0.5"))],
        [("研究開発費", figures.PERCENT, Decimal("0.05"))],
        [
            ("配当", figures.YEN, 50),
            ("自己株式の取得", figures.YEN, 20),
            ("年度末の株価", figures.PRICE, 1000),
        ],
    ]
    for result in p_shown:
        assert result.usedYears == YEARS
        assert tuple(year for year, _ in result.series[0].points) == YEARS
        assert result.result is None
    assert [result.inputs for result in p_shown] == [
        ("流動資産合計", "流動負債合計"),
        ("無形固定資産",),
        (
            "短期借入金",
            "1年内返済予定の長期借入金",
            "長期借入金",
            "社債（1年内償還予定を含む）",
        ),
        ("研究開発費", "売上総利益"),
        ("配当金の支払額", "自己株式の取得による支出", "年度末の株価"),
    ]


def test_004_AC_23_01_profit_growth_against_retained_earnings(tmp_path):
    p_result = judgeNumbers(tmp_path, GROWING_PROFITS)["CF-6"]

    assert p_result.result.value == Decimal("0.1")
    assert p_result.resultLabel == "増加した利益÷内部留保の合計"
    assert p_result.resultUnit == figures.TIMES
    assert p_result.usedYears == LONG_YEARS
    assert p_result.notes == ()
    assert p_result.inputs == ("当期純利益", "配当金の支払額")
    p_profits, p_retained = p_result.series
    assert (p_profits.label, p_profits.unit) == ("当期純利益", figures.YEN)
    assert (p_retained.label, p_retained.unit) == ("内部留保", figures.YEN)
    assert listValues(p_profits)[-1] == 190
    assert listValues(p_retained)[-1] == 140


def test_004_AC_23_02_very_bad_values_get_no_mark(tmp_path):
    p_bad = {
        "current_assets": 1,
        "current_liabilities": 100_000,
        "intangible_assets": 1_000_000,
        "rd_expenses": 100_000,
        "short_term_borrowings": 100_000,
        "share_buybacks": 0,
        "dividends_paid": 0,
    }
    # 利益は毎年減る。
    p_changesByYear = {
        year: {**p_bad, "net_income": 1000 - 100 * index}
        for index, year in enumerate(LONG_YEARS)
    }

    p_results = judgeNumbers(tmp_path, p_changesByYear)

    for ruleId in NUMBER_IDS:
        assert p_results[ruleId].mark is None
        assert p_results[ruleId].status == figures.NOT_JUDGED
    assert p_results["CF-6"].result.value < 0


def test_004_AC_07_01_missing_research_cost_is_shown_with_the_item_name(tmp_path):
    p_changes = {year: {"rd_expenses": None} for year in LONG_YEARS}

    p_results = judgeNumbers(tmp_path, p_changes)

    p_result = p_results["PL-3"]
    assert p_result.status == item_result.MISSING
    assert p_result.mark is None
    assert [(gap.label, gap.year) for gap in p_result.gaps] == [
        ("研究開発費", year) for year in YEARS
    ]
    assert p_results["BS-4"].status == figures.NOT_JUDGED


def test_004_SPEC_24_missing_year_stays_in_the_series(tmp_path):
    p_result = judgeNumbers(tmp_path, {2022: {"intangible_assets": None}})["BS-7"]

    assert p_result.status == figures.NOT_JUDGED
    assert p_result.notes == ("4年で計算",)
    assert listValues(p_result.series[0]) == [50, None, 50, 50, 50]


def test_004_SPEC_24_value_that_needs_review_is_shown_as_such(tmp_path):
    p_changes = {year: {"current_assets": BUYBACK_REVIEW} for year in LONG_YEARS}

    p_result = judgeNumbers(tmp_path, p_changes)["BS-4"]

    assert p_result.status == item_result.NEEDS_REVIEW
    assert {gap.label for gap in p_result.gaps} == {"流動資産合計"}


def test_004_SPEC_24_year_without_positive_denominator_is_shown_as_a_reason(
    tmp_path,
):
    p_changesByYear = {YEAR: {"long_term_borrowings": 0, "bonds": 0}}

    p_result = judgeNumbers(tmp_path, p_changesByYear)["BS-8"]

    assert p_result.status == figures.NOT_JUDGED
    assert p_result.reasons == ("2025年度は分母が0以下",)
    assert p_result.series[0].points[-1][1].status == figures.UNCOMPUTABLE


def test_004_SPEC_24_year_end_price_is_on_the_latest_split_basis(tmp_path):
    p_prices = [
        builders.buildPrice(date(2025, 3, 31), "1000"),
        builders.buildPrice(date(2025, 6, 2), "500", "0.5"),
        builders.buildPrice(date(2026, 3, 31), "600"),
    ]
    p_years = buildYears(x_values=NUMBER_VALUES)

    p_result = judge(tmp_path, p_years, x_prices=p_prices)["CF-5"]

    assert listValues(p_result.series[2])[-2:] == [500, 600]


@pytest.mark.parametrize(
    ("x_changes", "x_ruleId", "x_stopped"),
    [
        ({"judge_years": "五"}, "common.judge_years", SHOWN_IDS),
        ({"long_years": "十"}, "common.long_years", ("CF-6",)),
        ({"min_long_years": "五"}, "common.min_long_years", ("CF-6",)),
        ({"BS-7": "{view: 堀}"}, "BS-7", ("BS-7",)),
    ],
)
def test_004_SPEC_24_unreadable_rule_stops_the_numbers(
    tmp_path, x_changes, x_ruleId, x_stopped
):
    p_results = judgeNumbers(tmp_path, x_changes=x_changes)

    for ruleId in NUMBER_IDS:
        p_result = p_results[ruleId]
        assert (p_result.status == figures.UNREADABLE_RULE) == (ruleId in x_stopped)
        if ruleId in x_stopped:
            assert p_result.reasons == (
                f"ルールを読み取れない（context/rules-params.yaml、{x_ruleId}）",
            )


@pytest.mark.parametrize(
    ("x_count", "x_status", "x_notes"),
    [(5, figures.NOT_JUDGED, ("5年で計算",)), (4, item_result.MISSING, ())],
    ids=["five-years", "four-years"],
)
def test_004_SPEC_25_at_least_five_years_are_needed(
    tmp_path, x_count, x_status, x_notes
):
    p_years = LONG_YEARS[-x_count:]

    p_result = judgeNumbers(tmp_path, x_years=p_years)["CF-6"]

    assert p_result.status == x_status
    assert p_result.usedYears == p_years
    assert p_result.notes == x_notes
    p_reasons = () if x_count == 5 else ("値のある年度が5未満",)
    assert p_result.reasons == p_reasons


@pytest.mark.parametrize(
    ("x_item", "x_value", "x_status", "x_label"),
    [
        ("net_income", None, item_result.MISSING, "当期純利益"),
        ("dividends_paid", None, item_result.MISSING, "配当金の支払額"),
        ("dividends_paid", BUYBACK_REVIEW, item_result.NEEDS_REVIEW, "配当金の支払額"),
    ],
    ids=["net-income", "dividends", "needs-review"],
)
def test_004_SPEC_25_values_between_the_two_ends_are_needed(
    tmp_path, x_item, x_value, x_status, x_label
):
    p_result = judgeNumbers(tmp_path, {2019: {x_item: x_value}})["CF-6"]

    assert p_result.status == x_status
    assert p_result.result is None
    assert [(gap.label, gap.year) for gap in p_result.gaps] == [(x_label, 2019)]


def test_004_SPEC_25_dividends_of_the_oldest_year_are_not_needed(tmp_path):
    p_changesByYear = {2016: {"dividends_paid": None}}

    p_result = judgeNumbers(tmp_path, p_changesByYear)["CF-6"]

    assert p_result.status == figures.NOT_JUDGED
    assert p_result.gaps == ()


@pytest.mark.parametrize("x_dividends", [250, 300], ids=["zero", "negative"])
def test_004_SPEC_25_retained_earnings_total_not_positive_cannot_be_computed(
    tmp_path, x_dividends
):
    p_changesByYear = {year: {"dividends_paid": -x_dividends} for year in LONG_YEARS}

    p_result = judgeNumbers(tmp_path, p_changesByYear)["CF-6"]

    assert p_result.status == figures.UNCOMPUTABLE
    assert p_result.mark is None
    assert p_result.reasons == ("分母が0以下",)


def test_004_SPEC_25_one_year_has_no_growth_of_profit(tmp_path):
    p_results = judgeNumbers(tmp_path, x_years=(YEAR,), x_changes={"min_long_years": 1})

    p_result = p_results["CF-6"]
    assert p_result.status == item_result.MISSING
    assert p_result.reasons == ("年度が2つ未満",)


# 28項目のどれにも使う数字がある値。
FULL_VALUES = {**NUMBER_VALUES, **BUYBACK_VALUES}
# 直近5年を数える項目（同じ業種の指定が要る BS-2 を除く）と、10年で見る項目。
FIVE_YEAR_IDS = ("BS-1", "BS-5", "BS-9", "BS-10", "BS-14", "PL-1", "PL-2")
FIVE_YEAR_IDS += ("PL-4", "PL-5", "PL-6", "PL-8", "CF-1", "CF-3")
TEN_YEAR_IDS = (*LONG_IDS, "CF-4")
LACKING = (item_result.MISSING, item_result.NEEDS_REVIEW)


def judgeFull(x_dataDir, x_years=LONG_YEARS, **x_options):
    """FULL_VALUES で、年度末の終値が毎年 1,000円の会社の判定。"""
    p_years = buildYears(x_years=x_years, x_values=FULL_VALUES)
    p_prices = [builders.buildPrice(date(year + 1, 3, 31)) for year in x_years]
    return judge(x_dataDir, p_years, x_prices=p_prices, **x_options)


def judgeAll(x_dataDir, x_judgements, x_changes=None, x_documentVersion="1.0"):
    """judgeTotal の結果。"""
    p_rules = builders.buildRules(x_dataDir, x_changes, x_documentVersion)
    with figures.exactContext():
        return judging.judgeTotal(tuple(x_judgements), p_rules)


def buildMarked(x_bsMarks, x_plcfMarks, x_safetyIds=()):
    """BS と PL・CF の番号順に印を付けた28項目。印の文字がない項目は印なし。"""
    p_judgements = []
    for ids, marks in ((BS_IDS, x_bsMarks), (RULE_IDS[14:], x_plcfMarks)):
        for index, ruleId in enumerate(ids):
            p_mark = marks[index] if index < len(marks) else None
            p_status = figures.NOT_JUDGED if p_mark is None else item_result.HAS_VALUE
            p_view = ("安全",) if ruleId in x_safetyIds else ("堀",)
            p_judgements.append(
                judging.Judgement(ruleId, ruleId, p_mark, p_status, view=p_view)
            )
    return p_judgements


def countJudged(x_total):
    return (
        x_total.bsPassed,
        x_total.bsJudged,
        x_total.plcfPassed,
        x_total.plcfJudged,
    )


def test_004_AC_04_01_rule_without_its_value_stops_only_that_item(tmp_path):
    p_changes = {"PL-1": "{view: [堀]}"}

    p_results = judgeFull(tmp_path, x_changes=p_changes)

    p_result = p_results["PL-1"]
    assert p_result.status == figures.UNREADABLE_RULE
    assert p_result.mark is None
    assert p_result.reasons == (
        "ルールを読み取れない（context/rules-params.yaml、PL-1）",
    )
    assert p_results["PL-2"].mark == "○"
    assert [
        ruleId
        for ruleId, result in p_results.items()
        if result.status == figures.UNREADABLE_RULE
    ] == ["PL-1"]


def test_004_AC_05_01_undecided_value_counts_as_neither(tmp_path):
    p_decided = judgeAll(tmp_path, judgeFull(tmp_path).values())
    p_dir = tmp_path / "undecided"
    p_dir.mkdir()
    p_changes = {"PL-1": "{view: [堀], min: 未定}"}

    p_results = judgeFull(p_dir, x_changes=p_changes)
    p_total = judgeAll(p_dir, p_results.values(), p_changes)

    assert p_results["PL-1"].status == figures.UNDECIDED
    assert p_results["PL-1"].mark is None
    assert p_total.plcfPassed == p_decided.plcfPassed - 1
    assert p_total.plcfJudged == p_decided.plcfJudged - 1


def test_004_AC_06_01_all_items_have_a_value_or_a_status(tmp_path):
    p_results = judgeFull(tmp_path)

    assert list(p_results) == RULE_IDS
    for result in p_results.values():
        assert result.status
        assert (result.mark is not None) == (result.status == item_result.HAS_VALUE)
        for series in result.series:
            assert tuple(year for year, _ in series.points[-5:]) == YEARS


def test_004_AC_06_02_three_years_are_not_filled_up(tmp_path):
    p_saved = YEARS[-3:]

    p_results = judgeFull(tmp_path, x_years=p_saved)

    for ruleId in FIVE_YEAR_IDS:
        assert set(p_results[ruleId].usedYears) <= set(p_saved)
    for result in p_results.values():
        for series in result.series:
            for year, figure in series.points:
                if year not in p_saved:
                    assert figure.value is None
                    assert figure.status == item_result.MISSING


def test_004_AC_07_04_complete_values_show_no_lacking_status(tmp_path):
    p_results = judgeFull(tmp_path)

    for result in p_results.values():
        assert result.status not in LACKING
        assert result.gaps == ()
        for series in result.series:
            assert [f for _, f in series.points if f.status in LACKING] == []
    assert judgeAll(tmp_path, p_results.values()).missingCount == 0


@pytest.mark.parametrize(
    "x_sector",
    ["銀行業", "保険業"],
    ids=["004-AC-08-01-bank", "004-AC-08-02-insurance"],
)
def test_004_AC_08_01_and_004_AC_08_02_excluded_sector_is_not_judged(
    tmp_path, x_sector
):
    p_results = judgeFull(tmp_path, x_sector=x_sector)
    p_total = judgeAll(tmp_path, p_results.values())

    for result in p_results.values():
        assert result.status == figures.EXCLUDED
        assert result.mark is None
        assert result.result is None
        assert result.reasons == ()
        assert result.gaps == ()
    # 保存した数字の表は出す。
    assert listValues(p_results["PL-1"].series[0]) == [Decimal("0.5")] * 5
    assert p_total.status == "対象外"
    assert countJudged(p_total) == (0, 0, 0, 0)
    assert p_total.failedSafety == ()
    assert p_total.excludedCount == 28
    assert p_total.missingCount == 0


def test_004_AC_08_03_other_financing_business_is_judged(tmp_path):
    p_otherDir = tmp_path / "other"
    p_otherDir.mkdir()
    p_usual = judgeFull(tmp_path)

    p_results = judgeFull(p_otherDir, x_sector="その他金融業")

    assert [(r.rule_id, r.mark, r.status) for r in p_results.values()] == [
        (r.rule_id, r.mark, r.status) for r in p_usual.values()
    ]
    assert p_results["PL-1"].mark == "○"


def test_004_AC_09_01_eighty_percent_without_safety_failure_is_met(tmp_path):
    p_marks = "○" * 8 + "×" * 2

    p_total = judgeAll(tmp_path, buildMarked(p_marks, p_marks))

    assert p_total.status == "満たす"
    assert countJudged(p_total) == (8, 10, 8, 10)
    assert p_total.failedSafety == ()


def test_004_AC_09_02_one_safety_failure_is_not_met(tmp_path):
    p_marks = "○" * 8 + "×" * 2

    p_total = judgeAll(tmp_path, buildMarked(p_marks, p_marks, ("BS-10",)))

    assert p_total.status == "満たさない"
    assert p_total.failedSafety == ("BS-10",)


@pytest.mark.parametrize(
    ("x_marks", "x_status"),
    [
        ("○" * 7 + "×" * 3, "満たす"),
        ("○" * 7 + "△" * 3, "満たす"),
        ("○" * 9 + "×" * 4, "満たさない"),
    ],
    ids=["seventy", "triangle-is-not-passed", "below-seventy"],
)
def test_004_AC_09_03_pass_rate_of_exactly_seventy_percent(tmp_path, x_marks, x_status):
    p_full = "○" * 14

    assert judgeAll(tmp_path, buildMarked(x_marks, p_full)).status == x_status
    assert judgeAll(tmp_path, buildMarked(p_full, x_marks)).status == x_status


@pytest.mark.parametrize(
    ("x_bsMarks", "x_plcfMarks", "x_status"),
    [
        ("○" * 6, "○" * 11, "満たす"),
        ("○" * 4 + "×" * 2, "○" * 11, "満たさない"),
        ("○" * 5, "○" * 11, "判定できない"),
        ("○" * 11, "○" * 5, "判定できない"),
    ],
    ids=["six", "six-judged-by-rate", "five-bs", "five-plcf"],
)
def test_004_AC_09_04_six_judged_items_are_needed_in_each_table(
    tmp_path, x_bsMarks, x_plcfMarks, x_status
):
    p_total = judgeAll(tmp_path, buildMarked(x_bsMarks, x_plcfMarks))

    assert p_total.status == x_status


def test_004_AC_23_02_very_bad_values_are_not_counted_in_the_total(tmp_path):
    p_bad = {
        "current_assets": 1,
        "intangible_assets": 1_000_000,
        "rd_expenses": 100_000,
    }
    p_changesByYear = {year: p_bad for year in LONG_YEARS}
    p_results = judgeNumbers(tmp_path, p_changesByYear)

    p_total = judgeAll(tmp_path, p_results.values())

    p_others = [r for r in p_results.values() if r.rule_id not in NUMBER_IDS]
    assert countJudged(p_total) == countJudged(judgeAll(tmp_path, p_others))
    assert p_total.bsJudged + p_total.plcfJudged == sum(
        r.mark is not None for r in p_others
    )


def test_004_AC_24_02_five_years_are_judged(tmp_path):
    p_results = judgeFull(tmp_path, x_years=YEARS)

    for ruleId in FIVE_YEAR_IDS:
        assert p_results[ruleId].status == item_result.HAS_VALUE
        assert p_results[ruleId].mark is not None
    for ruleId in TEN_YEAR_IDS:
        assert p_results[ruleId].status == item_result.HAS_VALUE
        assert p_results[ruleId].mark is not None
        assert "5年で計算" in p_results[ruleId].notes


def test_004_AC_24_03_three_years_like_5016_are_judged(tmp_path):
    """保存したルール（1年分から判定）なら、3年分でも合格の数を出す。"""
    p_changes = {"min_long_years": 1}
    p_results = judgeFull(
        tmp_path, x_years=YEARS[-3:], x_sector="非鉄金属", x_changes=p_changes
    )
    p_total = judgeAll(tmp_path, p_results.values(), p_changes)

    for ruleId in (*FIVE_YEAR_IDS, *TEN_YEAR_IDS):
        assert p_results[ruleId].status != item_result.MISSING, ruleId
    assert p_total.status != "判定できない"


def test_004_SPEC_14_counts_of_each_view_and_status(tmp_path):
    p_judgements = [
        judging.Judgement("BS-1", "a", "○", item_result.HAS_VALUE, view=("安全", "堀")),
        judging.Judgement("BS-6", "b", "○", item_result.HAS_VALUE, view=("配分",)),
        judging.Judgement("BS-9", "c", "△", item_result.HAS_VALUE, view=("安全",)),
        judging.Judgement("PL-1", "d", "○", item_result.HAS_VALUE, view=("堀",)),
        judging.Judgement("PL-2", "e", None, item_result.MISSING, view=("堀",)),
    ]

    p_total = judgeAll(tmp_path, p_judgements)

    assert p_total.bsViewPassed == {"堀": 1, "安全": 1, "配分": 1}
    assert p_total.failedSafety == ()
    assert (p_total.missingCount, p_total.excludedCount) == (1, 0)


@pytest.mark.parametrize(
    ("x_line", "x_marks", "x_status"),
    [
        ("{pass_rate: 0.80, min_judged: 6}", "○" * 7 + "×" * 3, "満たさない"),
        ("{pass_rate: 0.70, min_judged: 7}", "○" * 6, "判定できない"),
        # 下限が0でも、印の付いた項目がなければ判定できない。
        ("{pass_rate: 0.70, min_judged: 0}", "", "判定できない"),
    ],
    ids=["pass-rate", "min-judged", "nothing-judged"],
)
def test_004_SPEC_14_the_line_comes_from_the_rules(tmp_path, x_line, x_marks, x_status):
    p_total = judgeAll(tmp_path, buildMarked(x_marks, x_marks), {"B-310": x_line})

    assert p_total.status == x_status


def test_004_SPEC_06_unreadable_total_line_stops_only_the_total(tmp_path):
    p_changes = {"B-310": "{pass_rate: 七割, min_judged: 6}"}
    p_results = judgeFull(tmp_path, x_changes=p_changes)

    p_total = judgeAll(tmp_path, p_results.values(), p_changes)

    assert p_results["PL-1"].mark == "○"
    assert p_total.status == figures.UNREADABLE_RULE
    assert p_total.plcfJudged > 0


@pytest.mark.parametrize(
    ("x_options", "x_reason"),
    [
        (
            {"x_changes": {"excluded_sectors": "{names: 銀行業}"}},
            "ルールを読み取れない（context/rules-params.yaml、B-306）",
        ),
        (
            {"x_documentVersion": None},
            "版を読み取れない（context/buffett-analysis.md）",
        ),
    ],
    ids=["excluded-sectors", "document-version"],
)
def test_004_SPEC_13_unreadable_rules_stop_the_financial_judgement(
    tmp_path, x_options, x_reason
):
    p_results = judgeFull(tmp_path, **x_options)
    p_total = judgeAll(tmp_path, p_results.values(), **x_options)

    for result in p_results.values():
        assert result.status == figures.UNREADABLE_RULE
        assert result.mark is None
        assert result.result is None
        assert result.reasons == (x_reason,)
    assert listValues(p_results["PL-1"].series[0]) == [Decimal("0.5")] * 5
    assert p_total.status == figures.UNREADABLE_RULE
    assert countJudged(p_total) == (0, 0, 0, 0)


def test_004_SPEC_13_excluded_sector_stays_excluded_without_the_document(tmp_path):
    p_results = judgeFull(tmp_path, x_sector="銀行業", x_documentVersion=None)
    p_total = judgeAll(tmp_path, p_results.values(), x_documentVersion=None)

    assert {r.status for r in p_results.values()} == {figures.EXCLUDED}
    assert p_total.status == "対象外"
