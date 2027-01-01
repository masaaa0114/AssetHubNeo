"""「今が買い時か」のレポート（006-SPEC-16、17）。

受け取った値を文字にする。会社の質と価格の区分は、分けて出すだけで変えない。
"""

from typing import TYPE_CHECKING

from assethub.data.store import JQUANTS_SOURCE
from assethub.evaluate import company_report, figures, markdown
from assethub.evaluate import rules as evaluate_rules
from assethub.judge import summary_report
from assethub.timing import earnings, entry, judging, rules, targets
from assethub.timing import saved as timing_saved

if TYPE_CHECKING:
    from assethub.timing.service import TimedCompany, TimingRun

NOTHING = company_report.NOTHING
HOW_TO_BUY = (
    "買値を入れると撤退ラインと利確の価格を出す。命令では"
    " --buy <証券コード>=<買値>、根拠のラインは --line <証券コード>=<価格>"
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
    "アドバイス",
    "25日線からの差",
    "逆指値",
    "参考のサイン",
    "株価",
    "株価の日付",
    "制度信用倍率",
    "トレンド終了のサイン",
    "印",
    "失敗の理由",
)
# レポートに文のまま出す心得。
NOTE_IDS = ("S-408", "S-502", "S-506", "S-604")
SIGNAL_LABEL = "参考のサイン（S-302〜S-407）"
REFERENCE = "財務からの計算"
# 利確・撤退の章の初めに出すルール。
EXIT_IDS = ("S-505", "S-906", "S-907")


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
                *x_run.targets.listProblems(),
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
        p_blank = [None] * (len(SUMMARY_HEADER) - len(p_cells) - 1)
        return (*p_cells, *p_blank, "、".join(x_company.failureReasons))
    p_entry = x_company.entry
    return (
        *p_cells,
        describeQuality(x_company),
        p_entry.result,
        "。".join((p_entry.advice, *p_entry.warnings)),
        formatGap(p_entry.gap),
        formatFigure(p_entry.stops[0][1], figures.PRICE),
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
                f"- 今が買い時か：{x_company.entry.result}",
                *(f"  - {each}" for each in listAdvice(x_company.entry)),
                *(f"- {each}" for each in listMemos(x_company.entry)),
                f"- {SIGNAL_LABEL}：{p_timing.result}",
                f"- {NOT_COUNTED}",
                f"- {ADVICE_NOTE}",
                *p_marks,
            ],
            *p_protect,
            ["## 1. 買う価格と逆指値"],
            *buildEntry(x_run, x_company),
            ["## 2. 需給"],
            buildSupplyLines(x_company),
            buildFindings(p_timing.supply),
            ["## 3. 業績の進捗率"],
            *buildProgress(x_company.earnings),
            ["## 4. テクニカル"],
            [
                f"- {SIGNAL_LABEL}：{p_timing.result}",
                *(f"  - {reason}" for reason in p_timing.reasons),
                "- 「今が買い時か」の結果は変えない",
            ],
            buildFindings(p_timing.entries),
            ["## 5. 利確・撤退の目安"],
            [f"- {ruleId}：{x_run.rules.text(ruleId)}" for ruleId in EXIT_IDS],
            ["### 参考：利確の目安になる価格（S-501）"],
            buildLevels(p_timing),
            ["### 参考：トレンド終了のサイン（S-503）"],
            buildFindings(p_timing.endings),
            ["### 撤退ラインと半分利確（S-505、S-907）"],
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
    p_general, p_total = (
        formatFigure(each, figures.TIMES)
        for each in (p_timing.generalMarginRatio, p_timing.totalMarginRatio)
    )
    p_lines = [
        f"- 制度信用倍率（S-301）：{p_ratio}{p_day}",
        f"- 一般信用倍率（参考）：{p_general}",
        f"- 合算信用倍率（参考）：{p_total}",
    ]
    # 前に取れた値を使っているときは、最後に取れなかったことを知らせる。
    if p_state is not None and p_state.reason and p_timing.marginDate:
        p_lines.append(
            f"- 注意：最後の取得では信用残高が取れなかった（{p_state.reason}）"
        )
    return p_lines


def formatGap(x_figure: figures.Figure) -> str:
    """符号つきの割合。"""
    p_text = formatFigure(x_figure, figures.PERCENT)
    if x_figure.status == figures.HAS_VALUE and x_figure.value > 0:
        return f"+{p_text}"
    return p_text


def listAdvice(x_entry: entry.Entry) -> list[str]:
    return [x_entry.advice, *(f"注意：{each}" for each in x_entry.warnings)]


def listMemos(x_entry: entry.Entry) -> list[str]:
    """登録したメモ。"""
    if x_entry.target is None:
        return []
    return [
        f"{label}：{text}"
        for label, text in (
            ("ファンダ", x_entry.target.fundamental),
            ("テクニカル", x_entry.target.technical),
        )
        if text
    ]


def listPrices(x_entry: entry.Entry) -> list[tuple[str, str]]:
    """(名前, 価格)。現在値と、判定に使う価格の高い順。"""
    p_rows = [(entry.CLOSE_LABEL, formatFigure(x_entry.close, figures.PRICE))]
    if x_entry.target is not None:
        p_rows += [
            (label, judging.formatPrice(getattr(x_entry.target, name)))
            for name, label in reversed(targets.PRICE_FIELDS)
        ]
    return p_rows


def listLines(x_run: "TimingRun", x_entry: entry.Entry) -> list[tuple[str, str]]:
    """25日線、その上限、終値との差。"""
    try:
        p_over = judging.formatPercent(x_run.rules.number("S-901", "over"))
    except rules.Stopped:
        p_over = ""
    return [
        ("25日線", formatFigure(x_entry.middle, figures.PRICE)),
        (f"+{p_over}上限", formatFigure(x_entry.upper, figures.PRICE)),
        ("差", formatGap(x_entry.gap)),
    ]


def listStops(x_entry: entry.Entry) -> list[tuple[str, str]]:
    return [(label, formatFigure(stop, figures.PRICE)) for label, stop in x_entry.stops]


def listCalculated(x_company: "TimedCompany") -> list[tuple[str, str]]:
    """財務から計算した価格。"""
    if x_company.evaluation is None:
        p_reason = "、".join(x_company.judged.failureReasons)
        return [("価格", f"{figures.MISSING}（{p_reason}）")]
    p_valuation = x_company.evaluation.valuation
    return [
        (label, formatFigure(price, figures.VALUE_PER_SHARE))
        for label, price in (
            ("適正", p_valuation.fair),
            ("打診", p_valuation.tentative),
            ("本命", p_valuation.main),
        )
    ]


def buildEntry(x_run: "TimingRun", x_company: "TimedCompany") -> list[list[str]]:
    p_entry = x_company.entry
    p_stops = dict(listStops(p_entry))
    p_calculated = dict(listCalculated(x_company))
    p_prices = dict(listPrices(p_entry))
    p_rows = [
        (label, p_prices.get(label), p_stops.get(label), p_calculated.get(label))
        for label in dict.fromkeys((*p_prices, *p_calculated))
    ]
    return [
        markdown.buildTable(("価格", "判定に使う価格", "逆指値", REFERENCE), p_rows),
        [
            *([f"- 価格の決め方：{p_entry.source}"] if p_entry.source else []),
            *(f"- {label}：{text}" for label, text in listLines(x_run, p_entry)),
            f"- S-408：{x_run.rules.text('S-408')}",
        ],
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
    if x_plan.goal is not None:
        p_goal = formatFigure(x_plan.goal.price, figures.PRICE)
        p_gap = describeGap(x_plan.goal)
        p_lines.append(f"{x_plan.goal.label}：{p_goal}（今の終値との差 {p_gap}）")
    return [*p_lines, *x_plan.messages]


def buildExitBlocks(x_plan: judging.ExitPlan) -> list[list[str]]:
    p_blocks = [[f"- {each}" for each in listExitLines(x_plan)]]
    p_given = x_plan.purchase
    if p_given is None or p_given.price is None:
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
    p_target = x_company.entry.target
    if p_target is not None and x_company.entry.source == entry.AUTOMATIC:
        p_lines.append(f"- 適正・打診・本命価格：{entry.AUTOMATIC}（B-501）")
    elif p_target is not None:
        p_lines.append(
            f"- 適正・打診・本命価格とメモ：{targets.TARGETS_FILE}、"
            f"価格を決めた日 {p_target.day}"
        )
    return [
        *p_lines,
        f"- 数値としきい値：context/{evaluate_rules.PARAMS_FILE}",
        f"- ルールの版：{describeVersions(x_run)}",
    ]


def formatOptionalTime(x_time) -> str:
    return NOTHING if x_time is None else company_report.formatTime(x_time)
