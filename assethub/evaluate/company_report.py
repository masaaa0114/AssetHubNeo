"""会社ごとの文書（004-SPEC-15、18、29、34、35）。

受け取った値を文字にするだけで、計算しない。
"""

from datetime import date, datetime
from decimal import Decimal

from assethub.data.item_result import HAS_VALUE
from assethub.data.items import ITEMS
from assethub.data.store import FinYear
from assethub.evaluate import (
    comparison,
    evaluation,
    figures,
    indicators,
    judging,
    markdown,
    rules,
    run,
    valuation,
)

PREMISE_TEXT = "これは計算の前提で、バフェット本人の基準ではない"
BOND_YIELD_NOTE = "利回りが未入力で、引き上げの条件を確かめていない"
NOT_ENTERED = "未入力"
SIGNAL = "005 で扱う"
IMPACT_TITLE = "## 付記A データ不足の項目と、判定できなくなる項目"
SOURCE_TITLE = "## 付記B 使った数字と出どころ"
NO_DOC_ID = "書類 ID なし"
# 価格、合格ライン、比較のルール番号（plan §1.7 の番号63）。
PRICE_RULE = "B-501"
TOTAL_RULE = "B-310"
COMPARISON_RULE = "C-102"
# 45項目の種類ごとの単位。
ITEM_UNITS = {
    "yen": figures.YEN,
    "count": figures.SHARES,
    "decimal": figures.PRICE,
    "flag": figures.FLAG,
}

NO_PEERS = "該当なし（同じ業種の指定がない）"
PEERS_FAILED = f"該当なし（{judging.PEERS_FAILED}）"
NOT_WRITTEN_YET = "未作成（005 で扱う）"
ROIC = "未定"
ESTIMATE_TEXT = (
    "維持のための設備投資は減価償却費と同じとみなす（オーナー収益＝当期純利益）"
)
NOTHING = "なし"


def buildCompanyReport(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> str:
    """見出し、項目5・6・8、付記A・B。"""
    p_blocks = [
        *buildHeading(x_run, x_evaluation),
        *buildCompetitors(x_run, x_evaluation),
        *buildStrength(x_run, x_evaluation),
        *buildPricing(x_run, x_evaluation),
        *buildImpacts(x_run, x_evaluation),
        *buildSources(x_run, x_evaluation),
    ]
    return markdown.joinBlocks(p_blocks)


def formatCell(
    x_figure: figures.Figure, x_unit: str, x_format=markdown.formatFigure
) -> str:
    """値か状態の文字に、理由と印をかっこで添える。"""
    p_text = x_format(x_figure, x_unit)
    p_reasons = () if x_figure.reason is None else (x_figure.reason,)
    # 「ルールを読み取れない（…）」の理由は、状態の文字から始まる。
    p_isWhole = x_figure.status != HAS_VALUE and bool(p_reasons)
    if p_isWhole and p_reasons[0].startswith(p_text):
        p_text, p_reasons = p_reasons[0], ()
    p_extras = figures.joinUnique((p_reasons, x_figure.notes))
    return f"{p_text}（{'、'.join(p_extras)}）" if p_extras else p_text


def buildHeading(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    """社名、分析日、データ、ルール、B-310、区分（plan §1.7 の番号30〜34）。"""
    p_company = x_evaluation.saved.company
    p_zone = describeZone(x_evaluation.valuation)
    p_blocks = [
        [f"# {p_company.name}（{p_company.code}）"],
        [
            *listSourceLines(x_run, x_evaluation),
            f"- B-310（合格ライン）：{x_evaluation.total.status}",
            f"- 価格の区分：{p_zone}",
        ],
    ]
    p_problems = [*listUnsupported(x_run.rules), *listProblems(x_run.rules)]
    return [*p_blocks, p_problems] if p_problems else p_blocks


def listSourceLines(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[str]:
    """分析日、データの年度の範囲、取得元、ルールの版。"""
    p_saved = x_evaluation.saved
    p_years = x_evaluation.usedYears
    p_range = f"{p_years[0]}年度〜{p_years[-1]}年度" if p_years else NOTHING
    p_sources = figures.joinUnique(
        [
            [p_saved.years[year].source for year in p_years],
            [p_saved.latestPrice.source],
        ]
    )
    return [
        f"- 分析日：{x_run.startedAt.date().isoformat()}",
        f"- データの年度：{p_range}",
        f"- 取得元：{'、'.join(p_sources)}",
        f"- ルールの版：{describeVersions(x_run.rules)}",
    ]


def describeVersions(x_rules: rules.Rules) -> str:
    return formatVersions(x_rules.versions)


def formatVersions(x_versions: dict[str, str | None]) -> str:
    """{ルールのファイル名: 版} を1行にする。"""
    return "、".join(
        f"{file} {version or rules.VERSION_UNREADABLE}"
        for file, version in x_versions.items()
    )


def describeZone(x_valuation: valuation.Valuation) -> str:
    """価格の区分。出せないときは理由（004-SPEC-19）。"""
    return x_valuation.zone or f"出せない（{x_valuation.zoneReason}）"


def describeProblem(x_problem: rules.RuleProblem) -> str:
    if x_problem.reason == rules.VERSION_UNREADABLE:
        return f"{rules.VERSION_UNREADABLE}（context/{x_problem.file}）"
    return figures.unreadableText(x_problem)


def listUnsupported(x_rules: rules.Rules) -> list[str]:
    """未対応のルールの行（004-SPEC-05）。"""
    return [f"- {ruleId} は未対応" for ruleId in x_rules.unsupported]


def listProblems(x_rules: rules.Rules) -> list[str]:
    """ルールの読み取りの問題の行（004-SPEC-04）。"""
    return [f"- {describeProblem(problem)}" for problem in x_rules.problems]


def listPeers(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[evaluation.Evaluation]:
    """指定した同じ業種の会社（自社を含む）。自社だけなら空。"""
    p_sector = x_evaluation.saved.company.sector33
    p_peers = [
        each for each in x_run.evaluations if each.saved.company.sector33 == p_sector
    ]
    return p_peers if len(p_peers) > 1 else []


def buildCompetitors(
    x_run: run.EvaluateRun,
    x_evaluation: evaluation.Evaluation,
    x_qualitative: dict[str, tuple[str, str]] | None = None,
) -> list[list[str]]:
    """指定した同じ業種の会社の、直近の年の比率（番号35、36）。

    x_qualitative は、証券コードごとの定性の2列の文字（005）。
    """
    p_sector = x_evaluation.saved.company.sector33
    p_peers = listPeers(x_run, x_evaluation)
    p_title = ["## 5. 競合他社との比較"]
    if not p_peers:
        p_isLost = p_sector in x_run.sectorsLosingPeers()
        return [p_title, [PEERS_FAILED if p_isLost else NO_PEERS]]
    p_rows = [
        (
            each.saved.company.name,
            each.saved.latestPeriodEnd.isoformat(),
            formatCell(each.indicators.latestGrossMargin, figures.PERCENT),
            formatCell(each.indicators.latestOperatingMargin, figures.PERCENT),
            formatCell(each.indicators.latestReturnOnEquity, figures.PERCENT),
            *(
                (NOT_WRITTEN_YET, NOT_WRITTEN_YET)
                if x_qualitative is None
                else x_qualitative[each.saved.company.code]
            ),
        )
        for each in p_peers
    ]
    p_header = (
        "社名",
        "決算期",
        "粗利率",
        "営業利益率",
        "ROE",
        "主力領域・シェア",
        "競争優位性",
    )
    return [p_title, markdown.buildTable(p_header, p_rows)]


def buildStrength(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    """項目6（番号37〜52）。"""
    p_indicators = x_evaluation.indicators
    return [
        ["## 6. 財務の健全性と稼ぐ力"],
        *buildProfitability(x_run, p_indicators),
        *buildCashAndSafety(p_indicators),
        *buildCapitalUse(x_evaluation),
        *buildMultiples(x_evaluation),
        *buildOwnerEarnings(x_run, x_evaluation),
        *buildJudgements(x_run, x_evaluation),
        buildTotal(x_evaluation),
    ]


def buildSeriesTable(*x_series: figures.Series) -> list[str]:
    """年度を横に並べた表。年数のルールを読めなければ、数字ごとの文。"""
    if not x_series[0].points:
        return [f"- {series.label}：{series.problem or NOTHING}" for series in x_series]
    p_header = ("数字", *(f"{year}年度" for year, _ in x_series[0].points))
    p_rows = [
        (series.label, *(formatCell(each, series.unit) for _, each in series.points))
        for series in x_series
    ]
    return markdown.buildTable(p_header, p_rows)


def labelWithYears(
    x_rules: rules.Rules,
    x_ruleId: str,
    x_key: str,
    x_template: str,
    x_fallback: str,
) -> str:
    """ルールの年数を入れた見出し。読めなければ、年数を書かない x_fallback。"""
    p_entry = x_rules.get(x_ruleId)
    if isinstance(p_entry, rules.RuleProblem):
        return x_fallback
    return x_template.format(p_entry.values[x_key])


def buildProfitability(
    x_run: run.EvaluateRun, x_indicators: indicators.Indicators
) -> list[list[str]]:
    p_averageLabel, p_lowestLabel = (
        labelWithYears(
            x_run.rules,
            "common.long_years",
            "long_years",
            f"ROE の{{}}年{kind}",
            f"ROE の長期{kind}",
        )
        for kind in ("平均", "最低")
    )
    p_average = formatCell(x_indicators.averageReturnOnEquity, figures.PERCENT)
    p_lowest = formatCell(x_indicators.lowestReturnOnEquity, figures.PERCENT)
    return [
        ["### 収益性と資本効率"],
        buildSeriesTable(
            x_indicators.grossMargins,
            x_indicators.operatingMargins,
            x_indicators.returnsOnEquity,
        ),
        [
            f"- {p_averageLabel}：{p_average}",
            f"- {p_lowestLabel}：{p_lowest}",
            f"- ROIC：{ROIC}",
        ],
    ]


def buildCashAndSafety(x_indicators: indicators.Indicators) -> list[list[str]]:
    p_toIncome = formatCell(x_indicators.debtToOperatingIncome, figures.TIMES)
    p_toCashFlow = formatCell(x_indicators.debtToFreeCashFlow, figures.TIMES)
    return [
        ["### 現金創出力と安全性"],
        buildSeriesTable(x_indicators.freeCashFlows, x_indicators.cashConversions),
        [
            f"- 有利子負債÷営業利益（直近の年）：{p_toIncome}",
            f"- 有利子負債÷FCF（直近の年）：{p_toCashFlow}",
        ],
    ]


def buildCapitalUse(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    p_indicators = x_evaluation.indicators
    p_test = next(each for each in x_evaluation.judgements if each.rule_id == "CF-4")
    return [
        ["### 資本配分"],
        buildSeriesTable(
            p_indicators.capex,
            p_indicators.shareBuybacks,
            p_indicators.dividendsPaid,
            p_indicators.goodwill,
        ),
        [f"- 1ドル・テスト：{describeDollarTest(p_test)}"],
    ]


def describeDollarTest(x_judgement: judging.Judgement) -> str:
    """CF-4 の倍と年数。値がなければ状態。"""
    if x_judgement.result is None:
        return x_judgement.status
    p_text = formatCell(x_judgement.result, x_judgement.resultUnit)
    if x_judgement.result.status != HAS_VALUE:
        return p_text
    return f"{p_text}（{len(x_judgement.usedYears)}年）"


def buildMultipleRow(
    x_label: str, x_multiple: valuation.Multiple, x_unit: str
) -> tuple[str, str, str | None]:
    """指標、今の値、過去の水準との差（差を持たない指標は None）。"""
    p_difference = None
    if x_multiple.difference is not None:
        p_difference = formatCell(
            x_multiple.difference, x_unit, markdown.formatDifference
        )
    return x_label, formatCell(x_multiple.current, x_unit), p_difference


def buildMultiples(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    """倍率と利回り（番号43、44）。"""
    p_valuation = x_evaluation.valuation
    p_multiples = p_valuation.multiples
    p_rows = [
        buildMultipleRow("PER", p_multiples.per, figures.TIMES),
        buildMultipleRow("PBR", p_multiples.pbr, figures.TIMES),
        buildMultipleRow("FCF利回り", p_multiples.fcfYield, figures.PERCENT),
        buildMultipleRow("OE利回り", p_multiples.oeYield, figures.PERCENT),
    ]
    p_bondYield = formatCell(p_valuation.rates.bondYield, figures.PERCENT)
    p_spread = formatCell(
        p_valuation.oeYieldSpread, figures.PERCENT, markdown.formatDifference
    )
    return [
        ["### バリュエーション"],
        markdown.buildTable(("指標", "今の値", "過去の水準との差"), p_rows),
        [
            f"- 長期国債利回り：{p_bondYield}",
            f"- OE利回り−長期国債利回り：{p_spread}",
        ],
    ]


def buildOwnerEarnings(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    p_averageLabel = labelWithYears(
        x_run.rules, "B-501", "base_years", "直近{}年の平均", "直近の平均"
    )
    p_latest = formatCell(x_evaluation.indicators.ownerEarnings, figures.YEN)
    p_average = formatCell(x_evaluation.valuation.baseEarnings, figures.YEN)
    return [
        ["### オーナー・アーニングス"],
        [
            f"- 直近の年の値：{p_latest}",
            f"- {p_averageLabel}：{p_average}",
            f"- {ESTIMATE_TEXT}",
        ],
    ]


def buildJudgements(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    """28項目の表（番号46〜48）。"""
    p_judgeYears = x_run.rules.get("common.judge_years")
    p_rows = [
        (
            each.rule_id,
            each.label,
            describeLatest(each),
            describeTrend(x_run, x_evaluation, each, p_judgeYears),
            each.mark or each.status,
            describeReasons(each),
        )
        for each in x_evaluation.judgements
    ]
    p_header = (
        "ID",
        "項目",
        "実績値（直近）",
        labelWithYears(
            x_run.rules,
            "common.judge_years",
            "judge_years",
            "推移（直近{}年）",
            "推移（直近）",
        ),
        "判定",
        "理由と印",
    )
    return [["### 28項目の判定"], markdown.buildTable(p_header, p_rows)]


def describeLatest(x_judgement: judging.Judgement) -> str | None:
    """推移の直近の年の値と、まとめて比べた値。"""
    p_texts = [
        f"{series.label}：{formatCell(series.points[-1][1], series.unit)}"
        for series in x_judgement.series
        if series.points
    ]
    if x_judgement.result is not None:
        p_result = formatCell(x_judgement.result, x_judgement.resultUnit)
        p_texts.append(f"{x_judgement.resultLabel}：{p_result}")
    return " ／ ".join(p_texts) or None


def describeTrend(
    x_run: run.EvaluateRun,
    x_evaluation: evaluation.Evaluation,
    x_judgement: judging.Judgement,
    x_judgeYears: rules.RuleValues | rules.RuleProblem,
) -> str | None:
    """10年で見る項目の推移も、直近の数える年数分だけを出す。"""
    if isinstance(x_judgeYears, rules.RuleProblem):
        return figures.unreadableText(x_judgeYears)
    p_years = indicators.listRecentYears(
        x_evaluation.saved, x_judgeYears.values["judge_years"]
    )
    p_texts = []
    for series in x_judgement.series:
        p_points = "、".join(
            f"{year}年度 {formatCell(figure, series.unit)}"
            for year, figure in series.points
            if year in p_years
        )
        p_texts.append(f"{series.label}：{series.problem or p_points}")
    if x_judgement.peerYears:
        p_texts.append(describePeerMedians(x_run, x_judgement))
    return " ／ ".join(p_texts) or None


def describePeerMedians(x_run: run.EvaluateRun, x_judgement: judging.Judgement) -> str:
    """年度ごとの同じ業種の中央値と、使った会社（指定の順）。"""
    p_unit = x_judgement.series[0].unit
    p_texts = []
    for peerYear in x_judgement.peerYears:
        p_text = f"{peerYear.year}年度 {formatCell(peerYear.median, p_unit)}"
        p_companies = "、".join(
            f"{each.saved.company.code} {each.saved.company.name}"
            for each in x_run.evaluations
            if each.saved.company.code in peerYear.codes
        )
        p_texts.append(f"{p_text}（{p_companies}）" if p_companies else p_text)
    return f"同じ業種の中央値：{'、'.join(p_texts)}"


def describeReasons(x_judgement: judging.Judgement) -> str | None:
    """理由、印、足りない項目と年度（004-SPEC-07）、BS-13 を○にした年度。"""
    p_gaps = [describeGap(gap) for gap in x_judgement.gaps]
    p_buybacks = [describeBuybackYear(each) for each in x_judgement.buybackYears]
    p_texts = figures.joinUnique(
        (x_judgement.reasons, x_judgement.notes, p_gaps, p_buybacks)
    )
    return " ／ ".join(p_texts) or None


def describeBuybackYear(x_buyback: judging.BuybackYear) -> str:
    p_amount = formatCell(x_buyback.amount, figures.YEN)
    p_marketCap = formatCell(x_buyback.marketCap, figures.YEN)
    p_text = f"{x_buyback.year}年度：取得{p_amount}、時価総額{p_marketCap}"
    if x_buyback.usesIssuedShares:
        return f"{p_text}（発行済株式数で計算）"
    return p_text


def describeGap(x_gap: figures.Gap) -> str:
    p_year = describeYear(x_gap.year, x_gap.period_end)
    return f"{x_gap.label} {p_year}{x_gap.status}：{x_gap.reason}"


def buildTotal(x_evaluation: evaluation.Evaluation) -> list[str]:
    """合格数、項目数、B-310（番号49〜52）。"""
    p_total = x_evaluation.total
    p_bsCount = sum(each.rule_id.startswith("BS-") for each in x_evaluation.judgements)
    p_plcfCount = len(x_evaluation.judgements) - p_bsCount
    p_views = "、".join(f"{view} {p_total.bsViewPassed[view]}" for view in rules.VIEWS)
    p_bs = f"{p_total.bsPassed}/{p_bsCount}（{p_views}）"
    p_plcf = f"{p_total.plcfPassed}/{p_plcfCount}"
    p_safety = "、".join(p_total.failedSafety) or NOTHING
    # 対象外の会社は、0 や「なし」と区別できる文字にする（spec §3「表示の丸め」）。
    if x_evaluation.isExcluded:
        p_bs = p_plcf = p_safety = figures.EXCLUDED
    return [
        f"- BS の合格数：{p_bs}",
        f"- PL・CF の合格数：{p_plcf}",
        f"- データ不足の項目数：{p_total.missingCount}",
        f"- 対象外の項目数：{p_total.excludedCount}",
        f"- B-310（合格ライン）：{p_total.status}",
        f"- ×の「安全」の項目：{p_safety}",
    ]


def formatSaved(x_value: Decimal, x_unit: str) -> str:
    """状態を持たない保存値（終値、行の金額）の文字。"""
    return markdown.formatFigure(figures.Figure(x_value, HAS_VALUE), x_unit)


def formatTime(x_time: datetime) -> str:
    return x_time.isoformat(timespec="seconds")


def buildPricing(
    x_run: run.EvaluateRun,
    x_evaluation: evaluation.Evaluation,
    x_signals: list[str] | None = None,
) -> list[list[str]]:
    """項目8（番号53〜59）。

    x_signals は、決算の合図の行（005）。省けば、合図を扱わないことを出す。
    """
    p_latest = x_evaluation.saved.latestPrice
    p_valuation = x_evaluation.valuation
    p_rates = p_valuation.rates
    p_prices = (p_valuation.fair, p_valuation.tentative, p_valuation.main)
    p_lines = [
        f"- 現在株価：{formatSaved(p_latest.close, figures.PRICE)}（{p_latest.trade_date}）",
        f"- 時価総額：{formatCell(p_valuation.marketCap, figures.YEN)}",
    ]
    p_lines += [
        f"- {label}：{formatCell(price, figures.VALUE_PER_SHARE)}"
        for label, price in zip(
            ("適正価格", "打診買い価格", "本命価格"), p_prices, strict=True
        )
    ]
    p_gaps = figures.joinUnique(price.gaps for price in p_prices)
    if p_gaps:
        p_missing = " ／ ".join(describeGap(gap) for gap in p_gaps)
        p_lines.append(f"- 価格に足りない項目と年度：{p_missing}")
    p_conservative = formatCell(p_valuation.conservative, figures.VALUE_PER_SHARE)
    p_standard = formatCell(p_valuation.standard, figures.VALUE_PER_SHARE)
    p_growthLabel = labelWithYears(
        x_run.rules,
        "B-501",
        "forecast_years",
        "g1（最初の{}年の成長率）",
        "g1（予測期間の成長率）",
    )
    p_terminalLabel = labelWithYears(
        x_run.rules,
        "B-501",
        "forecast_years",
        "g2（{}年より先の成長率）",
        "g2（予測期間より先の成長率）",
    )
    p_lines += [
        f"- 価格の区分：{describeZone(p_valuation)}",
        f"- 保守的な価値：{p_conservative}",
        f"- 標準の価値：{p_standard}",
        f"- 安全域：{formatCell(p_valuation.safetyMargin, figures.PERCENT)}",
        f"- 基準オーナー収益：{formatCell(p_valuation.baseEarnings, figures.YEN)}",
        f"- {p_growthLabel}：{formatCell(p_valuation.growth, figures.PERCENT)}",
        describeRates("割引率", p_rates.conservativeDiscount, p_rates.standardDiscount),
        describeRates(
            p_terminalLabel,
            p_rates.conservativeTerminal,
            p_rates.standardTerminal,
        ),
        f"- 長期国債利回り：{formatCell(p_rates.bondYield, figures.PERCENT)}",
    ]
    if p_rates.bondYield.status == HAS_VALUE:
        p_lines.append(f"- 長期国債利回りの日付：{p_rates.bondDate or NOT_ENTERED}")
    if x_run.rules.isBondYieldMissing:
        p_lines.append(f"- {BOND_YIELD_NOTE}")
    p_lines += [
        f"- {PREMISE_TEXT}",
        f"- {ESTIMATE_TEXT}",
        *([f"- 決算の合図：{SIGNAL}"] if x_signals is None else x_signals),
    ]
    return [["## 8. 買い時の値段"], p_lines]


def describeRates(
    x_label: str, x_conservative: figures.Figure, x_standard: figures.Figure
) -> str:
    p_conservative = formatCell(x_conservative, figures.PERCENT)
    p_standard = formatCell(x_standard, figures.PERCENT)
    return f"- {x_label}：保守的 {p_conservative}、標準 {p_standard}"


def findComparison(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> comparison.SectorComparison | None:
    """その会社が入っている比較。同じ業種の指定がない会社と対象外の会社は None。"""
    p_code = x_evaluation.saved.company.code
    return next((each for each in x_run.comparisons if p_code in each.included), None)


def buildImpacts(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    """付記A（番号60〜62）。"""
    p_impacts = comparison.listImpacts(
        x_evaluation, findComparison(x_run, x_evaluation)
    )
    if not p_impacts:
        return [[IMPACT_TITLE], [NOTHING]]
    p_rows = [
        (
            each.label,
            describeYear(each.year, each.period_end),
            each.reason,
            "、".join(each.affected),
        )
        for each in p_impacts
    ]
    p_header = ("足りない項目", "年度", "理由", "影響する判定")
    return [[IMPACT_TITLE], markdown.buildTable(p_header, p_rows)]


def describeYear(x_year: int, x_periodEnd: date | None) -> str:
    p_periodEnd = "" if x_periodEnd is None else f"（{x_periodEnd}）"
    return f"{x_year}年度{p_periodEnd}"


def buildSources(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    """付記B（番号63〜71）。"""
    return [
        [SOURCE_TITLE],
        *buildRuleNumbers(x_run, x_evaluation),
        *buildYears(x_evaluation),
        *buildItems(x_evaluation),
        *buildDerived(x_evaluation),
        *buildPriceSources(x_evaluation),
        *buildReasons(x_evaluation),
    ]


def buildRuleNumbers(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    p_ids = "、".join(each.rule_id for each in x_evaluation.judgements)
    p_valuation = x_evaluation.valuation
    return [
        ["### ルールの番号と版"],
        [
            f"- 版：{describeVersions(x_run.rules)}",
            f"- 財務の判定：{p_ids}",
            f"- 価格：{PRICE_RULE}",
            f"- 価格の区分：{p_valuation.zoneRule or describeZone(p_valuation)}",
            f"- 合格ライン：{TOTAL_RULE}",
            f"- 比較：{COMPARISON_RULE}",
        ],
    ]


def buildYears(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    """使った年度ごとの決算期、会計基準、書類、取得元、取得日時。"""
    p_rows = []
    for year in x_evaluation.usedYears:
        p_year = x_evaluation.saved.years[year]
        p_rows.append(
            (
                f"{year}年度",
                p_year.rows.period_end.isoformat(),
                p_year.rows.standard,
                p_year.doc_id or NO_DOC_ID,
                p_year.source,
                formatTime(p_year.fetched_at),
            )
        )
    p_header = ("年度", "決算期", "会計基準", "書類 ID", "取得元", "取得日時")
    return [["### 年度ごとの出どころ"], markdown.buildTable(p_header, p_rows)]


def buildItems(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    """年度ごとの45項目の値と状態。"""
    p_header = ("項目", "値", "行の名前", "書類 ID", "取得元", "取得日時")
    p_blocks = [["### 使った数字"]]
    for year in x_evaluation.usedYears:
        p_year = x_evaluation.saved.years[year]
        p_rows = [
            buildItemRow(x_evaluation, year, p_year, key, item)
            for key, item in ITEMS.items()
        ]
        p_blocks += [
            [f"#### {year}年度の項目"],
            markdown.buildTable(p_header, p_rows),
        ]
    return p_blocks


def buildItemRow(
    x_evaluation: evaluation.Evaluation,
    x_year: int,
    x_finYear: FinYear,
    x_key: str,
    x_item,
) -> tuple:
    p_saved = x_evaluation.saved
    p_result = x_finYear.items[x_key]
    p_origin = (x_finYear.source, x_finYear.fetched_at)
    # 訂正報告書など、年度の書類と違う書類の値は、その書類の取得元を出す。
    if p_result.doc_id not in (None, x_finYear.doc_id):
        p_origin = p_saved.origin(x_year, p_result.doc_id)
    p_source, p_fetchedAt = p_origin
    return (
        x_item.label,
        formatCell(p_saved.item(x_year, x_key), ITEM_UNITS[x_item.kind]),
        p_result.row_name,
        p_result.doc_id or NO_DOC_ID,
        p_source,
        formatTime(p_fetchedAt),
    )


def buildDerived(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    """行から取った値と、足した項目と行（番号66）。"""
    p_rows = []
    for series in x_evaluation.derivedValues:
        for year, figure in series.points:
            p_total = (series.label, f"{year}年度", formatCell(figure, series.unit))
            if not figure.sources:
                p_rows.append((*p_total, None, None, None, None, None, None))
            p_rows += [
                (
                    *p_total,
                    each.item,
                    each.row_name,
                    formatSaved(each.amount, series.unit),
                    each.doc_id or NO_DOC_ID,
                    each.source,
                    formatTime(each.fetched_at),
                )
                for each in figure.sources
            ]
    p_header = (
        "値",
        "年度",
        "合計",
        "足した項目",
        "行の名前",
        "金額",
        "書類 ID",
        "取得元",
        "取得日時",
    )
    return [["### 行から取った値"], markdown.buildTable(p_header, p_rows)]


def buildPriceSources(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    """株価、年度末の株価、分割、株数（番号67〜69）。"""
    p_latest = x_evaluation.saved.latestPrice
    p_latestRow = (
        p_latest.trade_date.isoformat(),
        formatSaved(p_latest.close, figures.PRICE),
        p_latest.source,
        formatTime(p_latest.fetched_at),
    )
    p_yearEndRows = [
        (
            f"{each.year}年度",
            None if each.trade_date is None else each.trade_date.isoformat(),
            formatCell(each.price, figures.PRICE),
            each.source,
            None if each.fetched_at is None else formatTime(each.fetched_at),
            formatCell(each.shares, figures.SHARES),
            formatCell(each.marketCap, figures.YEN),
        )
        for each in x_evaluation.yearEnds
    ]
    p_splitRows = [
        (each.ex_date.isoformat(), f"{each.factor.normalize():f}")
        for each in x_evaluation.splits
    ]
    p_splits = [f"- 分割・併合：{NOTHING}"]
    if p_splitRows:
        p_splits = markdown.buildTable(("権利落ち日", "倍率"), p_splitRows)
    p_shares = formatCell(x_evaluation.valuation.shares, figures.SHARES)
    p_latestHeader = ("取引日", "終値", "取得元", "取得日時")
    p_yearEndHeader = (
        "年度",
        "取引日",
        "終値",
        "取得元",
        "取得日時",
        "直した後の株数",
        "時価総額",
    )
    return [
        ["### 最新の株価"],
        markdown.buildTable(p_latestHeader, [p_latestRow]),
        ["### 年度末の株価"],
        markdown.buildTable(p_yearEndHeader, p_yearEndRows),
        ["### 分割と株数"],
        p_splits,
        [f"- 価格に使った外の株数：{p_shares}"],
    ]


def buildReasons(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    """判定ごとの理由と、使った値の名前（番号70）。"""
    p_rows = [
        (each.rule_id, "、".join(each.inputs), describeReasons(each))
        for each in x_evaluation.judgements
    ]
    p_header = ("ID", "使った値", "理由と印")
    return [["### 判定ごとの理由"], markdown.buildTable(p_header, p_rows)]
