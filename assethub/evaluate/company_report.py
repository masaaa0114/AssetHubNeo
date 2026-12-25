"""会社ごとの文書（004-SPEC-29）。受け取った値を文字にするだけで、計算しない。"""

from assethub.data.item_result import HAS_VALUE
from assethub.evaluate import (
    evaluation,
    figures,
    indicators,
    judging,
    markdown,
    rules,
    run,
    valuation,
)

NO_PEERS = "該当なし（同じ業種の指定がない）"
NOT_WRITTEN_YET = "未作成（005 で扱う）"
ROIC = "未定"
ESTIMATE_TEXT = (
    "維持のための設備投資は減価償却費と同じとみなす（オーナー収益＝当期純利益）"
)
NOTHING = "なし"


def buildCompanyReport(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> str:
    """見出し、項目5、項目6。ブロックの間は1行空ける。"""
    p_blocks = [
        *buildHeading(x_run, x_evaluation),
        *buildCompetitors(x_run, x_evaluation),
        *buildStrength(x_run, x_evaluation),
    ]
    return "\n\n".join("\n".join(block) for block in p_blocks) + "\n"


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
    p_saved = x_evaluation.saved
    p_years = x_evaluation.usedYears
    p_range = f"{p_years[0]}年度〜{p_years[-1]}年度" if p_years else NOTHING
    p_sources = figures.joinUnique(
        [
            [p_saved.years[year].source for year in p_years],
            [p_saved.latestPrice.source],
        ]
    )
    p_versions = "、".join(
        f"{file} {version or rules.VERSION_UNREADABLE}"
        for file, version in x_run.rules.versions.items()
    )
    p_valuation = x_evaluation.valuation
    p_zone = p_valuation.zone or f"出せない（{p_valuation.zoneReason}）"
    p_blocks = [
        [f"# {p_saved.company.name}（{p_saved.company.code}）"],
        [
            f"- 分析日：{x_run.startedAt.date().isoformat()}",
            f"- データの年度：{p_range}",
            f"- 取得元：{'、'.join(p_sources)}",
            f"- ルールの版：{p_versions}",
            f"- B-310（合格ライン）：{x_evaluation.total.status}",
            f"- 価格の区分：{p_zone}",
        ],
    ]
    p_problems = [
        *(f"- {ruleId} は未対応" for ruleId in x_run.rules.unsupported),
        *(f"- {describeProblem(problem)}" for problem in x_run.rules.problems),
    ]
    return [*p_blocks, p_problems] if p_problems else p_blocks


def describeProblem(x_problem: rules.RuleProblem) -> str:
    if x_problem.reason == rules.VERSION_UNREADABLE:
        return f"{rules.VERSION_UNREADABLE}（context/{x_problem.file}）"
    return figures.unreadableText(x_problem)


def buildCompetitors(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> list[list[str]]:
    """指定した同じ業種の会社の、直近の年の比率（番号35、36）。"""
    p_sector = x_evaluation.saved.company.sector33
    p_peers = [
        each for each in x_run.evaluations if each.saved.company.sector33 == p_sector
    ]
    p_title = ["## 5. 競合他社との比較"]
    if len(p_peers) < 2:
        return [p_title, [NO_PEERS]]
    p_rows = [
        (
            each.saved.company.name,
            each.saved.latestPeriodEnd.isoformat(),
            formatCell(each.indicators.latestGrossMargin, figures.PERCENT),
            formatCell(each.indicators.latestOperatingMargin, figures.PERCENT),
            formatCell(each.indicators.latestReturnOnEquity, figures.PERCENT),
            NOT_WRITTEN_YET,
            NOT_WRITTEN_YET,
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
        *buildProfitability(p_indicators),
        *buildCashAndSafety(p_indicators),
        *buildCapitalUse(x_evaluation),
        *buildMultiples(x_evaluation),
        *buildOwnerEarnings(x_evaluation),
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


def buildProfitability(x_indicators: indicators.Indicators) -> list[list[str]]:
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
            f"- ROE の10年平均：{p_average}",
            f"- ROE の10年最低：{p_lowest}",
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


def buildOwnerEarnings(x_evaluation: evaluation.Evaluation) -> list[list[str]]:
    p_latest = formatCell(x_evaluation.indicators.ownerEarnings, figures.YEN)
    p_average = formatCell(x_evaluation.valuation.baseEarnings, figures.YEN)
    return [
        ["### オーナー・アーニングス"],
        [
            f"- 直近の年の値：{p_latest}",
            f"- 直近5年の平均：{p_average}",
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
            describeTrend(x_evaluation, each, p_judgeYears),
            each.mark or each.status,
            describeReasons(each),
        )
        for each in x_evaluation.judgements
    ]
    p_header = (
        "ID",
        "項目",
        "実績値（直近）",
        "推移（直近5年）",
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
    return " ／ ".join(p_texts) or None


def describeReasons(x_judgement: judging.Judgement) -> str | None:
    """理由、印、足りない項目と年度（004-SPEC-07）。"""
    p_gaps = [describeGap(gap) for gap in x_judgement.gaps]
    p_texts = figures.joinUnique((x_judgement.reasons, x_judgement.notes, p_gaps))
    return " ／ ".join(p_texts) or None


def describeGap(x_gap: figures.Gap) -> str:
    p_periodEnd = "" if x_gap.period_end is None else f"（{x_gap.period_end}）"
    return f"{x_gap.label} {x_gap.year}年度{p_periodEnd}{x_gap.status}：{x_gap.reason}"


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
