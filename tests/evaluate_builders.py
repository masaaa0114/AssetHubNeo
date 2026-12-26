"""004: 架空の会社の一覧、財務、株価を、store の関数で一時フォルダに保存する。"""

from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal

from assethub import db
from assethub.clock import JST
from assethub.data import documents, extract, item_result, store
from assethub.data.items import ITEMS
from assethub.evaluate import evaluation, rules, run, saved
from assethub.integrations import edinet
from assethub.integrations.jquants import CompanyRow, PriceRow

NOW = datetime(2026, 12, 25, 10, 0, 0, tzinfo=JST)


def openSavedDb(x_dataDir):
    """書き込みできる接続。with を抜けると閉じる。"""
    return closing(db.connect(x_dataDir / "assethub.db"))


def saveCompany(x_conn, x_code, x_name="架空商事", x_sector="卸売業"):
    store.save_companies(x_conn, [CompanyRow(x_code, x_name, x_sector)], NOW)


def buildPrice(x_date, x_close="1000", x_factor="1"):
    """1日分の株価。終値と調整係数は、None なら値なし。"""
    p_close = None if x_close is None else Decimal(x_close)
    p_factor = None if x_factor is None else Decimal(x_factor)
    return PriceRow(x_date, p_close, p_close, p_factor)


def savePrices(x_conn, x_code, x_prices):
    store.save_prices(x_conn, x_code, x_prices, NOW)


def buildLine(x_concept, x_value, x_docId, x_fetchedAt=NOW, **x_overrides):
    """書類の1行。ほかの欄は、欄の名前で上書きする。"""
    p_fields = {
        "section": extract.NO_SECTION,
        "concept": x_concept,
        "is_total": False,
        "row_name": x_concept,
        "value": x_value,
        "written": None,
        "sign": 1,
        "unit": 1_000_000,
        "doc_id": x_docId,
        "source": "EDINET",
        "fetched_at": x_fetchedAt,
    }
    p_fields.update(x_overrides)
    return extract.Row(**p_fields)


# spec §3 の年数のルール。
COMMON_RULES = {
    "judge_years": 5,
    "pass_years": 4,
    "border_years": 3,
    "long_years": 10,
    "min_long_years": 5,
    "average_years": 3,
    "fallback_years": 3,
}


def buildCommonRules(x_contextDir, x_changes=None):
    """年数のルールだけを書いた rules-params.yaml を読んだ Rules。

    x_changes は {キー: 書く文字}。ほかの番号は「読み取れない」になる。
    """
    p_common = {**COMMON_RULES, **(x_changes or {})}
    p_lines = [f"  {key}: {value}" for key, value in p_common.items()]
    (x_contextDir / rules.PARAMS_FILE).write_text(
        "\n".join(["common:", *p_lines, ""]), encoding="utf-8"
    )
    return rules.readRules(x_contextDir)


# spec §3 の判定のルール。判定を作った番号だけを書く。
RULE_LINES = {
    "BS-1": "{view: [安全, 堀], min: 1.0}",
    "BS-2": "{view: [堀]}",
    "BS-3": "{view: [堀], max_gap: 0.05}",
    "BS-4": "{view: [安全]}",
    "BS-5": "{view: [堀, 安全], max: 1.0}",
    "BS-6": "{view: [配分], max_times: 1.5, min_asset_share: 0.05}",
    "BS-7": "{view: [堀]}",
    "BS-8": "{view: [安全]}",
    "BS-9": "{view: [安全, 堀], max: 4}",
    "BS-10": "{view: [安全, 堀], below: 0.80}",
    "BS-11": "{view: [安全, 配分]}",
    "BS-12": "{view: [堀, 配分], max_decreases: 1}",
    "BS-13": "{view: [配分], min: 0.005}",
    "BS-14": "{view: [堀], roe_min: 0.15, debt_ratio_below: 0.80}",
    "PL-1": "{view: [堀], min: 0.40}",
    "PL-2": "{view: [堀], below: 0.30}",
    "PL-3": "{view: [堀]}",
    "PL-4": "{view: [堀], below: 0.10}",
    "PL-5": "{view: [安全, 堀], below: 0.15}",
    "PL-6": "{view: [堀], above: 0.20}",
    "PL-7": "{view: [堀]}",
    "PL-8": "{view: [配分], loss_share: 0.10, max_count: 2}",
    "CF-1": "{view: [堀], above: 0}",
    "CF-2": "{view: [堀], below: 0.50}",
    "CF-3": "{view: [安全], min: 0.9}",
    "CF-4": "{view: [配分], min: 1.0}",
    "CF-5": "{view: [配分]}",
    "CF-6": "{view: [配分]}",
}


# spec §3 の価格の式の、欄ごとの値。
SCENARIO_LINES = {
    "conservative": (
        "{discount_rate: 0.10, bond_spread: 0.04, growth_cap: 0.10, "
        "terminal_growth: 0.00}"
    ),
    "standard": (
        "{discount_rate: 0.08, bond_spread: 0.02, growth_cap: 0.10, "
        "terminal_growth: 0.02}"
    ),
}


def buildPriceRule(x_baseYears=5, x_forecastYears=10, x_conservative=None):
    """B-501 の1行。x_conservative は保守的の欄に書く文字。"""
    p_conservative = x_conservative or SCENARIO_LINES["conservative"]
    return (
        f"{{base_years: {x_baseYears}, forecast_years: {x_forecastYears}, "
        f"conservative: {p_conservative}, standard: {SCENARIO_LINES['standard']}, "
        "tentative_ratio: 0.75, main_ratio: 0.67}"
    )


# spec §3 の対象外の業種、合格ライン、価格の式、長期国債利回り（未入力）。
SECTION_LINES = {
    "excluded_sectors": "{names: [銀行業, 保険業]}",
    "B-310": "{pass_rate: 0.70, min_judged: 6}",
    "B-501": buildPriceRule(),
    "bond_yield": "{value: , date: }",
}


def buildRules(x_contextDir, x_changes=None, x_documentVersion="1.0"):
    """財務の判定と価格が使うルールのファイルを書いて読んだ Rules。

    x_changes は {年数のキー、番号、SECTION_LINES のキー: 書く文字}。
    x_documentVersion は buffett-analysis.md の版。None なら版を書かない。
    """
    p_changes = x_changes or {}
    p_common = {key: p_changes.get(key, value) for key, value in COMMON_RULES.items()}
    p_rules = {key: p_changes.get(key, value) for key, value in RULE_LINES.items()}
    p_lines = ["common:", *(f"  {key}: {value}" for key, value in p_common.items())]
    p_lines += ["rules:", *(f"  {key}: {value}" for key, value in p_rules.items())]
    p_lines += [
        f"{key}: {p_changes.get(key, value)}" for key, value in SECTION_LINES.items()
    ]
    p_header = [] if x_documentVersion is None else [f"version: {x_documentVersion}"]
    (x_contextDir / rules.BUFFETT_FILE).write_text(
        "\n".join(["---", *p_header, "---", ""]), encoding="utf-8"
    )
    (x_contextDir / rules.PARAMS_FILE).write_text(
        "\n".join([*p_lines, ""]), encoding="utf-8"
    )
    return rules.readRules(x_contextDir)


def writeComparisonDocument(x_contextDir):
    """版だけを書いた rules-comparison.md。buildRules より前に書く。"""
    (x_contextDir / rules.COMPARISON_FILE).write_text(
        "---\nversion: 1\n---\n", encoding="utf-8"
    )


def buildReportRules(x_contextDir, x_changes=None):
    """3つのルールのファイルを全部読める Rules。x_changes は buildRules と同じ。"""
    writeComparisonDocument(x_contextDir)
    buildRules(x_contextDir, x_changes)
    p_path = x_contextDir / rules.PARAMS_FILE
    p_text = p_path.read_text(encoding="utf-8")
    p_path.write_text(f"version: 1\n{p_text}", encoding="utf-8")
    return rules.readRules(x_contextDir)


def buildRun(x_dataDir, x_rules, x_codes):
    """保存した会社を x_codes の順に評価した EvaluateRun。比較と失敗は空。"""
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        p_list = store.load_companies(p_conn)
        p_saved = [saved.loadCompany(p_conn, p_list, code) for code in x_codes]
    return run.EvaluateRun(
        startedAt=NOW,
        codes=tuple(x_codes),
        evaluations=tuple(
            evaluation.evaluateCompany(company, x_rules, None) for company in p_saved
        ),
        comparisons=(),
        failures=(),
        rules=x_rules,
    )


def buildDocId(x_code, x_periodEnd):
    return f"S{x_code}{x_periodEnd:%y%m}"


def buildScheduleLine(x_number, x_rowName, x_value, x_docId, **x_overrides):
    """借入金等明細表の x_number 行目。"""
    return buildLine(
        f"1-{x_number}",
        x_value,
        x_docId,
        section=extract.DEBT_SECTION,
        row_name=x_rowName,
        **x_overrides,
    )


def saveYear(
    x_conn,
    x_code,
    x_periodEnd: date,
    x_values=None,
    x_rows=(),
    x_standard="日本基準",
):
    """1年度分を保存する。

    x_values は {項目名: 値 か ItemResult}。書かない項目は「書類に記載がない」。
    """
    p_docId = buildDocId(x_code, x_periodEnd)
    p_items = dict.fromkeys(ITEMS, item_result.notWritten())
    for name, value in (x_values or {}).items():
        if not isinstance(value, item_result.ItemResult):
            value = item_result.ItemResult(value, item_result.HAS_VALUE, doc_id=p_docId)
        p_items[name] = value
    p_periodStart = x_periodEnd - timedelta(days=364)
    p_submittedDay = x_periodEnd + timedelta(days=86)
    p_report = edinet.DocumentRow(
        p_docId,
        period_start=p_periodStart,
        period_end=x_periodEnd,
        submitted_at=datetime.combine(p_submittedDay, NOW.timetz()),
        has_xbrl=True,
    )
    # 値の取得元は書類の行から引くので、有価証券報告書の行を必ず1つ入れる。
    p_rows = [buildLine("Assets", 1, p_docId), *x_rows]
    p_year = extract.YearRows(p_periodStart, x_periodEnd, x_standard, True, p_rows)
    p_plan = documents.YearPlan(
        x_periodEnd, documents.CURRENT_VALUE, p_report, [], False
    )
    store.save_year(x_conn, x_code, p_plan, p_year, p_items, NOW)
