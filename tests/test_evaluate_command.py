"""004: 表示の丸め、表、実行の結果の形、会社ごとの文書、命令（004-SPEC-01、19、29）。"""

import socket
import sqlite3
import time
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from assethub import __main__ as entry
from assethub import config
from assethub.clock import JST
from assethub.data import item_result
from assethub.data.items import ITEMS
from assethub.evaluate import (
    cli,
    company_report,
    comparison,
    evaluation,
    figures,
    markdown,
    output,
    overview_report,
    rules,
    run,
    saved,
    service,
    valuation,
)
from tests import evaluate_builders as builders
from tests.judge_builders import JUDGE_RULE_LINES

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


def test_005_SPEC_23_item_8_takes_the_signal_lines_in_place_of_the_note(tmp_path):
    p_run, _ = buildReport(tmp_path)
    p_evaluation = p_run.evaluations[0]
    p_title, p_default = company_report.buildPricing(p_run, p_evaluation)

    p_omitted = company_report.buildPricing(p_run, p_evaluation, None)
    p_given = company_report.buildPricing(p_run, p_evaluation, ["- 架空の合図"])

    assert p_omitted == [p_title, p_default]
    assert p_default[-1] == "- 決算の合図：005 で扱う"
    assert p_given == [p_title, [*p_default[:-1], "- 架空の合図"]]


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
    p_changes = {2025: {"cash_and_deposits": item_result.notWritten()}}

    _, p_report = buildReport(tmp_path, x_changes=p_changes)

    p_chapter = getChapter(p_report, 8)
    p_text = f"データ不足（{item_result.NOT_WRITTEN}）"
    for label in ("適正価格", "打診買い価格", "本命価格"):
        assert f"- {label}：{p_text}" in p_chapter.splitlines()
    assert "- 価格の区分：出せない（データ不足）" in p_chapter.splitlines()
    assert (
        f"現金及び預金 2025年度（2026-03-31）データ不足：{item_result.NOT_WRITTEN}"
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


def test_004_AC_16_01_the_years_that_passed_the_buyback_rule_are_traced(tmp_path):
    # 直近5年は取得額がなく、古い2年度だけが目安を満たす。
    p_changes = {
        year: {"share_buybacks": item_result.notWritten()} for year in RECENT_YEARS
    }
    # 自己株式数がない年度は、発行済株式数の時価総額で割る。
    p_changes[2017] = {
        "share_buybacks": -6 * OKU,
        "treasury_share_count": item_result.notWritten(),
    }
    p_changes[2018] = {
        "share_buybacks": -5 * OKU,
        "treasury_share_count": 10_000_000,
    }

    _, p_report = buildReport(tmp_path, x_changes=p_changes)

    p_reason = (
        "2017年度：取得600百万円、時価総額100,000百万円（発行済株式数で計算）"
        " ／ 2018年度：取得500百万円、時価総額90,000百万円"
    )
    p_row = getRow(getChapter(p_report, 6), "BS-13")
    assert p_row[4:] == ["○", p_reason]
    p_reasons = getSection(p_report, "### 判定ごとの理由")
    assert listRows(p_reasons, "BS-13")[0][2] == p_reason


@pytest.mark.parametrize(
    ("x_sector", "x_ruleChanges", "x_reason"),
    [
        ("銀行業", {}, "-"),
        (
            "卸売業",
            {"excluded_sectors": "{names: 銀行業}"},
            "ルールを読み取れない（context/rules-params.yaml、B-306）",
        ),
    ],
    ids=["excluded", "unreadable"],
)
def test_004_AC_08_01_grounds_of_a_stopped_judgement_are_not_written(
    tmp_path, x_sector, x_ruleChanges, x_reason
):
    p_companies = {
        "80010": ("架空商事", x_sector),
        "80020": ("架空物産", x_sector),
    }
    # BS-13 の目安を満たす取得と、BS-2 の中央値が出る売上債権を持たせる。
    p_changes = {year: {"trade_receivables": 100 * OKU} for year in YEARS}
    p_changes[2025]["share_buybacks"] = -6 * OKU
    saveReportCompanies(tmp_path, p_companies, p_changes)
    p_rules = builders.buildReportRules(tmp_path, x_ruleChanges)
    p_run = builders.buildRun(tmp_path, p_rules, tuple(p_companies))
    p_saved = tuple(each.saved for each in p_run.evaluations)
    p_evaluations = service.evaluateCompanies(p_saved, (), p_rules)
    p_run = replace(p_run, evaluations=p_evaluations)

    p_report = company_report.buildCompanyReport(p_run, p_run.evaluations[0])

    p_item6 = getChapter(p_report, 6)
    p_reasons = getSection(p_report, "### 判定ごとの理由")
    for judgement in p_run.evaluations[0].judgements:
        assert getRow(p_item6, judgement.rule_id)[5] == x_reason
        assert listRows(p_reasons, judgement.rule_id)[0][2] == x_reason
    assert "中央値" not in getRow(p_item6, "BS-2")[3]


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
        tmp_path,
        p_companies,
        {
            year: {"investing_cf": item_result.notWritten()}
            for year in range(2016, 2026)
        },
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


# 004-AC-01-01 の9社。
NINE_COMPANIES = {
    "8035": ("架空装置", "電気機器"),
    "5803": ("架空電線1", "非鉄金属"),
    "5802": ("架空電線2", "非鉄金属"),
    "5801": ("架空電線3", "非鉄金属"),
    "5016": ("架空金属4", "非鉄金属"),
    "8316": ("架空銀行", "銀行業"),
    "9433": ("架空通信", "情報・通信業"),
    "8136": ("架空雑貨", "卸売業"),
    "7202": ("架空自動車", "輸送用機器"),
}
ONE_COMPANY = {"8035": ("架空装置", "電気機器")}
# fakeClock の時刻の実行のフォルダ。
FOLDER_NAME = "2026-12-22_100000"
USAGE_LINE = "python -m assethub evaluate <証券コード>..."


def buildContext(x_contextDir, x_ruleChanges=None):
    x_contextDir.mkdir()
    builders.buildReportRules(x_contextDir, x_ruleChanges)


def buildDeps(x_root, x_clock, x_companies, x_ruleChanges=None, x_changes=None):
    """x_root の下に保存データとルールを作った service.Deps。"""
    saveReportCompanies(x_root / "data", x_companies, x_changes)
    buildContext(x_root / "context", x_ruleChanges)
    return service.Deps(x_root / "data", x_root / "context", x_clock)


def runCommand(x_deps, *x_codes):
    return entry.main(["evaluate", *x_codes], x_deps)


def getFolder(x_root, x_name=FOLDER_NAME):
    return x_root / "data" / "evaluate" / x_name


def readText(x_folder, x_name):
    return (x_folder / x_name).read_text(encoding="utf-8")


def listSummaryCodes(x_summary):
    """会社の一覧の表の、証券コードの欄。"""
    p_section = getSection(x_summary, "## 会社の一覧")
    p_rows = [line for line in p_section.splitlines() if line.startswith("| ")]
    # 見出しの行と区切りの行を除く。
    return [line.split(" | ")[0].removeprefix("| ") for line in p_rows[2:]]


def listTree(x_root):
    return sorted(str(path.relative_to(x_root)) for path in x_root.rglob("*"))


def replaceRule(x_contextDir, x_old, x_new):
    p_path = x_contextDir / rules.PARAMS_FILE
    p_text = p_path.read_text(encoding="utf-8")
    assert p_text.count(x_old) == 1
    p_path.write_text(p_text.replace(x_old, x_new), encoding="utf-8")


def test_004_AC_01_01_nine_companies_get_reports_and_the_summary(
    tmp_path, fakeClock, capsys
):
    p_deps = buildDeps(tmp_path, fakeClock, NINE_COMPANIES)

    p_code = runCommand(p_deps, *NINE_COMPANIES)

    p_folder = getFolder(tmp_path)
    assert p_code == 0
    assert listNames(tmp_path / "data" / "evaluate") == [FOLDER_NAME]
    assert listNames(p_folder) == sorted(
        [
            "summary.md",
            "comparison.md",
            *(f"company-{code}.md" for code in NINE_COMPANIES),
        ]
    )
    p_output = capsys.readouterr()
    assert p_output.out.splitlines() == [
        "成功9件、失敗0件",
        f"結果のフォルダ: {p_folder}",
    ]
    assert p_output.err == ""
    p_summary = readText(p_folder, "summary.md")
    assert listSummaryCodes(p_summary) == list(NINE_COMPANIES)


def test_004_AC_12_01_the_command_writes_items_5_6_and_8_of_nine_companies(
    tmp_path, fakeClock
):
    p_deps = buildDeps(tmp_path, fakeClock, NINE_COMPANIES)

    runCommand(p_deps, *NINE_COMPANIES)

    p_folder = getFolder(tmp_path)
    assert len(listSummaryCodes(readText(p_folder, "summary.md"))) == 9
    for code, (_, sector) in NINE_COMPANIES.items():
        p_report = readText(p_folder, f"company-{code}.md")
        assert "| PL-1 |" in getChapter(p_report, 6)
        assert "- 適正価格：" in getChapter(p_report, 8)
        assert (NO_PEERS in getChapter(p_report, 5)) == (sector != "非鉄金属")


def test_004_AC_01_02_a_run_needs_no_network_and_no_keys(
    tmp_path, fakeClock, monkeypatch
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    for name in ("JQUANTS_API_KEY", "EDINET_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    p_calls = []

    def failNetwork(*x_args, **x_kwargs):
        p_calls.append(x_args)
        raise OSError("通信できない")

    monkeypatch.setattr(socket, "getaddrinfo", failNetwork)
    monkeypatch.setattr(socket.socket, "connect", failNetwork)
    monkeypatch.setattr(socket.socket, "connect_ex", failNetwork)

    p_code = runCommand(p_deps, "8035")

    assert p_code == 0
    assert p_calls == []
    assert (getFolder(tmp_path) / "company-8035.md").is_file()


def test_004_AC_01_03_one_company_gets_its_report_and_a_one_line_summary(
    tmp_path, fakeClock
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)

    p_code = runCommand(p_deps, "8035")

    p_folder = getFolder(tmp_path)
    assert p_code == 0
    assert listNames(p_folder) == ["company-8035.md", "comparison.md", "summary.md"]
    assert listSummaryCodes(readText(p_folder, "summary.md")) == ["8035"]


def test_004_AC_31_01_a_repeated_code_is_evaluated_once(tmp_path, fakeClock, capsys):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)

    p_code = runCommand(p_deps, "8035", "8035")

    p_folder = getFolder(tmp_path)
    assert p_code == 0
    assert "成功1件、失敗0件" in capsys.readouterr().out.splitlines()
    p_summary = readText(p_folder, "summary.md")
    assert listSummaryCodes(p_summary) == ["8035"]
    assert "- 指定した証券コード：8035" in p_summary.splitlines()
    # 同じ会社の2行を、同じ業種の2社と数えない。
    assert NO_PEERS in readText(p_folder, "comparison.md")


@pytest.mark.parametrize("x_codes", [(), ("--all",), ("8035", "-v")])
def test_004_AC_31_02_wrong_arguments_show_the_usage_and_create_nothing(
    tmp_path, fakeClock, capsys, x_codes
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    p_before = listTree(tmp_path)

    p_code = runCommand(p_deps, *x_codes)

    p_output = capsys.readouterr()
    assert p_code == 2
    assert p_output.err.splitlines() == [f"使い方: {USAGE_LINE}"]
    assert p_output.out == ""
    assert listTree(tmp_path) == p_before


def test_004_SPEC_01_wrong_arguments_do_not_build_the_dependencies(monkeypatch):
    def failBuild():
        raise AssertionError("書き方の誤りでは、何も用意しない")

    monkeypatch.setattr(cli, "buildDeps", failBuild)

    assert entry.main(["evaluate"]) == 2


@pytest.mark.parametrize("x_argv", [[], ["unknown"]])
def test_004_SPEC_01_the_usage_of_the_program_lists_evaluate(capsys, x_argv):
    p_code = entry.main(x_argv)

    p_error = capsys.readouterr().err
    assert p_code == 2
    assert "python -m assethub data list" in p_error
    assert USAGE_LINE in p_error


def test_004_SPEC_29_unreadable_rule_ends_with_code_1_and_writes_the_results(
    tmp_path, fakeClock, capsys
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY, x_ruleChanges={"B-501": "{}"})

    p_code = runCommand(p_deps, "8035")

    assert p_code == 1
    assert "成功1件、失敗0件" in capsys.readouterr().out.splitlines()
    assert (getFolder(tmp_path) / "company-8035.md").is_file()


def test_004_AC_03_01_a_changed_discount_rate_is_used_by_the_next_run(
    tmp_path, fakeClock
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)

    runCommand(p_deps, "8035")
    replaceRule(
        p_deps.contextDir,
        "standard: {discount_rate: 0.08",
        "standard: {discount_rate: 0.09",
    )
    runCommand(p_deps, "8035")

    p_prices = []
    for name in (FOLDER_NAME, f"{FOLDER_NAME}-2"):
        p_row = getRow(readText(getFolder(tmp_path, name), "summary.md"), "8035")
        p_prices.append(p_row[11:14])
    # 適正価格と打診買い価格が変わり、保守的な側の本命価格は変わらない。
    assert p_prices == [
        ["1,558円", "1,168円", "737円"],
        ["1,357円", "1,017円", "737円"],
    ]


def test_004_AC_03_03_the_rate_written_in_the_text_rule_is_not_used(
    tmp_path, fakeClock
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    p_path = p_deps.contextDir / rules.BUFFETT_FILE
    p_text = p_path.read_text(encoding="utf-8")
    p_path.write_text(f"{p_text}### 8-1\n| 割引率 r | 15% | 15% |\n", encoding="utf-8")

    p_code = runCommand(p_deps, "8035")

    assert p_code == 0
    p_row = getRow(readText(getFolder(tmp_path), "summary.md"), "8035")
    assert p_row[11:14] == ["1,558円", "1,168円", "737円"]


def test_004_AC_22_21_a_changed_threshold_is_used_by_the_next_run(tmp_path, fakeClock):
    # 営業CF÷当期純利益は毎年 0.95。
    p_changes = {year: {"operating_cf": 95 * OKU} for year in YEARS}
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY, x_changes=p_changes)

    runCommand(p_deps, "8035")
    replaceRule(p_deps.contextDir, "min: 0.9}", "min: 1.0}")
    runCommand(p_deps, "8035")

    p_marks = []
    for name in (FOLDER_NAME, f"{FOLDER_NAME}-2"):
        p_report = readText(getFolder(tmp_path, name), "company-8035.md")
        p_marks.append(getRow(getChapter(p_report, 6), "CF-3")[4])
    assert p_marks == ["○", "×"]


def test_004_AC_13_02_companies_of_different_sectors_are_not_ranked(
    tmp_path, fakeClock
):
    p_companies = {
        "5803": ("架空電線1", "非鉄金属"),
        "8035": ("架空装置", "電気機器"),
    }
    p_deps = buildDeps(tmp_path, fakeClock, p_companies)

    runCommand(p_deps, *p_companies)

    p_comparison = readText(getFolder(tmp_path), "comparison.md")
    assert NO_PEERS in p_comparison.splitlines()
    assert "順位" not in p_comparison
    assert "中央値" not in p_comparison


def test_004_SPEC_30_sectors_of_two_companies_are_compared_without_excluded_ones(
    tmp_path, fakeClock
):
    p_companies = {
        "8316": ("架空銀行", "銀行業"),
        "5803": ("架空電線1", "非鉄金属"),
        "8306": ("架空信託", "銀行業"),
        "8035": ("架空装置", "電気機器"),
        "5802": ("架空電線2", "非鉄金属"),
    }
    # 投資CF がないので、比較の「現金を生む力」がデータ不足になる。
    p_none = {"investing_cf": item_result.notWritten()}
    p_changes = {year: p_none for year in range(2016, 2026)}
    p_deps = buildDeps(tmp_path, fakeClock, p_companies, x_changes=p_changes)

    runCommand(p_deps, *p_companies)

    p_comparison = readText(getFolder(tmp_path), "comparison.md")
    p_sectors = [line for line in p_comparison.splitlines() if line.startswith("## ")]
    assert p_sectors == ["## 非鉄金属", UNRANKED_TITLE]
    p_included = getSection(p_comparison, "### 比較に入れた会社")
    assert [len(listRows(p_included, code)) for code in ("5803", "5802")] == [1, 1]
    # 付記A と同じく、会社ごとの文書も自社の業種の比較を使う。
    p_report = readText(getFolder(tmp_path), "company-5803.md")
    assert "比較：" in getSection(p_report, APPENDIX_A)


def test_004_SPEC_27_receivables_are_compared_with_the_median_of_the_sector(
    tmp_path, fakeClock
):
    p_companies = {
        "5803": ("架空電線1", "非鉄金属"),
        "5802": ("架空電線2", "非鉄金属"),
        "9433": ("架空通信", "情報・通信業"),
    }
    p_low = {"trade_receivables": 100 * OKU}
    p_deps = buildDeps(
        tmp_path, fakeClock, p_companies, x_changes=dict.fromkeys(YEARS, p_low)
    )
    p_high = {**REPORT_VALUES, "trade_receivables": 200 * OKU}
    with builders.openSavedDb(p_deps.dataDir) as p_conn:
        for year in YEARS:
            builders.saveYear(p_conn, "5802", date(year + 1, 3, 31), p_high)

    runCommand(p_deps, *p_companies)

    p_marks = []
    for code in p_companies:
        p_report = readText(getFolder(tmp_path), f"company-{code}.md")
        p_marks.append(getRow(getChapter(p_report, 6), "BS-2")[4])
    assert p_marks == ["○", "×", figures.NOT_JUDGED]


def buildPeerTrends(x_root, x_clock, x_companies, x_receivables):
    """命令を実行した、{証券コード: 会社ごとの文書の BS-2 の推移の欄}。

    x_companies は {証券コード: 社名} で、業種は全社が同じ。
    x_receivables は {証券コード: {年度: 売上債権}}。
    """
    p_deps = buildDeps(
        x_root,
        x_clock,
        {code: (name, "非鉄金属") for code, name in x_companies.items()},
    )
    with builders.openSavedDb(p_deps.dataDir) as p_conn:
        for code, amounts in x_receivables.items():
            for year, amount in amounts.items():
                p_values = {**REPORT_VALUES, "trade_receivables": amount}
                builders.saveYear(p_conn, code, date(year + 1, 3, 31), p_values)

    runCommand(p_deps, *x_companies)

    p_trends = {}
    for code in x_companies:
        p_report = readText(getFolder(x_root), f"company-{code}.md")
        p_trends[code] = getRow(getChapter(p_report, 6), "BS-2")[3]
    return p_trends


def test_004_AC_16_01_the_median_of_each_year_and_its_companies_are_written(
    tmp_path, fakeClock
):
    # 指定の順は、証券コードの順と違える。
    p_companies = {"80030": "架空電線3", "80010": "架空電線1", "80020": "架空電線2"}
    p_receivables = {
        "80010": dict.fromkeys(RECENT_YEARS, 100 * OKU),
        "80020": dict.fromkeys(RECENT_YEARS, 200 * OKU),
        "80030": dict.fromkeys(RECENT_YEARS, 600 * OKU),
    }
    p_receivables["80020"][2024] = item_result.notWritten()
    p_receivables["80030"][2025] = 150 * OKU

    p_trends = buildPeerTrends(tmp_path, fakeClock, p_companies, p_receivables)

    p_all = "80030 架空電線3、80010 架空電線1、80020 架空電線2"
    p_medians = (
        "同じ業種の中央値："
        f"2021年度 20.0％（{p_all}）、"
        f"2022年度 20.0％（{p_all}）、"
        f"2023年度 20.0％（{p_all}）、"
        "2024年度 35.0％（80030 架空電線3、80010 架空電線1）、"
        f"2025年度 15.0％（{p_all}）"
    )
    assert [trend.split(" ／ ")[1:] for trend in p_trends.values()] == [[p_medians]] * 3
    assert p_trends["80010"].startswith("売掛金の比率：2021年度 10.0％、")


def test_004_AC_16_01_a_year_without_companies_to_compare_shows_why(
    tmp_path, fakeClock
):
    p_companies = {"80010": "架空電線1", "80020": "架空電線2"}
    p_missing = item_result.notWritten()
    p_receivables = {
        "80010": {
            **dict.fromkeys(RECENT_YEARS, 100 * OKU),
            2023: p_missing,
        },
        "80020": {
            **dict.fromkeys(RECENT_YEARS, 200 * OKU),
            2023: p_missing,
            2025: p_missing,
        },
    }

    p_trends = buildPeerTrends(tmp_path, fakeClock, p_companies, p_receivables)
    p_trend = p_trends["80010"]

    p_both = "80010 架空電線1、80020 架空電線2"
    assert p_trend.split(" ／ ")[1] == (
        "同じ業種の中央値："
        f"2021年度 15.0％（{p_both}）、"
        f"2022年度 15.0％（{p_both}）、"
        "2023年度 データ不足（値のある会社がない）、"
        f"2024年度 15.0％（{p_both}）、"
        "2025年度 データ不足（値のある会社が自社だけ）"
    )


def test_004_SPEC_27_a_company_without_peers_shows_no_median(tmp_path, fakeClock):
    p_receivables = {"80010": dict.fromkeys(RECENT_YEARS, 100 * OKU)}

    p_trends = buildPeerTrends(
        tmp_path, fakeClock, {"80010": "架空電線1"}, p_receivables
    )
    p_trend = p_trends["80010"]

    assert p_trend.startswith("売掛金の比率：2021年度 10.0％、")
    assert "中央値" not in p_trend


def test_004_SPEC_01_all_companies_are_read_in_one_read_only_transaction(
    tmp_path, fakeClock, monkeypatch
):
    p_companies = {
        "5803": ("架空電線1", "非鉄金属"),
        "8035": ("架空装置", "電気機器"),
    }
    p_deps = buildDeps(tmp_path, fakeClock, p_companies)
    p_loadCompany = saved.loadCompany
    p_reads = []

    def recordRead(x_conn, x_companies, x_code):
        with pytest.raises(sqlite3.OperationalError):
            x_conn.execute("DELETE FROM company")
        p_reads.append((x_conn, x_conn.in_transaction))
        return p_loadCompany(x_conn, x_companies, x_code)

    monkeypatch.setattr(saved, "loadCompany", recordRead)

    runCommand(p_deps, *p_companies)

    assert [isInTransaction for _, isInTransaction in p_reads] == [True, True]
    assert p_reads[0][0] is p_reads[1][0]
    # 読み終えたら閉じる。
    with pytest.raises(sqlite3.ProgrammingError):
        p_reads[0][0].execute("SELECT 1")


def test_004_SPEC_01_the_saved_data_is_not_changed(tmp_path, fakeClock):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    p_dbPath = p_deps.dataDir / "assethub.db"
    p_before = p_dbPath.read_bytes()

    runCommand(p_deps, "8035")

    assert p_dbPath.read_bytes() == p_before
    assert listNames(p_deps.dataDir) == ["assethub.db", "evaluate", "logs"]


def test_004_SPEC_01_the_env_file_is_not_read(tmp_path, fakeClock, monkeypatch, capsys):
    saveReportCompanies(tmp_path / "data", ONE_COMPANY)
    buildContext(tmp_path / "context")
    p_secrets = ("fake-jquants-value", "fake-edinet-value")
    (tmp_path / ".env").write_text(
        f"JQUANTS_API_KEY={p_secrets[0]}\nEDINET_API_KEY={p_secrets[1]}\n",
        encoding="utf-8",
    )

    def failLoad(*x_args, **x_kwargs):
        raise AssertionError("設定を読んではいけない")

    monkeypatch.setattr(config, "load_settings", failLoad)
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "SystemClock", lambda: fakeClock)

    p_code = entry.main(["evaluate", "8035"])

    assert p_code == 0
    p_output = capsys.readouterr()
    p_texts = [p_output.out, p_output.err]
    p_texts += [
        path.read_text(encoding="utf-8")
        for path in (tmp_path / "data").rglob("*")
        if path.suffix in (".md", ".log")
    ]
    for secret in p_secrets:
        assert all(secret not in text for text in p_texts)


def test_004_SPEC_33_two_runs_of_the_same_data_write_the_same_documents(
    tmp_path, fakeClock
):
    p_deps = buildDeps(tmp_path, fakeClock, NINE_COMPANIES)

    runCommand(p_deps, *NINE_COMPANIES)
    runCommand(p_deps, *NINE_COMPANIES)

    p_first = readFiles(getFolder(tmp_path))
    assert len(p_first) == 11
    assert readFiles(getFolder(tmp_path, f"{FOLDER_NAME}-2")) == p_first


def test_005_AC_26_02_judgement_items_change_only_the_version_and_the_appendix(
    tmp_path, fakeClock
):
    p_results = []
    for name, version in (("before", "1"), ("after", "2")):
        p_root = tmp_path / name
        p_root.mkdir()
        p_deps = buildDeps(p_root, fakeClock, NINE_COMPANIES)
        if version == "2":
            replaceRule(p_root / "context", "version: 1\n", "version: 2\n")
            p_path = p_root / "context" / rules.PARAMS_FILE
            p_lines = {**JUDGE_RULE_LINES, "B-706": "壊れた値"}
            p_items = "".join(f"{key}: {line}\n" for key, line in p_lines.items())
            p_path.write_text(
                p_path.read_text(encoding="utf-8") + p_items, encoding="utf-8"
            )

        assert runCommand(p_deps, *NINE_COMPANIES) == 0

        p_files = readFiles(getFolder(p_root))
        p_results.append({key: data.decode("utf-8") for key, data in p_files.items()})

    p_before, p_after = p_results
    p_heading = "## 付記 rules-params.yaml の全文"
    assert "rules-params.yaml 2" in p_after["summary.md"]
    assert "C-201: {grades:" in p_after["summary.md"].split(p_heading)[1]
    assert p_after.keys() == p_before.keys()
    for name, text in p_after.items():
        p_text = text.replace("rules-params.yaml 2", "rules-params.yaml 1")
        assert p_text.split(p_heading)[0] == p_before[name].split(p_heading)[0], name


def test_004_SPEC_37_leftover_temporary_folders_are_removed_by_a_run(
    tmp_path, fakeClock
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    p_leftover = p_deps.dataDir / "evaluate" / ".tmp-old"
    p_leftover.mkdir(parents=True)

    runCommand(p_deps, "8035")

    assert listNames(p_deps.dataDir / "evaluate") == [FOLDER_NAME]


def test_004_SPEC_37_run_continues_when_a_leftover_folder_cannot_be_removed(
    tmp_path, fakeClock, monkeypatch
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)

    def failRemove(x_evaluateDir):
        raise PermissionError("使用中")

    monkeypatch.setattr(output, "removeLeftovers", failRemove)

    p_code = runCommand(p_deps, "8035")

    assert p_code == 0
    assert (getFolder(tmp_path) / "summary.md").is_file()
    p_log = readText(p_deps.dataDir / "logs", "2026-12-22.log")
    assert "\t注意\t" in p_log
    assert "PermissionError" in p_log


def test_004_AC_02_01_a_company_not_in_the_list_fails_alone(
    tmp_path, fakeClock, capsys
):
    p_companies = {
        "8035": ("架空装置", "電気機器"),
        "5803": ("架空電線1", "非鉄金属"),
    }
    p_deps = buildDeps(tmp_path, fakeClock, p_companies)

    p_code = runCommand(p_deps, "8035", "9999", "5803")

    p_folder = getFolder(tmp_path)
    assert p_code == 1
    assert listNames(p_folder) == [
        "company-5803.md",
        "company-8035.md",
        "comparison.md",
        "summary.md",
    ]
    assert capsys.readouterr().out.splitlines() == [
        "成功2件、失敗1件",
        "失敗: 9999 一覧にない",
        f"結果のフォルダ: {p_folder}",
    ]
    p_summary = readText(p_folder, "summary.md")
    assert "- 失敗1件" in p_summary.splitlines()
    assert listSummaryCodes(p_summary) == ["8035", "9999", "5803"]
    assert getRow(p_summary, "9999")[3] == "失敗：一覧にない"


def test_004_AC_02_02_the_reason_tells_which_saved_data_is_missing(
    tmp_path, fakeClock, capsys
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    with builders.openSavedDb(p_deps.dataDir) as p_conn:
        builders.saveCompany(p_conn, "1111", "財務なし")
        builders.savePrices(p_conn, "1111", [builders.buildPrice(date(2026, 12, 24))])
        builders.saveCompany(p_conn, "2222", "株価なし")
        builders.saveYear(p_conn, "2222", LATEST_END, REPORT_VALUES)
        # 終値のある取引日がなければ、株価がないのと同じ。
        builders.savePrices(
            p_conn, "2222", [builders.buildPrice(date(2026, 12, 24), x_close=None)]
        )
        builders.saveCompany(p_conn, "3333", "両方なし")

    p_code = runCommand(p_deps, "1111", "2222", "8035", "3333")

    assert p_code == 1
    assert capsys.readouterr().out.splitlines()[:4] == [
        "成功1件、失敗3件",
        "失敗: 1111 保存した財務がない",
        "失敗: 2222 保存した株価がない",
        "失敗: 3333 保存した財務がない、保存した株価がない",
    ]
    p_folder = getFolder(tmp_path)
    p_summary = readText(p_folder, "summary.md")
    assert getRow(p_summary, "1111")[1:4] == [
        "財務なし",
        "卸売業",
        "失敗：保存した財務がない",
    ]
    assert getRow(p_summary, "2222")[3] == "失敗：保存した株価がない"
    assert getRow(p_summary, "3333")[3] == (
        "失敗：保存した財務がない、保存した株価がない"
    )
    assert listNames(p_folder) == ["company-8035.md", "comparison.md", "summary.md"]


def test_004_AC_15_03_a_failed_company_is_dropped_from_its_sector(tmp_path, fakeClock):
    p_companies = {
        "5801": ("架空電線3", "非鉄金属"),
        "5802": ("架空電線2", "非鉄金属"),
    }
    p_deps = buildDeps(tmp_path, fakeClock, p_companies)
    with builders.openSavedDb(p_deps.dataDir) as p_conn:
        builders.saveCompany(p_conn, "5803", "架空電線1", "非鉄金属")
        builders.saveYear(p_conn, "5803", LATEST_END, REPORT_VALUES)

    p_code = runCommand(p_deps, "5801", "5803", "5802")

    assert p_code == 1
    p_comparison = readText(getFolder(tmp_path), "comparison.md")
    p_included = getSection(p_comparison, "### 比較に入れた会社")
    assert [len(listRows(p_included, code)) for code in ("5801", "5802")] == [1, 1]
    assert listRows(p_included, "5803") == []
    p_dropped = getSection(p_comparison, "### 外した会社")
    assert listRows(p_dropped, "5803") == [["5803", "架空電線1", "保存した株価がない"]]
    assert listRows(getSection(p_comparison, UNRANKED_TITLE), "5803") == []


PEERS_FAILED = "比べる相手が失敗した"


@pytest.mark.parametrize("x_failedStage", ["loading", "calculating"])
def test_004_AC_15_03_losing_the_only_peer_is_told_apart_from_no_peer(
    tmp_path, fakeClock, monkeypatch, x_failedStage
):
    p_companies = {"5801": ("架空電線3", "非鉄金属")}
    if x_failedStage == "calculating":
        p_companies["5803"] = ("架空電線1", "非鉄金属")
        failEvaluation(monkeypatch, "5803")
    p_deps = buildDeps(tmp_path, fakeClock, p_companies)
    if x_failedStage == "loading":
        # 株価がないので、読む段で失敗する。
        with builders.openSavedDb(p_deps.dataDir) as p_conn:
            builders.saveCompany(p_conn, "5803", "架空電線1", "非鉄金属")
            builders.saveYear(p_conn, "5803", LATEST_END, REPORT_VALUES)

    p_code = runCommand(p_deps, "5801", "5803")

    assert p_code == 1
    p_folder = getFolder(tmp_path)
    p_comparison = readText(p_folder, "comparison.md")
    assert f"該当なし（{PEERS_FAILED}）" in p_comparison.splitlines()
    p_uncompared = getSection(p_comparison, UNRANKED_TITLE)
    assert listRows(p_uncompared, "5801") == [["5801", "架空電線3", PEERS_FAILED]]
    p_report = readText(p_folder, "company-5801.md")
    assert f"該当なし（{PEERS_FAILED}）" in getChapter(p_report, 5).splitlines()
    p_reasons = getSection(p_report, "### 判定ごとの理由")
    assert getRow(p_reasons, "BS-2")[2] == PEERS_FAILED
    assert "同じ業種の指定がない" not in p_comparison + p_report


def test_004_AC_15_03_a_sector_that_failed_entirely_does_not_change_other_sectors(
    tmp_path, fakeClock
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    with builders.openSavedDb(p_deps.dataDir) as p_conn:
        builders.saveCompany(p_conn, "5801", "架空電線3", "非鉄金属")
        builders.saveCompany(p_conn, "5803", "架空電線1", "非鉄金属")

    runCommand(p_deps, "8035", "5801", "5803")

    p_folder = getFolder(tmp_path)
    p_comparison = readText(p_folder, "comparison.md")
    assert f"該当なし（{PEERS_FAILED}）" in p_comparison.splitlines()
    # 相手を指定していない会社の理由は変えない。
    p_uncompared = getSection(p_comparison, UNRANKED_TITLE)
    assert listRows(p_uncompared, "8035")[0][2] == "同じ業種の指定がない"
    p_report = readText(p_folder, "company-8035.md")
    assert NO_PEERS in getChapter(p_report, 5).splitlines()


@pytest.mark.parametrize("x_case", ["missing", "notDatabase", "otherVersion"])
def test_004_SPEC_02_saved_data_that_cannot_be_opened_fails_every_company(
    tmp_path, fakeClock, capsys, x_case
):
    (tmp_path / "data").mkdir()
    p_dbPath = tmp_path / "data" / "assethub.db"
    if x_case == "notDatabase":
        p_dbPath.write_bytes(b"not a database" * 100)
    if x_case == "otherVersion":
        with builders.openSavedDb(tmp_path / "data") as p_conn:
            p_conn.execute("PRAGMA user_version = 99")
    buildContext(tmp_path / "context")
    p_deps = service.Deps(tmp_path / "data", tmp_path / "context", fakeClock)
    p_before = listTree(tmp_path)

    p_code = runCommand(p_deps, "8035", "5803")

    p_output = capsys.readouterr()
    assert p_code == 1
    assert p_output.out.splitlines() == [
        "成功0件、失敗2件",
        "失敗: 8035 保存データを開けない",
        "失敗: 5803 保存データを開けない",
    ]
    assert p_output.err == ""
    # 保存データも、結果のフォルダも作らない。増えるのはログだけ。
    p_after = listTree(tmp_path)
    p_logDir = str(Path("data", "logs"))
    assert [path for path in p_after if not path.startswith(p_logDir)] == p_before


def test_004_SPEC_02_unexpected_error_in_reading_fails_only_that_company(
    tmp_path, fakeClock, capsys, monkeypatch
):
    p_companies = {
        "5801": ("架空電線3", "非鉄金属"),
        "5802": ("架空電線2", "非鉄金属"),
        "5803": ("架空電線1", "非鉄金属"),
    }
    p_deps = buildDeps(tmp_path, fakeClock, p_companies)
    p_loadCompany = saved.loadCompany

    def failForOne(x_conn, x_companies, x_code):
        if x_code == "5802":
            raise RuntimeError("読み取りの失敗")
        return p_loadCompany(x_conn, x_companies, x_code)

    monkeypatch.setattr(saved, "loadCompany", failForOne)

    p_code = runCommand(p_deps, *p_companies)

    assert p_code == 1
    assert capsys.readouterr().out.splitlines()[:2] == [
        "成功2件、失敗1件",
        "失敗: 5802 予想外のエラー: RuntimeError",
    ]
    p_folder = getFolder(tmp_path)
    assert listNames(p_folder) == [
        "company-5801.md",
        "company-5803.md",
        "comparison.md",
        "summary.md",
    ]
    p_row = getRow(readText(p_folder, "summary.md"), "5802")
    assert p_row[1:4] == [
        "架空電線2",
        "非鉄金属",
        "失敗：予想外のエラー: RuntimeError",
    ]


def failEvaluation(x_monkeypatch, x_code):
    p_original = evaluation.evaluateCompany

    def evaluateOrFail(x_saved, x_rules, x_peerMedians):
        if x_saved.company.code == x_code:
            raise ZeroDivisionError
        return p_original(x_saved, x_rules, x_peerMedians)

    x_monkeypatch.setattr(evaluation, "evaluateCompany", evaluateOrFail)


def failComparison(x_monkeypatch, x_code):
    p_original = comparison.compareSector

    def compareOrFail(x_evaluations, x_dropped, x_rules):
        if any(each.saved.company.code == x_code for each in x_evaluations):
            raise ZeroDivisionError
        return p_original(x_evaluations, x_dropped, x_rules)

    x_monkeypatch.setattr(comparison, "compareSector", compareOrFail)


def failReport(x_monkeypatch, x_code):
    p_original = company_report.buildCompanyReport

    def buildOrFail(x_run, x_evaluation):
        if x_evaluation.saved.company.code == x_code:
            raise ZeroDivisionError
        return p_original(x_run, x_evaluation)

    x_monkeypatch.setattr(company_report, "buildCompanyReport", buildOrFail)


@pytest.mark.parametrize("x_fail", [failEvaluation, failComparison, failReport])
def test_004_SPEC_02_unexpected_error_after_reading_restarts_without_that_company(
    tmp_path, fakeClock, capsys, monkeypatch, x_fail
):
    p_companies = {
        "5803": ("架空電線1", "非鉄金属"),
        "5801": ("架空電線3", "非鉄金属"),
        "5802": ("架空電線2", "非鉄金属"),
    }
    # 売上債権は 5801 が100億円、5802 が200億円、失敗する 5803 が300億円。
    # 中央値は、5803 を入れると200億円（5802 は○）、外すと150億円（5802 は×）。
    p_deps = buildDeps(
        tmp_path,
        fakeClock,
        p_companies,
        x_changes={year: {"trade_receivables": 100 * OKU} for year in YEARS},
    )
    with builders.openSavedDb(p_deps.dataDir) as p_conn:
        for code, amount in (("5802", 200 * OKU), ("5803", 300 * OKU)):
            p_values = {**REPORT_VALUES, "trade_receivables": amount}
            for year in YEARS:
                builders.saveYear(p_conn, code, date(year + 1, 3, 31), p_values)
    x_fail(monkeypatch, "5803")

    p_code = runCommand(p_deps, *p_companies)

    assert p_code == 1
    assert capsys.readouterr().out.splitlines()[:2] == [
        "成功2件、失敗1件",
        "失敗: 5803 予想外のエラー: ZeroDivisionError",
    ]
    p_folder = getFolder(tmp_path)
    assert listNames(p_folder) == [
        "company-5801.md",
        "company-5802.md",
        "comparison.md",
        "summary.md",
    ]
    p_report = readText(p_folder, "company-5802.md")
    assert getRow(getChapter(p_report, 6), "BS-2")[4] == "×"
    p_comparison = readText(p_folder, "comparison.md")
    p_included = getSection(p_comparison, "### 比較に入れた会社")
    assert listRows(p_included, "5803") == []
    p_dropped = getSection(p_comparison, "### 外した会社")
    assert listRows(p_dropped, "5803") == [
        ["5803", "架空電線1", "予想外のエラー: ZeroDivisionError"]
    ]


def runInterruptible(x_deps, *x_codes):
    """中断が命令の外へ出ると pytest 全体が止まるので、テストの失敗に変える。"""
    try:
        return runCommand(x_deps, *x_codes)
    except KeyboardInterrupt:
        pytest.fail("中断が命令の中で扱われていない")


def interruptEvaluation(x_monkeypatch):
    """1社目の計算が終わった後、2社目で中断する。"""
    p_original = evaluation.evaluateCompany
    p_done = []

    def evaluateOrStop(x_saved, x_rules, x_peerMedians):
        if p_done:
            raise KeyboardInterrupt
        p_done.append(x_saved)
        return p_original(x_saved, x_rules, x_peerMedians)

    x_monkeypatch.setattr(evaluation, "evaluateCompany", evaluateOrStop)


def failSecondWrite(x_monkeypatch, x_error):
    """2つ目の文書を書くところで x_error を起こす。"""
    p_writeText = Path.write_text

    def writeOrFail(self, *x_args, **x_kwargs):
        if self.name == "comparison.md":
            raise x_error
        return p_writeText(self, *x_args, **x_kwargs)

    x_monkeypatch.setattr(Path, "write_text", writeOrFail)


def interruptWriting(x_monkeypatch):
    failSecondWrite(x_monkeypatch, KeyboardInterrupt)


def readLog(x_dataDir):
    """fakeClock の日のログの (重さ, 場所, 内容)。"""
    p_lines = readText(x_dataDir / "logs", "2026-12-22.log").splitlines()
    return [tuple(line.split("\t")[1:]) for line in p_lines]


def test_004_AC_12_02_an_unwritable_output_shows_the_reason(
    tmp_path, fakeClock, capsys
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    # 結果を置くフォルダと同じ名前のファイルがあるので、作れない。
    p_blocker = p_deps.dataDir / "evaluate"
    p_blocker.write_text("ファイル", encoding="utf-8")

    p_code = runCommand(p_deps, "8035")

    p_output = capsys.readouterr()
    assert p_code == 1
    assert p_output.err.startswith("結果を書けない: FileExistsError: ")
    assert len(p_output.err.splitlines()) == 1
    assert p_output.out.splitlines() == ["成功1件、失敗0件"]
    assert p_blocker.read_text(encoding="utf-8") == "ファイル"


def test_004_AC_12_02_a_failure_while_writing_leaves_no_partial_files(
    tmp_path, fakeClock, capsys, monkeypatch
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    failSecondWrite(monkeypatch, OSError("空きがない"))

    p_code = runCommand(p_deps, "8035")

    assert p_code == 1
    assert capsys.readouterr().err == "結果を書けない: OSError: 空きがない\n"
    assert listNames(p_deps.dataDir / "evaluate") == []
    assert ("エラー", "結果の書き込み", "OSError: 空きがない") in readLog(
        p_deps.dataDir
    )


def test_004_AC_17_01_a_second_run_keeps_the_first_results(tmp_path, fakeClock):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    runCommand(p_deps, "8035")
    p_first = readFiles(getFolder(tmp_path))

    replaceRule(
        p_deps.contextDir,
        "standard: {discount_rate: 0.08",
        "standard: {discount_rate: 0.09",
    )
    fakeClock.advance(60)
    runCommand(p_deps, "8035")

    assert listNames(p_deps.dataDir / "evaluate") == [FOLDER_NAME, "2026-12-22_100100"]
    assert readFiles(getFolder(tmp_path)) == p_first
    assert readFiles(getFolder(tmp_path, "2026-12-22_100100")) != p_first


def test_004_AC_17_03_old_results_stay_while_old_logs_are_removed(tmp_path, fakeClock):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    p_oldRun = p_deps.dataDir / "evaluate" / "2026-01-05_090000"
    p_oldRun.mkdir(parents=True)
    (p_oldRun / "summary.md").write_text("古い結果", encoding="utf-8")
    p_logDir = p_deps.dataDir / "logs"
    p_logDir.mkdir()
    # 9月22日は、その日の終わりから90日を超えている。9月23日はまだ。
    for name in ("2026-09-22.log", "2026-09-23.log"):
        (p_logDir / name).write_text("古いログ\n", encoding="utf-8")

    p_code = runCommand(p_deps, "8035")

    assert p_code == 0
    assert (p_oldRun / "summary.md").read_text(encoding="utf-8") == "古い結果"
    assert listNames(p_logDir) == ["2026-09-23.log", "2026-12-22.log"]


@pytest.mark.parametrize("x_interrupt", [interruptEvaluation, interruptWriting])
def test_004_AC_18_01_an_interrupted_run_leaves_only_the_earlier_results(
    tmp_path, fakeClock, capsys, monkeypatch, x_interrupt
):
    p_deps = buildDeps(tmp_path, fakeClock, NINE_COMPANIES)
    runCommand(p_deps, *NINE_COMPANIES)
    p_before = readFiles(getFolder(tmp_path))
    capsys.readouterr()
    x_interrupt(monkeypatch)

    p_code = runInterruptible(p_deps, *NINE_COMPANIES)

    p_output = capsys.readouterr()
    assert p_code == 1
    assert p_output.err.splitlines() == ["中断しました"]
    assert p_output.out == ""
    assert listNames(p_deps.dataDir / "evaluate") == [FOLDER_NAME]
    assert readFiles(getFolder(tmp_path)) == p_before
    assert readLog(p_deps.dataDir)[-1] == ("注意", "評価の終了", "中断しました")


def test_004_AC_18_02_a_finished_run_leaves_all_results_and_its_log(
    tmp_path, fakeClock
):
    p_companies = {
        "5803": ("架空電線1", "非鉄金属"),
        "5802": ("架空電線2", "非鉄金属"),
    }
    p_deps = buildDeps(tmp_path, fakeClock, p_companies)

    p_code = runCommand(p_deps, *p_companies)

    p_folder = getFolder(tmp_path)
    assert p_code == 0
    assert listNames(p_deps.dataDir / "evaluate") == [FOLDER_NAME]
    assert listNames(p_folder) == [
        "company-5802.md",
        "company-5803.md",
        "comparison.md",
        "summary.md",
    ]
    assert readLog(p_deps.dataDir) == [
        ("情報", "評価の開始", "指定: 5803、5802"),
        ("情報", "評価の終了", f"成功2件、失敗0件、結果のフォルダ: {p_folder}"),
    ]


def test_004_SPEC_38_each_failed_company_is_logged(tmp_path, fakeClock):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)

    runCommand(p_deps, "9999", "8035")

    assert readLog(p_deps.dataDir)[1] == ("エラー", "9999", "一覧にない")


def test_004_SPEC_38_the_run_continues_when_the_log_cannot_be_written(
    tmp_path, fakeClock, capsys, monkeypatch
):
    p_deps = buildDeps(tmp_path, fakeClock, ONE_COMPANY)
    # ログのフォルダと同じ名前のファイルがあるので、書けない。
    (p_deps.dataDir / "logs").write_text("ファイル", encoding="utf-8")

    def failRemove(x_evaluateDir):
        raise PermissionError("使用中")

    monkeypatch.setattr(output, "removeLeftovers", failRemove)

    p_code = runCommand(p_deps, "8035")

    p_output = capsys.readouterr()
    assert p_code == 0
    assert (getFolder(tmp_path) / "summary.md").is_file()
    p_errors = p_output.err.splitlines()
    assert p_errors
    assert all(line.startswith("ログを書けない: ") for line in p_errors)


def test_004_SPEC_29_nine_companies_finish_within_a_minute(tmp_path, fakeClock):
    """NFR-01。9社×10年度×2,442取引日。"""
    p_days = []
    p_day = date(2026, 12, 24)
    while len(p_days) < 2442:
        if p_day.weekday() < 5:
            p_days.append(p_day)
        p_day -= timedelta(days=1)
    p_prices = [builders.buildPrice(day) for day in reversed(p_days)]
    with builders.openSavedDb(tmp_path / "data") as p_conn:
        for code, (name, sector) in NINE_COMPANIES.items():
            builders.saveCompany(p_conn, code, name, sector)
            for year in YEARS:
                builders.saveYear(p_conn, code, date(year + 1, 3, 31), REPORT_VALUES)
            builders.savePrices(p_conn, code, p_prices)
    buildContext(tmp_path / "context")
    p_deps = service.Deps(tmp_path / "data", tmp_path / "context", fakeClock)

    p_startedAt = time.perf_counter()
    p_code = runCommand(p_deps, *NINE_COMPANIES)

    assert p_code == 0
    assert time.perf_counter() - p_startedAt < 60
