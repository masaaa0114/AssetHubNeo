"""004: 表示の丸め、表、実行の結果の形、会社ごとの文書（004-SPEC-19、29）。"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from assethub.clock import JST
from assethub.data import item_result
from assethub.evaluate import company_report, figures, markdown, run, valuation
from tests import evaluate_builders as builders

OKU = 100_000_000
# 2016〜2025年度。
YEARS = tuple(range(2016, 2026))
RECENT_YEARS = YEARS[-5:]
# 毎年の値。ROE 10%、粗利率 40%、営業利益率 20%、株価 1,000円で PER 10倍。
REPORT_VALUES = {
    "net_sales": 1000 * OKU,
    "gross_profit": 400 * OKU,
    "operating_income": 200 * OKU,
    "net_income": 100 * OKU,
    "dividends_paid": 0,
    "share_buybacks": 0,
    "capex": 20 * OKU,
    "equity": 1000 * OKU,
    "net_assets": 1000 * OKU,
    "treasury_shares": 0,
    "total_liabilities": 500 * OKU,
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
    "operating_cf": 150 * OKU,
    "investing_cf": -30 * OKU,
}
NONFERROUS = {
    "58010": "架空金属1",
    "58020": "架空金属2",
    "58030": "架空金属3",
    "57130": "架空金属4",
}
OTHERS = {
    "50160": ("架空石油", "石油・石炭製品"),
    "72020": ("架空自動車", "輸送用機器"),
    "94330": ("架空通信", "情報・通信業"),
    "67580": ("架空電機", "電気機器"),
    "83060": ("架空銀行", "銀行業"),
}
NO_PEERS = "該当なし（同じ業種の指定がない）"


def saveReportCompanies(x_dataDir, x_companies, x_changes=None):
    """x_companies は {証券コード: (社名, 業種)}。x_changes は {年度: 変える値}。

    3月決算で、毎年の3月末と 2026-12-24 に終値 1,000円の株価を保存する。
    """
    with builders.openSavedDb(x_dataDir) as p_conn:
        for code, (name, sector) in x_companies.items():
            builders.saveCompany(p_conn, code, name, sector)
            for year in YEARS:
                p_values = {**REPORT_VALUES, **(x_changes or {}).get(year, {})}
                builders.saveYear(p_conn, code, date(year + 1, 3, 31), p_values)
            p_days = [date(year + 1, 3, 31) for year in YEARS]
            p_days.append(date(2026, 12, 24))
            builders.savePrices(
                p_conn, code, [builders.buildPrice(day) for day in p_days]
            )


def buildReports(x_dataDir, x_companies, x_ruleChanges=None, x_changes=None):
    """(EvaluateRun, {証券コード: 会社ごとの文書})。"""
    saveReportCompanies(x_dataDir, x_companies, x_changes)
    p_rules = builders.buildReportRules(x_dataDir, x_ruleChanges)
    p_run = builders.buildRun(x_dataDir, p_rules, tuple(x_companies))
    p_reports = {
        each.saved.company.code: company_report.buildCompanyReport(p_run, each)
        for each in p_run.evaluations
    }
    return p_run, p_reports


def buildReport(x_dataDir, x_sector="卸売業", **x_options):
    """1社だけの (EvaluateRun, 文書)。"""
    p_run, p_reports = buildReports(
        x_dataDir, {"80010": ("架空商事", x_sector)}, **x_options
    )
    return p_run, p_reports["80010"]


def getChapter(x_report, x_number):
    """「## 〈番号〉.」の章の文字。"""
    p_start = x_report.index(f"## {x_number}. ")
    p_end = x_report.find("\n## ", p_start + 1)
    return x_report[p_start:] if p_end < 0 else x_report[p_start:p_end]


def getRow(x_text, x_first):
    """最初の欄が x_first の、表の行の欄。"""
    p_line = next(
        line for line in x_text.splitlines() if line.startswith(f"| {x_first} |")
    )
    return p_line.removeprefix("| ").removesuffix(" |").split(" | ")


def test_004_AC_12_01_every_company_has_the_tables_of_items_5_and_6(tmp_path):
    p_companies = {code: (name, "非鉄金属") for code, name in NONFERROUS.items()}
    p_companies |= OTHERS

    p_run, p_reports = buildReports(tmp_path, p_companies)

    assert len(p_reports) == 9
    for code, report in p_reports.items():
        p_item5 = getChapter(report, 5)
        p_item6 = getChapter(report, 6)
        for judgement in p_run.evaluations[0].judgements:
            assert getRow(p_item6, judgement.rule_id)[1] == judgement.label
        assert getRow(p_item6, "PER")[1] == "10.00倍"
        if code not in NONFERROUS:
            assert NO_PEERS in p_item5
            assert "|" not in p_item5
            continue
        assert NO_PEERS not in p_item5
        for name in NONFERROUS.values():
            assert getRow(p_item5, name)[1:] == [
                "2026-03-31",
                "40.0％",
                "20.0％",
                "10.0％",
                "未作成（005 で扱う）",
                "未作成（005 で扱う）",
            ]


def test_004_AC_12_01_heading_shows_the_company_the_data_and_the_rules(tmp_path):
    p_run, p_report = buildReport(tmp_path)

    p_saved = p_run.evaluations[0].saved
    p_heading = p_report[: p_report.index("## 5. ")].splitlines()
    assert p_heading[0] == "# 架空商事（80010）"
    assert "- 分析日：2026-12-25" in p_heading
    assert "- データの年度：2016年度〜2025年度" in p_heading
    p_sources = f"{p_saved.years[2025].source}、{p_saved.latestPrice.source}"
    assert f"- 取得元：{p_sources}" in p_heading
    assert (
        "- ルールの版：buffett-analysis.md 1.0、rules-comparison.md 1、"
        "rules-params.yaml 1"
    ) in p_heading
    p_total = p_run.evaluations[0].total
    assert f"- B-310（合格ライン）：{p_total.status}" in p_heading
    assert f"- 価格の区分：{p_run.evaluations[0].valuation.zone}" in p_heading
    assert "未対応" not in p_report
    assert "読み取れない" not in p_report


def test_004_AC_12_01_heading_shows_the_unsupported_and_unreadable_rules(tmp_path):
    p_changes = {"BS-4": "{view: [安全], max: 1}", "B-501": "{}"}

    _, p_report = buildReport(tmp_path, x_ruleChanges=p_changes)

    p_heading = p_report[: p_report.index("## 5. ")]
    assert "- BS-4.max は未対応" in p_heading
    assert "- ルールを読み取れない（context/rules-params.yaml、B-501）" in p_heading
    assert (
        "- 価格の区分：出せない（ルールを読み取れない（context/rules-params.yaml、B-501））"
        in p_heading
    )


def test_004_AC_12_01_item_6_shows_the_figures(tmp_path):
    _, p_report = buildReport(tmp_path)

    p_item6 = getChapter(p_report, 6)
    p_header = ["数字", *(f"{year}年度" for year in RECENT_YEARS)]
    assert getRow(p_item6, "数字") == p_header
    for label, text in (
        ("粗利率", "40.0％"),
        ("営業利益率", "20.0％"),
        ("ROE", "10.0％"),
        ("FCF", "12,000百万円"),
        ("営業CF÷当期純利益", "1.50倍"),
        ("設備投資", "2,000百万円"),
        ("自己株式の取得", "0百万円"),
        ("配当", "0百万円"),
        ("のれん", f"データ不足（{item_result.NOT_WRITTEN}）"),
    ):
        assert getRow(p_item6, label)[1:] == [text] * 5
    for line in (
        "- ROE の10年平均：10.0％",
        "- ROE の10年最低：10.0％",
        "- ROIC：未定",
        "- 有利子負債÷営業利益（直近の年）：0.50倍",
        "- 有利子負債÷FCF（直近の年）：0.83倍",
        "- 1ドル・テスト：0.00倍（10年）",
        "- 直近の年の値：10,000百万円",
        "- 直近5年の平均：10,000百万円",
    ):
        assert line in p_item6.splitlines()
    assert getRow(p_item6, "PER") == ["PER", "10.00倍", "+0.00倍"]
    assert getRow(p_item6, "PBR") == ["PBR", "1.00倍", "+0.00倍"]
    assert getRow(p_item6, "FCF利回り") == ["FCF利回り", "12.0％", "+0.0ポイント"]
    assert getRow(p_item6, "OE利回り") == ["OE利回り", "10.0％", "-"]


def test_004_AC_26_01_the_estimate_of_maintenance_capex_is_written(tmp_path):
    _, p_report = buildReport(tmp_path)

    assert (
        "維持のための設備投資は減価償却費と同じとみなす（オーナー収益＝当期純利益）"
        in getChapter(p_report, 6)
    )


@pytest.mark.parametrize(
    ("x_bondYield", "x_yieldText", "x_spreadText"),
    [
        (
            "{value: , date: }",
            "データ不足（利回りが未入力）",
            "データ不足（利回りが未入力）",
        ),
        ("{value: 0.02, date: 2026-12-25}", "2.0％", "+8.0ポイント"),
    ],
)
def test_004_SPEC_29_item_6_compares_the_yields(
    tmp_path, x_bondYield, x_yieldText, x_spreadText
):
    _, p_report = buildReport(tmp_path, x_ruleChanges={"bond_yield": x_bondYield})

    p_lines = getChapter(p_report, 6).splitlines()
    assert f"- 長期国債利回り：{x_yieldText}" in p_lines
    assert f"- OE利回り−長期国債利回り：{x_spreadText}" in p_lines


def test_004_SPEC_29_table_of_28_items_shows_the_value_trend_and_judgement(tmp_path):
    _, p_report = buildReport(tmp_path)

    p_item6 = getChapter(p_report, 6)
    assert getRow(p_item6, "ID") == [
        "ID",
        "項目",
        "実績値（直近）",
        "推移（直近5年）",
        "判定",
        "理由と印",
    ]
    p_trend = "、".join(f"{year}年度 40.0％" for year in RECENT_YEARS)
    assert getRow(p_item6, "PL-1")[2:] == [
        "粗利率：40.0％",
        f"粗利率：{p_trend}",
        "○",
        "-",
    ]
    # 10年で見る項目も、推移は直近5年だけを出し、まとめた値を添える。
    p_decreases = getRow(p_item6, "BS-12")
    assert "2021年度" in p_decreases[3]
    assert "2020年度" not in p_decreases[3]
    p_capexTotal = getRow(p_item6, "CF-2")
    assert "設備投資の合計÷当期純利益の合計：20.0％" in p_capexTotal[2]
    # 足りない項目と年度は、理由の欄に出す。
    p_research = getRow(p_item6, "PL-3")
    assert p_research[4] == item_result.MISSING
    assert (
        f"研究開発費 2025年度（2026-03-31）データ不足：{item_result.NOT_WRITTEN}"
        in p_research[5]
    )


def test_004_SPEC_29_item_6_shows_the_counts_and_the_total(tmp_path):
    p_run, p_report = buildReport(tmp_path)

    p_total = p_run.evaluations[0].total
    p_views = p_total.bsViewPassed
    p_lines = getChapter(p_report, 6).splitlines()
    p_viewText = f"堀 {p_views['堀']}、安全 {p_views['安全']}、配分 {p_views['配分']}"
    for line in (
        f"- BS の合格数：{p_total.bsPassed}/14（{p_viewText}）",
        f"- PL・CF の合格数：{p_total.plcfPassed}/14",
        f"- データ不足の項目数：{p_total.missingCount}",
        "- 対象外の項目数：0",
        f"- B-310（合格ライン）：{p_total.status}",
        f"- ×の「安全」の項目：{'、'.join(p_total.failedSafety) or 'なし'}",
    ):
        assert line in p_lines


def test_004_SPEC_29_excluded_company_is_shown_as_excluded(tmp_path):
    _, p_report = buildReport(tmp_path, x_sector="銀行業")

    p_item6 = getChapter(p_report, 6)
    p_lines = p_item6.splitlines()
    assert "- BS の合格数：対象外" in p_lines
    assert "- PL・CF の合格数：対象外" in p_lines
    assert "- 対象外の項目数：28" in p_lines
    assert "- ×の「安全」の項目：対象外" in p_lines
    assert "- 1ドル・テスト：対象外" in p_lines
    assert "- 直近5年の平均：対象外" in p_lines
    assert getRow(p_item6, "PL-1")[4] == "対象外"
    # 保存した数字の表は出す。
    assert getRow(p_item6, "粗利率")[1:] == ["40.0％"] * 5


def test_004_SPEC_29_unreadable_years_rule_is_shown_in_place_of_the_trend(tmp_path):
    _, p_report = buildReport(tmp_path, x_ruleChanges={"judge_years": "x"})

    p_item6 = getChapter(p_report, 6)
    p_text = "ルールを読み取れない（context/rules-params.yaml、common.judge_years）"
    assert f"- 粗利率：{p_text}" in p_item6.splitlines()
    assert p_text in getRow(p_item6, "BS-12")[3]
    assert "年度" not in getRow(p_item6, "BS-12")[3]


def test_004_SPEC_29_years_left_out_of_the_return_on_equity_are_written(tmp_path):
    _, p_report = buildReport(tmp_path, x_changes={2016: {"equity": 0}})

    assert (
        "- ROE の10年平均：10.0％（9年で計算、2016年度は分母が0以下で除いた）"
        in getChapter(p_report, 6).splitlines()
    )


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
