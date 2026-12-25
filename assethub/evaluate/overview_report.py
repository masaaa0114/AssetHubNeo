"""全体の一覧と比較の文書（004-SPEC-02、04、05、29、30、33、36）。

受け取った値を文字にするだけで、計算しない。
"""

from assethub.evaluate import (
    company_report,
    comparison,
    evaluation,
    figures,
    judging,
    markdown,
    run,
)

SUMMARY_HEADER = (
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
)
SUCCEEDED = "成功"
NOTHING = company_report.NOTHING
NO_SAME_SECTOR = "同じ業種の指定がない"


def buildSummary(x_run: run.EvaluateRun) -> str:
    """全体の一覧（plan §1.7 の番号1〜17）。"""
    p_rules = x_run.rules
    p_rows = {
        each.saved.company.code: buildResultRow(x_run, each)
        for each in x_run.evaluations
    }
    p_rows |= {each.code: buildFailureRow(each) for each in x_run.failures}
    p_note = NOTHING
    if p_rules.isBondYieldMissing:
        p_note = f"- {company_report.BOND_YIELD_NOTE}"
    p_text = NOTHING
    if p_rules.text is not None:
        p_body = p_rules.text.rstrip("\n")
        p_text = f"```yaml\n{p_body}\n```"
    return markdown.joinBlocks(
        [
            ["# 全体の一覧"],
            [
                f"- 実行日時：{company_report.formatTime(x_run.startedAt)}",
                f"- 指定した証券コード：{'、'.join(x_run.codes)}",
                f"- 成功{len(x_run.evaluations)}件",
                f"- 失敗{len(x_run.failures)}件",
            ],
            ["## 会社の一覧"],
            markdown.buildTable(SUMMARY_HEADER, [p_rows[code] for code in x_run.codes]),
            [f"- ルールの版：{company_report.describeVersions(p_rules)}"],
            ["## ルールの読み取り"],
            company_report.listProblems(p_rules) or [NOTHING],
            ["## 未対応のルール"],
            company_report.listUnsupported(p_rules) or [NOTHING],
            ["## 長期国債利回り"],
            [p_note],
            ["## 付記 rules-params.yaml の全文"],
            [p_text],
        ]
    )


def buildResultRow(
    x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation
) -> tuple:
    p_saved = x_evaluation.saved
    p_total = x_evaluation.total
    p_valuation = x_evaluation.valuation
    p_bs = f"{p_total.bsPassed}/{p_total.bsJudged}"
    p_plcf = f"{p_total.plcfPassed}/{p_total.plcfJudged}"
    if x_evaluation.isExcluded:
        p_bs = p_plcf = figures.EXCLUDED
    p_prices = (p_valuation.fair, p_valuation.tentative, p_valuation.main)
    return (
        p_saved.company.code,
        p_saved.company.name,
        p_saved.company.sector33,
        SUCCEEDED,
        p_saved.latestPeriodEnd.isoformat(),
        describeTotal(x_run, x_evaluation),
        p_bs,
        p_plcf,
        str(p_total.missingCount),
        company_report.formatSaved(p_saved.latestPrice.close, figures.PRICE),
        p_saved.latestPrice.trade_date.isoformat(),
        *(
            company_report.formatCell(price, figures.VALUE_PER_SHARE)
            for price in p_prices
        ),
        company_report.describeZone(p_valuation),
    )


def buildFailureRow(x_failure: run.FailedCompany) -> tuple:
    p_cells = (
        x_failure.code,
        x_failure.name,
        x_failure.sector,
        f"失敗：{'、'.join(x_failure.reasons)}",
    )
    return (*p_cells, *[None] * (len(SUMMARY_HEADER) - len(p_cells)))


def describeTotal(x_run: run.EvaluateRun, x_evaluation: evaluation.Evaluation) -> str:
    """B-310 の結果。読み取れないときは、その理由（TotalResult にないので rules から）。"""
    p_status = x_evaluation.total.status
    if p_status != figures.UNREADABLE_RULE:
        return p_status
    p_reasons = figures.joinUnique(
        (
            judging.listStopReasons(x_run.rules),
            judging.listProblemTexts((x_run.rules.get("B-310"),)),
        )
    )
    p_figure = figures.Figure(None, p_status, "、".join(p_reasons))
    return company_report.formatCell(p_figure, figures.COUNT)


def buildComparison(x_run: run.EvaluateRun) -> str:
    """比較の文書（plan §1.7 の番号18〜29）。"""
    p_names = {
        each.saved.company.code: each.saved.company.name for each in x_run.evaluations
    }
    p_names |= {each.code: each.name for each in x_run.failures}
    p_blocks = [["# 比較"]]
    if not x_run.comparisons:
        p_note = company_report.NO_PEERS
        if listSectorsLosingPeers(x_run):
            p_note = company_report.PEERS_FAILED
        p_blocks.append([p_note])
    for sector in x_run.comparisons:
        p_blocks += buildSector(sector, p_names)
    p_blocks += buildUncompared(x_run, p_names)
    return markdown.joinBlocks(p_blocks)


def listSectorsLosingPeers(x_run: run.EvaluateRun) -> frozenset[str]:
    p_sectors = [each.saved.company.sector33 for each in x_run.evaluations]
    return run.listSectorsLosingPeers(p_sectors, x_run.failures)


def buildSector(
    x_comparison: comparison.SectorComparison, x_names: dict[str, str | None]
) -> list[list[str]]:
    """1業種の、入れた会社、外した会社、項目ごとの表。"""
    p_included = [
        (code, x_names[code], "、".join(x_comparison.marks.get(code, ())) or None)
        for code in x_comparison.included
    ]
    p_dropped = [
        (code, x_names[code], reason) for code, reason in x_comparison.dropped.items()
    ]
    p_blocks = [
        [f"## {x_comparison.sector}"],
        ["### 比較に入れた会社"],
        markdown.buildTable(("証券コード", "社名", "印"), p_included),
        ["### 外した会社"],
        buildReasonTable(p_dropped),
    ]
    for column in x_comparison.columns:
        p_blocks += buildColumn(column, x_comparison.included, x_names)
    return p_blocks


def buildColumn(
    x_column: comparison.ComparisonColumn,
    x_codes: tuple[str, ...],
    x_names: dict[str, str | None],
) -> list[list[str]]:
    """中央値（出せなければ理由）と、会社ごとの値、順位、差、印。"""
    if x_column.problem is None:
        p_median = company_report.formatCell(x_column.median, x_column.unit)
        p_summary = f"- 中央値：{p_median}"
    else:
        p_summary = f"- 順位を出さない理由：{x_column.problem}"
    p_rows = []
    for code in x_codes:
        p_rank = x_column.ranks.get(code)
        p_difference = x_column.differences.get(code)
        p_rows.append(
            (
                code,
                x_names[code],
                company_report.formatCell(x_column.values[code], x_column.unit),
                None if p_rank is None else f"{p_rank}位",
                None
                if p_difference is None
                else markdown.formatDifference(p_difference, x_column.unit),
                "、".join(x_column.marks.get(code, ())) or None,
            )
        )
    p_header = ("証券コード", "社名", "値", "順位", "中央値との差", "印")
    return [
        [f"### {x_column.label}"],
        [p_summary],
        markdown.buildTable(p_header, p_rows),
    ]


def buildUncompared(
    x_run: run.EvaluateRun, x_names: dict[str, str | None]
) -> list[list[str]]:
    """どの業種の比較にも、入れた会社としても外した会社としても出ない会社。"""
    p_listed = {
        code
        for sector in x_run.comparisons
        for code in (*sector.included, *sector.dropped)
    }
    p_losing = listSectorsLosingPeers(x_run)
    p_reasons = {}
    for each in x_run.evaluations:
        p_reason = NO_SAME_SECTOR
        if each.saved.company.sector33 in p_losing:
            p_reason = judging.PEERS_FAILED
        if each.isExcluded:
            p_reason = figures.EXCLUDED
        p_reasons[each.saved.company.code] = p_reason
    p_reasons |= {each.code: "、".join(each.reasons) for each in x_run.failures}
    p_rows = [
        (code, x_names[code], p_reasons[code])
        for code in x_run.codes
        if code not in p_listed
    ]
    return [["## どの業種の比較にも入らない会社"], buildReasonTable(p_rows)]


def buildReasonTable(x_rows: list[tuple]) -> list[str]:
    """外した会社と理由。いなければ「なし」。"""
    if not x_rows:
        return [NOTHING]
    return markdown.buildTable(("証券コード", "社名", "理由"), x_rows)
