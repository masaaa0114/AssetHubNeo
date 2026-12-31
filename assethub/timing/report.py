"""「今が買い時か」のレポート（006-SPEC-16、17）。

受け取った値を文字にする。会社の質と価格の区分は、分けて出すだけで変えない。
"""

from typing import TYPE_CHECKING

from assethub.data.store import JQUANTS_SOURCE
from assethub.evaluate import company_report, figures, markdown
from assethub.evaluate import rules as evaluate_rules
from assethub.judge import summary_report
from assethub.timing import earnings, judging, rules
from assethub.timing import saved as timing_saved

if TYPE_CHECKING:
    from assethub.timing.service import TimedCompany, TimingRun

NOTHING = company_report.NOTHING
HOW_TO_BUY = (
    "買値と期間を入れると撤退ラインを出す。命令では"
    " --buy <証券コード>=<買値>:短期、根拠のラインは --line <証券コード>=<価格>"
)
NOT_COUNTED = "この結果で、会社の質と価格の区分は変わらない"
ADVICE_NOTE = "投資助言ではない。売買の最終判断は自分でする"
OLD_PRICE = "株価が古い"
PROTECT_LABEL = "- 年の後半の注意（S-004）"
SUMMARY_HEADER = (
    "証券コード",
    "社名",
    "業種",
    "会社の質と価格",
    "今が買い時か",
    "株価",
    "株価の日付",
    "制度信用倍率",
    "トレンド終了のサイン",
    "印",
    "失敗の理由",
)
# レポートに文のまま出す心得。
NOTE_IDS = ("S-408", "S-502", "S-506", "S-604")
# (価格の区分, 番号, 分割買いの目安)。
SPLIT_GUIDES = {
    "強い買い": "本格的に買う範囲（本命価格以下）。分けて買う",
    "買い": "一部だけ買う範囲（打診買い価格以下）。残りは本命価格まで待つ",
    "ウォッチ": "まだ買わずに待つ範囲（打診買い価格より上）",
    "見送り": "買わない範囲（適正価格より上）",
}


def formatFigure(x_figure: figures.Figure, x_unit: str) -> str:
    """値。なければ状態と理由。"""
    if x_figure.status == figures.HAS_VALUE:
        return markdown.formatFigure(x_figure, x_unit)
    if not x_figure.reason or x_figure.status == figures.UNREADABLE_RULE:
        return x_figure.reason or x_figure.status
    return f"{x_figure.status}（{x_figure.reason}）"


def describeQuality(x_company: "TimedCompany") -> str:
    """会社の質と価格の区分。"""
    p_judged = x_company.judged
    if p_judged.verdict is None:
        return "、".join(p_judged.failureReasons) or NOTHING
    return summary_report.describeKind(p_judged.verdict)


def countEndings(x_timing: judging.Timing) -> str:
    """出ているトレンド終了のサインの数。"""
    p_met = [each.label for each in x_timing.endings if each.status == judging.MET]
    if p_met:
        return "、".join(p_met)
    if any(each.status != judging.NOT_MET for each in x_timing.endings):
        return "確かめられない項目がある"
    return "出ていない"


def listMarks(x_run: "TimingRun", x_company: "TimedCompany") -> list[str]:
    """株価の日付が、実行日から暦で old_days 日を超えて古い印。"""
    p_timing = x_company.timing
    if p_timing is None or p_timing.priceDate is None:
        return []
    try:
        p_limit = x_run.rules.period("old_days")
    except rules.Stopped as p_err:
        return [f"株価が古いかを確かめられない：{p_err.reason}"]
    p_days = (x_run.startedAt.date() - p_timing.priceDate).days
    return [OLD_PRICE] if p_days > p_limit else []


def describeMark(x_mark: str, x_company: "TimedCompany") -> str:
    if x_mark != OLD_PRICE:
        return x_mark
    return f"{x_mark}（python -m assethub timing fetch {x_company.code} で取り直す）"


def listProblems(x_run: "TimingRun") -> list[str]:
    """ルールと定性評価ファイルの読み取りの問題。"""
    return list(
        dict.fromkeys(
            [
                *summary_report.listReadingProblems(x_run.judgeRun),
                *(
                    company_report.describeProblem(each)
                    for each in x_run.rules.problems
                ),
            ]
        )
    )


def describeVersions(x_run: "TimingRun") -> str:
    p_versions = {
        **x_run.judgeRun.evaluateRun.rules.versions,
        rules.SHO_FILE: x_run.rules.version,
    }
    return company_report.formatVersions(p_versions)


def buildSummaryRow(x_run: "TimingRun", x_company: "TimedCompany") -> tuple:
    p_judged = x_company.judged
    p_cells = [p_judged.code, p_judged.name, p_judged.sector]
    p_timing = x_company.timing
    if p_timing is None:
        return (*p_cells, *[None] * 7, "、".join(x_company.failureReasons))
    return (
        *p_cells,
        describeQuality(x_company),
        p_timing.result,
        formatFigure(p_timing.close, figures.PRICE),
        str(p_timing.priceDate),
        formatFigure(p_timing.marginRatio, figures.TIMES),
        countEndings(p_timing),
        "、".join(listMarks(x_run, x_company)) or None,
        None,
    )


def buildSummary(x_run: "TimingRun") -> str:
    p_failed = len(x_run.listFailed())
    p_problems = listProblems(x_run) or [summary_report.NO_READING_PROBLEMS]
    p_protect = judging.buildProtectNote(x_run.rules, x_run.startedAt.date())
    return markdown.joinBlocks(
        [
            ["# 今が買い時か：全体の一覧"],
            [
                f"- 実行日時：{company_report.formatTime(x_run.startedAt)}",
                f"- 成功{len(x_run.companies) - p_failed}件、失敗{p_failed}件",
                *([] if p_protect is None else [f"{PROTECT_LABEL}：{p_protect}"]),
                f"- {NOT_COUNTED}",
                f"- {ADVICE_NOTE}",
            ],
            ["## 会社の一覧"],
            markdown.buildTable(
                SUMMARY_HEADER,
                [buildSummaryRow(x_run, each) for each in x_run.companies],
            ),
            ["## ルールの版と読み取りの問題"],
            [
                f"- ルールの版：{describeVersions(x_run)}",
                *(f"- {each}" for each in p_problems),
            ],
            ["## 付記 rules-params.yaml の全文"],
            summary_report.buildRulesText(x_run.judgeRun.evaluateRun.rules.text),
        ]
    )


def buildCompany(x_run: "TimingRun", x_company: "TimedCompany") -> str:
    p_timing = x_company.timing
    p_judged = x_company.judged
    p_marks = [
        f"- 印：{describeMark(each, x_company)}" for each in listMarks(x_run, x_company)
    ]
    p_protect = []
    if p_timing.protectNote is not None:
        p_protect = [[f"{PROTECT_LABEL}：{p_timing.protectNote}"]]
    return markdown.joinBlocks(
        [
            [f"# {p_judged.name}（{p_judged.code}）今が買い時か"],
            [
                f"- 実行日時：{company_report.formatTime(x_run.startedAt)}",
                f"- 株価：{describeClose(p_timing)}",
                f"- 会社の質と価格：{describeQuality(x_company)}",
                f"- 今が買い時か：{p_timing.result}",
                *(f"  - {reason}" for reason in p_timing.reasons),
                f"- {NOT_COUNTED}",
                f"- {ADVICE_NOTE}",
                *p_marks,
            ],
            *p_protect,
            ["## 1. 需給"],
            buildSupplyLines(x_company),
            buildFindings(p_timing.supply),
            ["## 2. 業績の進捗率"],
            *buildProgress(x_company.earnings),
            ["## 3. テクニカル"],
            buildFindings(p_timing.entries),
            ["## 4. 分割買いの目安"],
            buildSplitLines(x_run, x_company),
            ["## 5. 利確・撤退の目安"],
            ["### 利確の目安になる価格（S-501）"],
            ["- 一度に全部ではなく、分けて売る"],
            buildLevels(p_timing),
            ["### トレンド終了のサイン（S-503）"],
            buildFindings(p_timing.endings),
            ["### 撤退ライン（S-505）"],
            *buildExitBlocks(p_timing.exitPlan),
            ["## 6. 四半期の業績"],
            *buildQuarters(x_company.earnings),
            ["## 7. 会社の予想と修正の履歴"],
            *buildForecastParts(x_company),
            ["## 8. 心得"],
            [f"- {ruleId}：{x_run.rules.text(ruleId)}" for ruleId in NOTE_IDS],
            ["## 付記 数字の出どころ"],
            buildSources(x_run, x_company),
        ]
    )


def describeClose(x_timing: judging.Timing) -> str:
    p_day = f"（{x_timing.priceDate} の終値）" if x_timing.priceDate else ""
    return f"{formatFigure(x_timing.close, figures.PRICE)}{p_day}"


def buildFindings(x_findings: tuple[judging.Finding, ...]) -> list[str]:
    return markdown.buildTable(
        ("ルール", "見ること", "結果", "根拠"),
        [(each.ruleId, each.label, each.status, each.basis) for each in x_findings],
    )


def buildSupplyLines(x_company: "TimedCompany") -> list[str]:
    p_timing = x_company.timing
    p_ratio = formatFigure(p_timing.marginRatio, figures.TIMES)
    p_day = f"（申込日 {p_timing.marginDate}）" if p_timing.marginDate else ""
    p_state = x_company.data.states.get(timing_saved.MARGINS)
    p_lines = [
        f"- 制度信用倍率（S-301）：{p_ratio}{p_day}",
    ]
    # 前に取れた値を使っているときは、最後に取れなかったことを知らせる。
    if p_state is not None and p_state.reason and p_timing.marginDate:
        p_lines.append(
            f"- 注意：最後の取得では信用残高が取れなかった（{p_state.reason}）"
        )
    return p_lines


def listSplitGuides(
    x_run: "TimingRun", x_company: "TimedCompany"
) -> list[tuple[str, str]]:
    """分割買いの (見出し, 中身)。"""
    p_evaluation = x_company.evaluation
    if p_evaluation is None:
        p_reason = "、".join(x_company.judged.failureReasons)
        return [("価格の目安", f"{figures.MISSING}（{p_reason}）")]
    p_valuation = p_evaluation.valuation
    p_unit = figures.VALUE_PER_SHARE
    p_guides = [
        ("一部を買う価格（B-504、打診買い価格）", p_valuation.tentative),
        ("本格的に買う価格（B-502、本命価格）", p_valuation.main),
    ]
    p_lines = [(label, formatFigure(price, p_unit)) for label, price in p_guides]
    p_zone = company_report.describeZone(p_valuation)
    p_rule = f"（{p_valuation.zoneRule}）" if p_valuation.zoneRule else ""
    p_guide = SPLIT_GUIDES.get(p_valuation.zone)
    p_lines.append(
        ("今の株価", f"{p_zone}{p_rule}" + (f"：{p_guide}" if p_guide else ""))
    )
    return p_lines


def buildSplitLines(x_run: "TimingRun", x_company: "TimedCompany") -> list[str]:
    return [
        f"- S-408：{x_run.rules.text('S-408')}",
        *(f"- {label}：{text}" for label, text in listSplitGuides(x_run, x_company)),
    ]


def describeGap(x_level: judging.Level) -> str:
    """今の終値からの差。届いていれば、そのことも書く。"""
    if x_level.gap is None:
        return "-"
    p_gap = figures.Figure(x_level.gap, figures.HAS_VALUE)
    p_text = markdown.formatFigure(p_gap, figures.PERCENT)
    if x_level.isPassed:
        return f"{p_text}（すでに超えている）"
    return f"+{p_text}"


def buildLevels(x_timing: judging.Timing) -> list[str]:
    return markdown.buildTable(
        ("目安", "価格", "今の終値との差"),
        [
            (each.label, formatFigure(each.price, figures.PRICE), describeGap(each))
            for each in x_timing.levels
        ],
    )


def describeBelow(x_line: judging.ExitLine) -> str:
    if x_line.isBelow is None:
        return ""
    p_text = "下回っている" if x_line.isBelow else "下回っていない"
    return f"（終値は{p_text}）"


def listExitLines(x_plan: judging.ExitPlan) -> list[str]:
    """指定した値、撤退ライン、言えること。"""
    p_given = x_plan.purchase
    p_lines = []
    if p_given is not None and p_given.price is not None:
        p_price = company_report.formatSaved(p_given.price, figures.PRICE)
        p_term = f"（{p_given.term}）" if p_given.term else ""
        p_lines.append(f"指定した買値：{p_price}{p_term}。今の株の単位として使う")
    p_lines += [
        f"{each.label}：{formatFigure(each.price, figures.PRICE)}{describeBelow(each)}"
        for each in x_plan.lines
    ]
    return [*p_lines, *x_plan.messages]


def buildExitBlocks(x_plan: judging.ExitPlan) -> list[list[str]]:
    p_blocks = [[f"- {each}" for each in listExitLines(x_plan)]]
    p_given = x_plan.purchase
    if p_given is None or None in (p_given.price, p_given.term):
        p_blocks.append([f"- {HOW_TO_BUY}"])
    return p_blocks


def buildProgress(x_earnings: earnings.Earnings) -> list[list[str]]:
    p_progress = x_earnings.progress
    if p_progress is None:
        p_reason = "データ不足（四半期の業績と予想が保存されていない）"
        if x_earnings.quarters:
            p_reason = "最新の決算が通期か、その期の予想がないため、進捗率はない"
        return [[f"- {p_reason}"]]
    p_quarter = p_progress.quarter
    p_rows = [
        (
            item[0],
            formatFigure(total, item[-1]),
            formatFigure(rate, figures.PERCENT),
        )
        for item, total, rate in zip(
            earnings.PROFIT_ITEMS, p_quarter.totals, p_progress.rates, strict=True
        )
    ]
    p_margin = formatFigure(p_quarter.totalMargin, figures.PERCENT)
    return [
        [
            (
                f"- {p_quarter.fyEnd}期の{p_quarter.kind}までの累計と、通期の予想"
                f"（{p_progress.forecast.row.disc_date}開示）に対する進捗率（S-301）"
            ),
            f"- 営業利益率（累計）：{p_margin}",
        ],
        markdown.buildTable(("項目", "累計", "進捗率"), p_rows),
    ]


def formatChange(x_figure: figures.Figure) -> str:
    """符号つきの差。なければ状態と理由。"""
    if x_figure.status == figures.HAS_VALUE:
        return markdown.formatDifference(x_figure, figures.YEN)
    return formatFigure(x_figure, figures.YEN)


def buildQuarters(x_earnings: earnings.Earnings) -> list[list[str]]:
    if not x_earnings.quarters:
        return [[f"{figures.MISSING}（決算の要約が保存されていない）"]]
    p_blocks = []
    p_profits = tuple(item[0] for item in earnings.PROFIT_ITEMS)
    for title, columns, pick in (
        (
            "### 3か月分",
            (*p_profits, "営業利益率"),
            lambda x_each: (x_each.singles, x_each.singleMargin),
        ),
        (
            "### 3か月分の、前の年の同じ四半期との差",
            p_profits,
            lambda x_each: (x_each.differences, None),
        ),
        (
            "### 期首からの累計",
            (*p_profits, "営業利益率"),
            lambda x_each: (x_each.totals, x_each.totalMargin),
        ),
    ):
        p_rows = []
        for quarter in x_earnings.quarters:
            p_values, p_margin = pick(quarter)
            p_isGap = p_margin is None
            p_cells = [
                formatChange(each) if p_isGap else formatFigure(each, figures.YEN)
                for each in p_values
            ]
            if not p_isGap:
                p_cells.append(formatFigure(p_margin, figures.PERCENT))
            p_day = "開示がない" if quarter.row is None else str(quarter.row.disc_date)
            p_rows.append((str(quarter.fyEnd), quarter.kind, p_day, *p_cells))
        p_blocks += [
            [title],
            markdown.buildTable(("決算期", "四半期", "開示日", *columns), p_rows),
        ]
    return p_blocks


def buildForecastParts(x_company: "TimedCompany") -> list[list[str]]:
    """通期の予想、中間期の予想、1株の金額の注意。"""
    p_earnings = x_company.earnings
    return [
        ["### 通期の予想"],
        buildForecasts(p_earnings.forecasts, earnings.FORECAST_ITEMS),
        ["### 中間期（2Q までの累計）の予想"],
        buildForecasts(p_earnings.halfForecasts, earnings.HALF_ITEMS),
        *describeSplits(x_company),
    ]


def describeSplits(x_company: "TimedCompany") -> list[list[str]]:
    """1株の金額は開示の時のまま。分割があれば、比べられないことを書く。"""
    p_splits = [
        f"{each.ex_date}に{each.factor.normalize():f}倍"
        for each in x_company.data.splits
    ]
    if not p_splits:
        return []
    return [
        [
            (
                "- 注意：1株利益と1株配当は、会社が開示した時の金額のまま。"
                f"株式の分割・併合（権利落ち日と株数の倍率：{'、'.join(p_splits)}）の"
                "前後では、そのまま比べられない"
            )
        ]
    ]


def buildForecasts(x_forecasts, x_items) -> list[str]:
    if not x_forecasts:
        return [f"{figures.MISSING}（会社の予想が保存されていない）"]
    p_header = (
        "対象の決算期",
        "開示日",
        "開示の種類",
        *(item[0] for item in x_items),
        "前の予想からの変化",
    )
    p_rows = [
        (
            str(each.fyEnd),
            str(each.row.disc_date),
            earnings.describeDocument(each.row),
            *(
                markdown.formatFigure(value, item[-1])
                for item, value in zip(x_items, each.values, strict=True)
            ),
            each.change,
        )
        for each in x_forecasts
    ]
    return markdown.buildTable(p_header, p_rows)


def buildSources(x_run: "TimingRun", x_company: "TimedCompany") -> list[str]:
    p_data = x_company.data
    p_timing = x_company.timing
    p_lines = [
        (
            f"- 株価：{JQUANTS_SOURCE}、取引日 {p_timing.priceDate}、"
            f"取得 {formatOptionalTime(p_data.priceFetchedAt)}。調整後の終値で計算した"
        )
    ]
    for label, kind in (
        ("決算の要約", timing_saved.STATEMENTS),
        ("信用残高", timing_saved.MARGINS),
    ):
        p_state = p_data.states.get(kind)
        p_text = judging.NOT_FETCHED
        if p_state is not None:
            p_result = p_state.reason or "成功"
            p_text = f"最後の取得 {formatOptionalTime(p_state.fetchedAt)}、{p_result}"
        p_lines.append(f"- {label}：{JQUANTS_SOURCE}、{p_text}")
    return [
        *p_lines,
        f"- 数値としきい値：context/{evaluate_rules.PARAMS_FILE}",
        f"- ルールの版：{describeVersions(x_run)}",
    ]


def formatOptionalTime(x_time) -> str:
    return NOTHING if x_time is None else company_report.formatTime(x_time)
