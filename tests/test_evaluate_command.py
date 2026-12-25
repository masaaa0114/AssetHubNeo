"""004: 表示の丸め、表、実行の結果の形、会社ごとの文書（004-SPEC-19、29）。"""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from assethub.clock import JST
from assethub.data import item_result
from assethub.data.items import ITEMS
from assethub.evaluate import (
    company_report,
    comparison,
    figures,
    markdown,
    output,
    overview_report,
    rules,
    run,
    valuation,
)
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


APPENDIX_A = "## 付記A データ不足の項目と、判定できなくなる項目"
APPENDIX_B = "## 付記B 使った数字と出どころ"
# 45項目の全部に値がある年。
FULL_VALUES = {
    **dict.fromkeys(ITEMS, OKU),
    "eps": Decimal(100),
    "has_preferred_shares": "なし",
    "has_subordinated_bonds": "なし",
    **REPORT_VALUES,
}
LATEST_END = date(2026, 3, 31)


def formatTime(x_time):
    return x_time.isoformat(timespec="seconds")


def getSection(x_report, x_title):
    """見出しの行から、同じ深さか浅い次の見出しの前まで。"""
    p_lines = x_report.splitlines()
    p_start = p_lines.index(x_title)
    p_depth = len(x_title.split(" ")[0])
    p_end = next(
        (
            number
            for number in range(p_start + 1, len(p_lines))
            if p_lines[number].startswith("#")
            and len(p_lines[number].split(" ")[0]) <= p_depth
        ),
        len(p_lines),
    )
    return "\n".join(p_lines[p_start:p_end])


def listRows(x_text, x_first):
    """最初の欄が x_first の、表の行の欄の一覧。"""
    return [
        line.removeprefix("| ").removesuffix(" |").split(" | ")
        for line in x_text.splitlines()
        if line.startswith(f"| {x_first} |")
    ]


def buildEditedReport(x_dataDir, x_values=None, x_rows=(), x_prices=()):
    """直近の年と株価を差し替えた1社の (EvaluateRun, 文書)。"""
    saveReportCompanies(x_dataDir, {"80010": ("架空商事", "卸売業")})
    with builders.openSavedDb(x_dataDir) as p_conn:
        p_values = {**REPORT_VALUES, **(x_values or {})}
        builders.saveYear(p_conn, "80010", LATEST_END, p_values, x_rows)
        builders.savePrices(p_conn, "80010", list(x_prices))
    p_rules = builders.buildReportRules(x_dataDir)
    p_run = builders.buildRun(x_dataDir, p_rules, ("80010",))
    return p_run, company_report.buildCompanyReport(p_run, p_run.evaluations[0])


def test_004_SPEC_15_item_8_shows_the_prices_and_the_premises(tmp_path):
    _, p_report = buildReport(tmp_path)

    p_lines = getChapter(p_report, 8).splitlines()
    assert p_lines[0] == "## 8. 買い時の値段"
    for line in (
        "- 現在株価：1,000円（2026-12-24）",
        "- 時価総額：100,000百万円",
        "- 適正価格：1,558円",
        "- 打診買い価格：1,168円",
        "- 本命価格：737円",
        "- 価格の区分：買い",
        "- 保守的な価値：1,100円",
        "- 標準の価値：1,558円",
        "- 安全域：35.8％",
        "- 基準オーナー収益：10,000百万円",
        "- g1（最初の10年の成長率）：0.0％",
        "- 割引率：保守的 10.0％、標準 8.0％",
        "- g2（10年より先の成長率）：保守的 0.0％、標準 2.0％",
        "- 長期国債利回り：データ不足（利回りが未入力）",
        "- 利回りが未入力で、引き上げの条件を確かめていない",
        "- これは計算の前提で、バフェット本人の基準ではない",
        "- 維持のための設備投資は減価償却費と同じとみなす（オーナー収益＝当期純利益）",
        "- 決算の合図：005 で扱う",
    ):
        assert line in p_lines


@pytest.mark.parametrize(
    ("x_bondYield", "x_date"),
    [
        ("{value: 0.02, date: 2026-12-25}", "2026-12-25"),
        ("{value: 0.02, date: }", "未入力"),
    ],
)
def test_004_SPEC_18_item_8_shows_the_bond_yield_and_its_date(
    tmp_path, x_bondYield, x_date
):
    _, p_report = buildReport(tmp_path, x_ruleChanges={"bond_yield": x_bondYield})

    p_chapter = getChapter(p_report, 8)
    assert "- 長期国債利回り：2.0％" in p_chapter.splitlines()
    assert f"- 長期国債利回りの日付：{x_date}" in p_chapter.splitlines()
    assert "引き上げの条件を確かめていない" not in p_chapter


def test_004_SPEC_15_prices_without_value_show_the_missing_item(tmp_path):
    p_changes = {2025: {"net_income": item_result.notWritten()}}

    _, p_report = buildReport(tmp_path, x_changes=p_changes)

    p_chapter = getChapter(p_report, 8)
    # 利益の伸びは残る9年度で測るので、その印も付く。
    p_text = f"データ不足（{item_result.NOT_WRITTEN}、9年で計算）"
    for label in ("適正価格", "打診買い価格", "本命価格"):
        assert f"- {label}：{p_text}" in p_chapter.splitlines()
    assert "- 価格の区分：出せない（データ不足）" in p_chapter.splitlines()
    assert (
        f"当期純利益 2025年度（2026-03-31）データ不足：{item_result.NOT_WRITTEN}"
        in p_chapter
    )


def test_004_AC_16_01_a_judgement_is_traced_to_the_saved_figures(tmp_path):
    p_run, p_report = buildReport(tmp_path)

    p_evaluation = p_run.evaluations[0]
    p_year = p_evaluation.saved.years[2025]
    p_docId = builders.buildDocId("80010", LATEST_END)
    p_origin = [p_year.source, formatTime(p_year.fetched_at)]
    p_rules = getSection(p_report, "### ルールの番号と版").splitlines()
    assert (
        "- 版：buffett-analysis.md 1.0、rules-comparison.md 1、rules-params.yaml 1"
    ) in p_rules
    p_ids = "、".join(each.rule_id for each in p_evaluation.judgements)
    for line in (
        f"- 財務の判定：{p_ids}",
        "- 価格：B-501",
        "- 価格の区分：B-504",
        "- 合格ライン：B-310",
        "- 比較：C-102",
    ):
        assert line in p_rules
    p_years = getSection(p_report, "### 年度ごとの出どころ")
    assert listRows(p_years, "2025年度") == [
        ["2025年度", "2026-03-31", "日本基準", p_docId, *p_origin]
    ]
    p_items = getSection(p_report, "#### 2025年度の項目")
    assert listRows(p_items, "売上総利益") == [
        ["売上総利益", "40,000百万円", "-", p_docId, *p_origin]
    ]
    assert len(p_items.splitlines()) >= len(ITEMS) + 2
    p_price = p_evaluation.saved.latestPrice
    assert listRows(getSection(p_report, "### 最新の株価"), "2026-12-24") == [
        ["2026-12-24", "1,000円", p_price.source, formatTime(p_price.fetched_at)]
    ]
    p_yearEnds = getSection(p_report, "### 年度末の株価")
    assert listRows(p_yearEnds, "2025年度") == [
        [
            "2025年度",
            "2026-03-31",
            "1,000円",
            p_price.source,
            formatTime(p_price.fetched_at),
            "100,000,000株",
            "100,000百万円",
        ]
    ]
    p_reasons = getSection(p_report, "### 判定ごとの理由")
    p_judgement = next(
        each for each in p_evaluation.judgements if each.rule_id == "PL-1"
    )
    assert listRows(p_reasons, "PL-1") == [["PL-1", "、".join(p_judgement.inputs), "-"]]


def test_004_AC_16_02_a_missing_judgement_shows_the_item_and_the_year(tmp_path):
    _, p_report = buildReport(tmp_path)

    p_reasons = getSection(p_report, "### 判定ごとの理由")
    assert (
        f"研究開発費 2025年度（2026-03-31）データ不足：{item_result.NOT_WRITTEN}"
        in listRows(p_reasons, "PL-3")[0][2]
    )
    p_items = getSection(p_report, "#### 2025年度の項目")
    assert listRows(p_items, "研究開発費")[0][1:4] == [
        f"データ不足（{item_result.NOT_WRITTEN}）",
        "-",
        "書類 ID なし",
    ]


def test_004_SPEC_34_value_of_a_correction_report_has_its_own_origin(tmp_path):
    p_fixedAt = datetime(2026, 12, 20, 9, 0, 0, tzinfo=JST)
    p_item = item_result.ItemResult(
        1000 * OKU, item_result.HAS_VALUE, row_name="訂正後の売上高", doc_id="SFIX"
    )
    p_row = builders.buildLine("NetSales", 1000 * OKU, "SFIX", p_fixedAt)

    _, p_report = buildEditedReport(tmp_path, {"net_sales": p_item}, [p_row])

    p_items = getSection(p_report, "#### 2025年度の項目")
    assert listRows(p_items, "売上高")[0][2:] == [
        "訂正後の売上高",
        "SFIX",
        "EDINET",
        formatTime(p_fixedAt),
    ]


def test_004_SPEC_34_added_items_are_listed_with_their_amounts(tmp_path):
    _, p_report = buildReport(tmp_path)

    p_derived = getSection(p_report, "### 行から取った値")
    p_rows = [row for row in listRows(p_derived, "有利子負債") if row[1] == "2025年度"]
    p_docId = builders.buildDocId("80010", LATEST_END)
    assert p_rows[0][2:7] == [
        "10,000百万円",
        "短期借入金",
        "-",
        "10,000百万円",
        p_docId,
    ]
    assert len(p_rows) == 6


def test_004_SPEC_34_merged_line_is_listed_with_its_name_and_amount(tmp_path):
    p_docId = builders.buildDocId("80010", LATEST_END)
    p_row = builders.buildLine(
        "BondsAndBorrowings",
        200 * OKU,
        p_docId,
        row_name="社債及び借入金",
        merged_items=("short_term_borrowings", "bonds"),
    )

    _, p_report = buildEditedReport(tmp_path, x_rows=[p_row])

    p_derived = getSection(p_report, "### 行から取った値")
    p_rows = [row for row in listRows(p_derived, "有利子負債") if row[1] == "2025年度"]
    assert [
        "まとめた行",
        "社債及び借入金",
        "20,000百万円",
        p_docId,
    ] in [row[3:7] for row in p_rows]


def test_004_SPEC_34_split_and_the_shares_after_it_are_shown(tmp_path):
    p_split = builders.buildPrice(date(2026, 3, 30), x_factor="0.1666666667")

    _, p_report = buildEditedReport(tmp_path, x_prices=[p_split])

    p_splits = getSection(p_report, "### 分割と株数")
    assert listRows(p_splits, "2026-03-30") == [["2026-03-30", "6"]]
    assert "- 価格に使った外の株数：600,000,000株" in p_splits.splitlines()
    p_yearEnds = getSection(p_report, "### 年度末の株価")
    assert listRows(p_yearEnds, "2025年度")[0][5] == "600,000,000株"


def test_004_SPEC_34_company_without_split_shows_none(tmp_path):
    _, p_report = buildReport(tmp_path)

    p_splits = getSection(p_report, "### 分割と株数")
    assert "- 分割・併合：なし" in p_splits.splitlines()


def test_004_AC_32_01_missing_item_is_paired_with_the_judgement(tmp_path):
    _, p_report = buildReport(tmp_path)

    p_appendix = getSection(p_report, APPENDIX_A)
    p_row = next(
        row for row in listRows(p_appendix, "研究開発費") if "2025年度" in row[1]
    )
    assert p_row[1:3] == ["2025年度（2026-03-31）", item_result.NOT_WRITTEN]
    assert "PL-3" in p_row[3].split("、")


def test_004_AC_32_02_company_without_missing_data_shows_none(tmp_path):
    p_changes = dict.fromkeys(YEARS, FULL_VALUES)

    _, p_report = buildReport(tmp_path, x_changes=p_changes)

    assert getSection(p_report, APPENDIX_A).splitlines() == [APPENDIX_A, "", "なし"]
    assert p_report.index(APPENDIX_A) < p_report.index(APPENDIX_B)


@pytest.mark.parametrize(
    ("x_sector", "x_isCompared"), [("卸売業", True), ("銀行業", False)]
)
def test_004_SPEC_35_columns_of_the_own_sector_are_listed(
    tmp_path, x_sector, x_isCompared
):
    p_companies = {
        "80010": ("架空商事", x_sector),
        "80020": ("架空物産", x_sector),
        "50160": ("架空石油", "石油・石炭製品"),
    }
    saveReportCompanies(
        tmp_path, p_companies, {2025: {"investing_cf": item_result.notWritten()}}
    )
    p_rules = builders.buildReportRules(tmp_path)
    p_run = builders.buildRun(tmp_path, p_rules, tuple(p_companies))
    p_peers = p_run.evaluations[:2]
    if x_isCompared:
        p_comparison = comparison.compareSector(p_peers, {}, p_rules)
        p_run = replace(p_run, comparisons=(p_comparison,))

    p_reports = [
        company_report.buildCompanyReport(p_run, each) for each in p_run.evaluations
    ]

    # 対象外の会社は判定も価格もないので、投資CF の影響そのものがない。
    p_first = getSection(p_reports[0], APPENDIX_A)
    assert ("比較：現金を生む力" in p_first) == x_isCompared
    # 同じ業種の指定がない会社には、比較の列を出さない。
    assert "比較：" not in getSection(p_reports[2], APPENDIX_A)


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


SUMMARY_HEADER = [
    "証券コード",
    "社名",
    "業種",
    "状態と失敗の理由",
    "直近の決算期",
    "B-310",
    "BS の合格数/全体",
    "PL・CF の合格数/全体",
    "データ不足の項目数",
    "株価",
    "株価の日付",
    "適正価格",
    "打診買い価格",
    "本命価格",
    "価格の区分",
]
TWO_COMPANIES = {
    "80010": ("架空商事", "卸売業"),
    "50160": ("架空石油", "石油・石炭製品"),
}
ALL_UNREADABLE = "ルールを読み取れない（context/rules-params.yaml、全部）"
UNRANKED_TITLE = "## どの業種の比較にも入らない会社"


def buildOverviewRun(x_dataDir, x_companies=TWO_COMPANIES, x_ruleChanges=None):
    saveReportCompanies(x_dataDir, x_companies)
    p_rules = builders.buildReportRules(x_dataDir, x_ruleChanges)
    return builders.buildRun(x_dataDir, p_rules, tuple(x_companies))


def test_004_AC_02_03_no_failed_company_is_shown_as_zero(tmp_path):
    p_run = buildOverviewRun(tmp_path)

    p_lines = overview_report.buildSummary(p_run).splitlines()

    for line in (
        f"- 実行日時：{formatTime(builders.NOW)}",
        "- 指定した証券コード：80010、50160",
        "- 成功2件",
        "- 失敗0件",
    ):
        assert line in p_lines


def test_004_SPEC_02_failed_companies_are_listed_in_the_specified_order(tmp_path):
    p_failures = (
        run.FailedCompany("99990", None, None, ("一覧にない",)),
        run.FailedCompany(
            "80030",
            "架空倉庫",
            "卸売業",
            ("保存した財務がない", "保存した株価がない"),
        ),
    )
    p_run = replace(
        buildOverviewRun(tmp_path),
        codes=("99990", "80010", "80030", "50160"),
        failures=p_failures,
    )

    p_summary = overview_report.buildSummary(p_run)

    assert "- 成功2件" in p_summary.splitlines()
    assert "- 失敗2件" in p_summary.splitlines()
    p_codes = [
        line.split(" | ")[0].removeprefix("| ")
        for line in p_summary.splitlines()
        if line.startswith(("| 9", "| 8", "| 5"))
    ]
    assert p_codes == ["99990", "80010", "80030", "50160"]
    assert getRow(p_summary, "99990") == [
        "99990",
        "-",
        "-",
        "失敗：一覧にない",
        *["-"] * 11,
    ]
    assert getRow(p_summary, "80030")[:4] == [
        "80030",
        "架空倉庫",
        "卸売業",
        "失敗：保存した財務がない、保存した株価がない",
    ]


def test_004_SPEC_29_summary_shows_the_results_of_each_company(tmp_path):
    p_run = buildOverviewRun(tmp_path)

    p_summary = overview_report.buildSummary(p_run)

    p_total = p_run.evaluations[0].total
    assert getRow(p_summary, "証券コード") == SUMMARY_HEADER
    assert getRow(p_summary, "80010") == [
        "80010",
        "架空商事",
        "卸売業",
        "成功",
        "2026-03-31",
        p_total.status,
        f"{p_total.bsPassed}/{p_total.bsJudged}",
        f"{p_total.plcfPassed}/{p_total.plcfJudged}",
        str(p_total.missingCount),
        "1,000円",
        "2026-12-24",
        "1,558円",
        "1,168円",
        "737円",
        "買い",
    ]
    assert (
        "- ルールの版：buffett-analysis.md 1.0、rules-comparison.md 1、"
        "rules-params.yaml 1"
    ) in p_summary.splitlines()


def test_004_SPEC_29_summary_shows_an_excluded_company_as_excluded(tmp_path):
    p_run = buildOverviewRun(tmp_path, {"83060": ("架空銀行", "銀行業")})

    p_row = getRow(overview_report.buildSummary(p_run), "83060")

    assert p_row[5:8] == ["対象外"] * 3
    assert p_row[11:] == ["対象外", "対象外", "対象外", "出せない（対象外）"]


def test_004_AC_04_03_without_the_params_file_the_saved_figures_remain(tmp_path):
    saveReportCompanies(tmp_path, TWO_COMPANIES)
    builders.buildReportRules(tmp_path)
    (tmp_path / rules.PARAMS_FILE).unlink()
    p_run = builders.buildRun(tmp_path, rules.readRules(tmp_path), tuple(TWO_COMPANIES))

    p_summary = overview_report.buildSummary(p_run)

    assert f"- {ALL_UNREADABLE}" in getSection(p_summary, "## ルールの読み取り")
    p_row = getRow(p_summary, "80010")
    assert p_row[4] == "2026-03-31"
    assert p_row[5] == ALL_UNREADABLE
    assert p_row[9:11] == ["1,000円", "2026-12-24"]
    assert p_row[11:14] == [ALL_UNREADABLE] * 3
    assert p_row[14] == f"出せない（{ALL_UNREADABLE}）"
    p_appendix = getSection(p_summary, "## 付記 rules-params.yaml の全文")
    assert p_appendix.splitlines()[-1] == "なし"


def test_004_AC_04_04_readable_rules_show_no_unreadable_text(tmp_path):
    p_run = buildOverviewRun(tmp_path)

    p_summary = overview_report.buildSummary(p_run)

    assert "読み取れない" not in p_summary
    assert "読み取れない" not in overview_report.buildComparison(p_run)
    assert getSection(p_summary, "## ルールの読み取り").splitlines()[-1] == "なし"
    assert getSection(p_summary, "## 未対応のルール").splitlines()[-1] == "なし"


def test_004_AC_05_02_an_unsupported_rule_is_listed_and_the_run_finishes(tmp_path):
    saveReportCompanies(tmp_path, TWO_COMPANIES)
    builders.buildReportRules(tmp_path)
    p_path = tmp_path / rules.PARAMS_FILE
    p_text = p_path.read_text(encoding="utf-8")
    p_path.write_text(
        p_text.replace("rules:\n", "rules:\n  PL-99: {view: [堀]}\n"), encoding="utf-8"
    )
    p_run = builders.buildRun(tmp_path, rules.readRules(tmp_path), tuple(TWO_COMPANIES))

    p_summary = overview_report.buildSummary(p_run)

    assert "- PL-99 は未対応" in getSection(p_summary, "## 未対応のルール")
    assert getRow(p_summary, "80010")[3] == "成功"
    assert getRow(p_summary, "80010")[14] == "買い"


def test_004_SPEC_04_summary_shows_why_the_total_is_not_judged(tmp_path):
    p_run = buildOverviewRun(tmp_path, x_ruleChanges={"B-310": "{}"})

    p_summary = overview_report.buildSummary(p_run)

    p_text = "ルールを読み取れない（context/rules-params.yaml、B-310）"
    assert getRow(p_summary, "80010")[5] == p_text
    assert f"- {p_text}" in getSection(p_summary, "## ルールの読み取り")


@pytest.mark.parametrize(
    ("x_bondYield", "x_isNoted"),
    [("{value: , date: }", True), ("{value: 0.02, date: 2026-12-25}", False)],
)
def test_004_SPEC_18_summary_notes_the_missing_bond_yield(
    tmp_path, x_bondYield, x_isNoted
):
    p_run = buildOverviewRun(tmp_path, x_ruleChanges={"bond_yield": x_bondYield})

    p_section = getSection(overview_report.buildSummary(p_run), "## 長期国債利回り")

    assert ("利回りが未入力で、引き上げの条件を確かめていない" in p_section) == (
        x_isNoted
    )


def test_004_SPEC_36_the_params_file_is_copied_into_the_appendix(tmp_path):
    p_run = buildOverviewRun(tmp_path)

    p_summary = overview_report.buildSummary(p_run)

    p_text = (tmp_path / rules.PARAMS_FILE).read_text(encoding="utf-8")
    assert p_summary.endswith(f"```yaml\n{p_text}```\n")


def test_004_SPEC_30_comparison_without_peers_shows_none(tmp_path):
    p_run = buildOverviewRun(tmp_path)

    p_comparison = overview_report.buildComparison(p_run)

    assert NO_PEERS in p_comparison.splitlines()
    assert listRows(getSection(p_comparison, UNRANKED_TITLE), "80010") == [
        ["80010", "架空商事", "同じ業種の指定がない"]
    ]


def buildSectorRun(x_dataDir):
    """非鉄金属の2社を比較し、ほかに対象外、1社だけの業種、失敗がある実行。

    58020 は直近の年の粗利率が高く IFRS。58010 は株価が新しく、
    2021年度の売上総利益がない。
    """
    p_companies = {
        "58010": ("架空金属1", "非鉄金属"),
        "58020": ("架空金属2", "非鉄金属"),
        "50160": ("架空石油", "石油・石炭製品"),
        "83060": ("架空銀行", "銀行業"),
    }
    saveReportCompanies(x_dataDir, p_companies)
    with builders.openSavedDb(x_dataDir) as p_conn:
        p_missing = {**REPORT_VALUES, "gross_profit": item_result.notWritten()}
        builders.saveYear(p_conn, "58010", date(2022, 3, 31), p_missing)
        p_values = {**REPORT_VALUES, "gross_profit": 500 * OKU}
        builders.saveYear(p_conn, "58020", LATEST_END, p_values, x_standard="IFRS")
        builders.savePrices(p_conn, "58010", [builders.buildPrice(date(2026, 12, 25))])
    p_rules = builders.buildReportRules(x_dataDir)
    p_run = builders.buildRun(x_dataDir, p_rules, tuple(p_companies))
    p_comparison = comparison.compareSector(
        p_run.evaluations[:2], {"58030": "保存した財務がない"}, p_rules
    )
    p_failures = (
        run.FailedCompany("58030", "架空金属3", "非鉄金属", ("保存した財務がない",)),
        run.FailedCompany("99990", None, None, ("一覧にない",)),
    )
    return replace(
        p_run,
        codes=(*p_companies, "58030", "99990"),
        comparisons=(p_comparison,),
        failures=p_failures,
    )


def test_004_SPEC_30_comparison_shows_values_ranks_and_the_median(tmp_path):
    p_run = buildSectorRun(tmp_path)

    p_text = overview_report.buildComparison(p_run)

    assert "## 非鉄金属" in p_text.splitlines()
    assert NO_PEERS not in p_text
    p_margin = getSection(p_text, "### 粗利率")
    assert "- 中央値：41.0％" in p_margin.splitlines()
    assert listRows(p_margin, "58010") == [
        [
            "58010",
            "架空金属1",
            "40.0％（3年の値）",
            "2位",
            "-1.0ポイント",
            "そのまま比べられない",
        ]
    ]
    assert listRows(p_margin, "58020") == [
        [
            "58020",
            "架空金属2",
            "42.0％",
            "1位",
            "+1.0ポイント",
            "そのまま比べられない",
        ]
    ]
    for column in p_run.comparisons[0].columns:
        assert f"### {column.label}" in p_text.splitlines()


def test_004_SPEC_33_comparison_lists_the_companies_in_and_out(tmp_path):
    p_run = buildSectorRun(tmp_path)

    p_text = overview_report.buildComparison(p_run)

    p_included = getSection(p_text, "### 比較に入れた会社")
    assert listRows(p_included, "58010") == [["58010", "架空金属1", "会計基準が違う"]]
    assert listRows(p_included, "58020") == [
        ["58020", "架空金属2", "会計基準が違う、株価の日付が古い（2026-12-24）"]
    ]
    p_dropped = getSection(p_text, "### 外した会社")
    assert listRows(p_dropped, "58030") == [
        ["58030", "架空金属3", "保存した財務がない"]
    ]
    p_others = getSection(p_text, UNRANKED_TITLE)
    assert listRows(p_others, "50160") == [
        ["50160", "架空石油", "同じ業種の指定がない"]
    ]
    assert listRows(p_others, "83060") == [["83060", "架空銀行", "対象外"]]
    assert listRows(p_others, "99990") == [["99990", "-", "一覧にない"]]
    # 業種の「外した会社」に出した会社は、繰り返さない。
    assert listRows(p_others, "58030") == []
    assert listRows(p_others, "58010") == []


def test_004_SPEC_30_column_without_peers_shows_why_each_company_has_no_value(
    tmp_path,
):
    p_companies = {
        "58010": ("架空金属1", "非鉄金属"),
        "58020": ("架空金属2", "非鉄金属"),
    }
    saveReportCompanies(tmp_path, p_companies)
    builders.writeComparisonDocument(tmp_path)
    p_rules = builders.buildRules(tmp_path, x_documentVersion=None)
    p_run = builders.buildRun(tmp_path, p_rules, tuple(p_companies))
    p_comparison = comparison.compareSector(p_run.evaluations, {}, p_rules)
    p_run = replace(p_run, comparisons=(p_comparison,))

    p_text = overview_report.buildComparison(p_run)

    p_discount = getSection(p_text, "### 割安度")
    assert "- 順位を出さない理由：比べる相手がない" in p_discount.splitlines()
    assert "中央値：" not in p_discount
    p_row = listRows(p_discount, "58010")[0]
    assert "版を読み取れない（context/buffett-analysis.md）" in p_row[2]
    assert p_row[3:5] == ["-", "-"]
    assert getSection(p_text, "### 外した会社").splitlines()[-1] == "なし"
    assert getSection(p_text, UNRANKED_TITLE).splitlines()[-1] == "なし"


def listHeadingsWithYears(x_report):
    """年数が入る見出し（コロンより前）と、28項目の表の推移の列名。"""
    p_item6 = getChapter(x_report, 6)
    p_prefixes = ("- ROE の", "- 直近", "- g1", "- g2")
    p_labels = [
        line.split("：")[0]
        for line in x_report.splitlines()
        if line.startswith(p_prefixes) and not line.startswith("- 直近の年の値")
    ]
    return [*p_labels, getRow(p_item6, "ID")[3]]


def test_004_AC_12_01_headings_take_the_years_from_the_rules(tmp_path):
    p_changes = {
        "judge_years": 3,
        "pass_years": 3,
        "border_years": 2,
        "long_years": 8,
        "B-501": builders.buildPriceRule(x_baseYears=4, x_forecastYears=7),
    }

    _, p_report = buildReport(tmp_path, x_ruleChanges=p_changes)

    assert listHeadingsWithYears(p_report) == [
        "- ROE の8年平均",
        "- ROE の8年最低",
        "- 直近4年の平均",
        "- g1（最初の7年の成長率）",
        "- g2（7年より先の成長率）",
        "推移（直近3年）",
    ]


def test_004_AC_12_01_headings_leave_out_the_years_of_unreadable_rules(tmp_path):
    p_changes = {"judge_years": "x", "long_years": "x", "B-501": "{}"}

    _, p_report = buildReport(tmp_path, x_ruleChanges=p_changes)

    assert listHeadingsWithYears(p_report) == [
        "- ROE の長期平均",
        "- ROE の長期最低",
        "- 直近の平均",
        "- g1（予測期間の成長率）",
        "- g2（予測期間より先の成長率）",
        "推移（直近）",
    ]


STARTED_AT = datetime(2026, 12, 25, 10, 15, 30, tzinfo=JST)
RUN_NAME = "2026-12-25_101530"
RUN_FILES = {"summary.md": "一覧\n", "comparison.md": "比較\n"}


def listNames(x_dir):
    return sorted(path.name for path in x_dir.iterdir())


def readFiles(x_dir):
    return {path.name: path.read_bytes() for path in x_dir.iterdir()}


def test_004_SPEC_29_files_are_written_into_a_folder_named_by_the_time(tmp_path):
    p_evaluateDir = tmp_path / "data" / "evaluate"

    p_folder = output.writeRun(p_evaluateDir, STARTED_AT, RUN_FILES)

    assert p_folder == p_evaluateDir / RUN_NAME
    assert listNames(p_evaluateDir) == [RUN_NAME]
    assert {
        path.name: path.read_text(encoding="utf-8") for path in p_folder.iterdir()
    } == RUN_FILES


def test_004_AC_17_02_runs_in_the_same_second_are_kept_separately(tmp_path):
    p_first = output.writeRun(tmp_path, STARTED_AT, {"summary.md": "1回目"})
    p_before = readFiles(p_first)

    p_second = output.writeRun(tmp_path, STARTED_AT, {"summary.md": "2回目"})
    p_third = output.writeRun(tmp_path, STARTED_AT, {"summary.md": "3回目"})

    assert [p_first.name, p_second.name, p_third.name] == [
        RUN_NAME,
        f"{RUN_NAME}-2",
        f"{RUN_NAME}-3",
    ]
    assert listNames(tmp_path) == [RUN_NAME, f"{RUN_NAME}-2", f"{RUN_NAME}-3"]
    assert readFiles(p_first) == p_before
    assert (p_second / "summary.md").read_text(encoding="utf-8") == "2回目"


def test_004_SPEC_37_files_are_written_into_a_temporary_folder(tmp_path, monkeypatch):
    p_writeText = Path.write_text
    p_writtenInto = []

    def recordText(self, *x_args, **x_kwargs):
        p_writtenInto.append((self.parent.parent, self.parent.name[:5]))
        return p_writeText(self, *x_args, **x_kwargs)

    monkeypatch.setattr(Path, "write_text", recordText)

    output.writeRun(tmp_path, STARTED_AT, RUN_FILES)

    assert p_writtenInto == [(tmp_path, ".tmp-")] * len(RUN_FILES)


@pytest.mark.parametrize("x_error", [OSError, KeyboardInterrupt])
def test_004_SPEC_37_failed_write_leaves_only_the_earlier_runs(
    tmp_path, monkeypatch, x_error
):
    p_first = output.writeRun(tmp_path, STARTED_AT, RUN_FILES)
    p_before = readFiles(p_first)
    p_writeText = Path.write_text

    def failOnSecondFile(self, *x_args, **x_kwargs):
        if self.name == "comparison.md":
            raise x_error
        return p_writeText(self, *x_args, **x_kwargs)

    monkeypatch.setattr(Path, "write_text", failOnSecondFile)

    with pytest.raises(x_error):
        output.writeRun(tmp_path, STARTED_AT, RUN_FILES)

    assert listNames(tmp_path) == [RUN_NAME]
    assert readFiles(p_first) == p_before


def test_004_SPEC_29_failed_rename_removes_the_temporary_folder(tmp_path, monkeypatch):
    def failRename(self, x_target):
        raise PermissionError("rename")

    monkeypatch.setattr(Path, "rename", failRename)

    with pytest.raises(OSError):
        output.writeRun(tmp_path, STARTED_AT, RUN_FILES)

    assert listNames(tmp_path) == []


def test_004_SPEC_37_only_leftover_temporary_folders_are_removed(tmp_path):
    p_run = output.writeRun(tmp_path, STARTED_AT, RUN_FILES)
    p_before = readFiles(p_run)
    for name in (".tmp-abc", ".tmp-def", "notes"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "summary.md").write_text("書きかけ", encoding="utf-8")
    (tmp_path / ".tmp-file").write_text("ファイル", encoding="utf-8")

    output.removeLeftovers(tmp_path)

    assert listNames(tmp_path) == [".tmp-file", RUN_NAME, "notes"]
    assert readFiles(p_run) == p_before


def test_004_SPEC_37_nothing_to_remove_before_the_first_run(tmp_path):
    p_evaluateDir = tmp_path / "evaluate"

    output.removeLeftovers(p_evaluateDir)

    assert not p_evaluateDir.exists()
