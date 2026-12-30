"""会社ごとの文書（spec §3「結果のフォルダ」）。

受け取った値を文字にするだけで、計算しない。
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from assethub.data import disclosure_store
from assethub.evaluate import figures, markdown
from assethub.evaluate.company_report import formatCell, formatTime, formatVersions
from assethub.evaluate.rules import UNDECIDED as UNDECIDED_VALUE
from assethub.evaluate.rules import RuleValues
from assethub.timing import earnings, guides
from assethub.timing.conditions import DATE, MET, NOT_MET, NUMBER, Finding, Value
from assethub.timing.conditions import DAYS as DAY_COUNT
from assethub.timing.rules import RULES_FILE, describeProblem, getItemName

if TYPE_CHECKING:
    from assethub.timing.service import TimedCompany, TimingRun

NOTHING = "なし"
STALE = "株価が古い"
NO_FORECAST = "予想なし"
SCOPE_NOTE = (
    "この区分は会社の質と価格を見ていない（`evaluate` と `judge` の結果で見る）"
)
UNIT_NOTE = "買値は、判定日の株の単位（株式分割の後なら、分割後の値段）として扱う"
# 株価と指標の価格は、小数第1位まで出す。
PRICE_PLACES = 1


def buildCompanyReport(x_run: "TimingRun", x_company: "TimedCompany") -> str:
    p_blocks = [
        *buildHeading(x_company),
        ["## 1. 条件の一覧"],
        buildConditions(x_run, x_company),
        *buildPriceGuide(x_run, x_company),
        *buildTargets(x_run, x_company),
        *buildExit(x_run, x_company),
        *buildQuarters(x_company),
        *buildForecasts(x_company),
        *buildAppendix(x_run, x_company),
    ]
    return markdown.joinBlocks(p_blocks)


# 値の文字


def formatPrice(x_price) -> str:
    return f"{roundTo(x_price, PRICE_PLACES)}円"


def roundTo(x_number, x_places: int) -> str:
    """四捨五入して、3桁ごとに区切る。"""
    with figures.exactContext():
        p_step = Decimal(1).scaleb(-x_places)
        p_rounded = x_number.quantize(p_step, rounding=ROUND_HALF_UP)
    # 丸めて0になった負の値は「-0」にしない。
    return f"{p_rounded if p_rounded else p_rounded.copy_abs():,f}"


def formatRatio(x_ratio, x_isSigned: bool = False) -> str:
    p_figure = figures.Figure(x_ratio, figures.HAS_VALUE)
    p_text = markdown.formatFigure(p_figure, figures.PERCENT)
    return f"+{p_text}" if x_isSigned and x_ratio > 0 else p_text


def formatValue(x_value: Value) -> str:
    p_value = x_value.value
    if x_value.unit == DATE:
        return p_value.isoformat()
    if x_value.unit == DAY_COUNT:
        return f"{p_value}日"
    if x_value.unit == NUMBER:
        return roundTo(p_value, PRICE_PLACES)
    if x_value.unit == figures.PRICE:
        return formatPrice(p_value)
    return markdown.formatFigure(
        figures.Figure(p_value, figures.HAS_VALUE), x_value.unit
    )


def formatValues(x_finding: Finding) -> str | None:
    p_texts = [f"{each.name} {formatValue(each)}" for each in x_finding.values]
    return "、".join(p_texts) or None


def describeStatus(x_finding: Finding) -> str:
    """状態に、理由をかっこで添える。"""
    p_reason = x_finding.reason
    if p_reason is None:
        return x_finding.status
    # 「ルールを読み取れない（…）」の理由は、状態の文字から始まる。
    if p_reason.startswith(x_finding.status):
        return p_reason
    return f"{x_finding.status}（{p_reason}）"


def describeText(x_run: "TimingRun", x_ruleId: str) -> str:
    """ルールの文。"""
    p_text = x_run.rules.getText(x_ruleId)
    return describeProblem(RULES_FILE, x_ruleId) if p_text is None else p_text


# 見出し


def buildHeading(x_company: "TimedCompany") -> list[list[str]]:
    p_company = x_company.company
    p_series = x_company.series
    p_close = formatPrice(p_series.close)
    p_lines = [f"- 判定日：{p_series.judgeDate.isoformat()}（終値 {p_close}）"]
    if x_company.isStale is None:
        p_lines.append("- 株価が古いかどうかを確かめられない（stale_price の値がない）")
    elif x_company.isStale:
        p_command = f"`python -m assethub data fetch {p_company.code}` で取り込む"
        p_lines.append(f"- {STALE}（{p_command}）")
    p_verdict = x_company.verdict
    p_reasons = "、".join(
        f"{each.ruleId}（{each.label}）" for each in p_verdict.reasons
    )
    return [
        [f"# {p_company.name}（{p_company.code}）の買い時の判定"],
        [
            *p_lines,
            f"- 買い時の区分：**{p_verdict.kind}**（{p_verdict.note}）",
            f"- 理由：{p_reasons}",
            f"- {SCOPE_NOTE}",
        ],
    ]


# 1. 条件の一覧


def listConditions(x_company: "TimedCompany") -> tuple[Finding, ...]:
    p_conditions = x_company.conditions
    return (
        *p_conditions.supply,
        p_conditions.crash,
        *p_conditions.avoid,
        *p_conditions.entry,
    )


def buildConditions(x_run: "TimingRun", x_company: "TimedCompany") -> list[str]:
    return markdown.buildTable(
        ("番号", "条件", "状態", "使った値", "ルールの文"),
        [
            (
                each.ruleId,
                each.label,
                describeStatus(each),
                formatValues(each),
                describeText(x_run, each.ruleId),
            )
            for each in listConditions(x_company)
        ],
    )


# 2. 買い方の目安


def buildPriceGuide(x_run: "TimingRun", x_company: "TimedCompany") -> list[list[str]]:
    p_guide = x_company.priceGuide
    p_blocks = [["## 2. 買い方の目安"]]
    if p_guide.prices:
        p_rows = [
            (each.label, formatCell(each.figure, figures.VALUE_PER_SHARE), each.ruleId)
            for each in p_guide.prices
        ]
        p_blocks.append(markdown.buildTable(("目安", "価格", "番号"), p_rows))
    p_zone = (
        f"出せない（{p_guide.zoneReason}）"
        if p_guide.zone is None
        else f"{p_guide.zone}（{p_guide.zoneRule}）"
    )
    p_blocks.append(
        [
            f"- 今の終値の価格の区分：{p_zone}",
            "- 打診買い価格で一部を買い、本命価格で本格的に買う",
            f"- {guides.describeRule('S-408', x_run.rules)}",
        ]
    )
    return p_blocks


# 3. 利確の目安


def buildTargets(x_run: "TimingRun", x_company: "TimedCompany") -> list[list[str]]:
    p_rows = []
    for target in x_company.targets:
        if target.price is None:
            p_rows.append((target.label, target.reason, None, None, target.ruleId))
            continue
        p_rows.append(
            (
                target.label,
                formatPrice(target.price),
                formatRatio(target.gap, True),
                "すでに超えている" if target.isPassed else None,
                target.ruleId,
            )
        )
    return [
        ["## 3. 利確の目安"],
        markdown.buildTable(("目安", "価格", "今の終値との差", "印", "番号"), p_rows),
        [
            "- 一度に全部を売らず、分けて売る",
            f"- {guides.describeRule(guides.TARGET_RULE, x_run.rules)}",
        ],
    ]


# 4. 撤退の目安


def buildExit(x_run: "TimingRun", x_company: "TimedCompany") -> list[list[str]]:
    p_signs = [
        (each.ruleId, each.label, describeSign(each), formatValues(each))
        for each in x_company.conditions.exit
    ]
    p_blocks = [
        ["## 4. 撤退の目安"],
        ["### トレンド終了のサイン"],
        markdown.buildTable(("番号", "サイン", "状態", "使った値"), p_signs),
        [f"- {guides.describeRule('S-503', x_run.rules)}"],
        ["### 撤退ライン"],
    ]
    p_position = describePosition(x_company.position)
    if p_position:
        p_blocks.append([f"- 指定した値：{p_position}", f"- {UNIT_NOTE}"])
    p_guide = x_company.exitGuide
    if p_guide.lines:
        p_rows = [
            (
                line.label,
                formatPrice(line.price),
                "下回っている" if line.isBelow else "下回っていない",
                line.ruleId,
            )
            for line in p_guide.lines
        ]
        p_header = ("ライン", "価格", "判定日の終値", "番号")
        p_blocks.append(markdown.buildTable(p_header, p_rows))
        p_blocks.append([f"- {guides.describeRule(guides.LOSS_RULE, x_run.rules)}"])
    if p_guide.messages:
        p_blocks.append([f"- {message}" for message in p_guide.messages])
    return p_blocks


def describeSign(x_finding: Finding) -> str:
    if x_finding.status == MET:
        p_date = next(each.value for each in x_finding.values if each.unit == DATE)
        return f"出ている（{p_date.isoformat()}）"
    return "出ていない" if x_finding.status == NOT_MET else describeStatus(x_finding)


def describePosition(x_position: guides.Position) -> str:
    """指定した値。書かれた桁のまま出す。"""
    p_texts = []
    if x_position.buyPrice is not None:
        p_texts.append(f"買値 {x_position.buyPrice:,f}円")
    if x_position.term is not None:
        p_texts.append(x_position.term)
    if x_position.linePrice is not None:
        p_texts.append(f"根拠のライン {x_position.linePrice:,f}円")
    return "、".join(p_texts)


# 5. 四半期の業績


def buildQuarters(x_company: "TimedCompany") -> list[list[str]]:
    p_blocks = [["## 5. 四半期の業績"]]
    if not x_company.quarters:
        p_reason = describeFetchState(x_company, disclosure_store.STATEMENT)
        return [*p_blocks, [f"保存した決算の公表がない{p_reason}"]]
    for index, (label, *_) in enumerate(earnings.ITEMS):
        p_rows = [
            (
                quarter.label,
                describeDate(quarter.discDate),
                formatCell(quarter.items[index].threeMonths, figures.YEN),
                formatCell(quarter.items[index].cumulative, figures.YEN),
                formatCell(
                    quarter.items[index].difference,
                    figures.YEN,
                    markdown.formatDifference,
                ),
            )
            for quarter in x_company.quarters
        ]
        p_header = ("四半期", "公表日", "3か月分", "累計", "前の年の同じ四半期との差")
        p_blocks += [[f"### {label}"], markdown.buildTable(p_header, p_rows)]
    return p_blocks


def describeFetchState(x_company: "TimedCompany", x_kind: str) -> str:
    """契約外で取れなかったときだけ、そのことを添える。"""
    p_state = x_company.fetchStates.get(x_kind)
    if p_state is None or p_state.state != disclosure_store.OUT_OF_PLAN:
        return ""
    return f"（{disclosure_store.OUT_OF_PLAN}）"


def describeDate(x_date: date | None) -> str | None:
    return x_date and x_date.isoformat()


# 6. 会社の予想の履歴


def buildForecasts(x_company: "TimedCompany") -> list[list[str]]:
    p_blocks = [["## 6. 会社の予想の履歴"]]
    if not x_company.forecasts:
        p_reason = describeFetchState(x_company, disclosure_store.STATEMENT)
        return [*p_blocks, [f"{NO_FORECAST}{p_reason}"]]
    p_header = ("公表日", "公表の種類", *(label for label, *_ in earnings.ITEMS))
    for year in x_company.forecasts:
        p_rows = [
            (
                entry.discDate.isoformat(),
                entry.kind,
                *(describeForecast(item) for item in entry.items),
            )
            for entry in year.entries
        ]
        p_blocks += [[f"### {year.label}"], markdown.buildTable(p_header, p_rows)]
    return p_blocks


def describeForecast(x_item: earnings.ForecastItem) -> str:
    """変わった項目は、前と後と差を出す。"""

    def format(x_value, x_format=markdown.formatFigure):
        if x_value is None:
            return NO_FORECAST
        return x_format(figures.Figure(x_value, figures.HAS_VALUE), figures.YEN)

    if not x_item.isChanged:
        return format(x_item.value)
    if x_item.value is None:
        return f"{NO_FORECAST}に変わった（前は {format(x_item.before)}）"
    p_text = f"{format(x_item.before)} → {format(x_item.value)}"
    if x_item.difference is None:
        return p_text
    return f"{p_text}（{format(x_item.difference, markdown.formatDifference)}）"


# 付記


def buildAppendix(x_run: "TimingRun", x_company: "TimedCompany") -> list[list[str]]:
    p_days = x_company.series.days
    p_span = f"{p_days[0].date.isoformat()}〜{p_days[-1].date.isoformat()}"
    p_time = formatTime(x_company.pricedAt)
    p_lines = [
        f"- 使った株価の期間：{p_span}（{len(p_days)}営業日）",
        f"- 株価の取得元：{x_company.priceSource}（取得日時 {p_time}）",
    ]
    for kind, label in (
        (disclosure_store.STATEMENT, "決算と予想"),
        (disclosure_store.MARGIN, "信用残高"),
    ):
        p_state = x_company.fetchStates.get(kind)
        p_text = (
            "まだ取り込んでいない"
            if p_state is None
            else f"J-Quants（{p_state.state}、{formatTime(p_state.fetchedAt)}）"
        )
        p_lines.append(f"- {label}の取得元：{p_text}")
    p_dates = [
        formatValue(value)
        for finding in x_company.conditions.supply
        for value in finding.values
        if value.name == "信用残高の時点"
    ]
    p_lines += [
        f"- 使った信用残高の時点：{'、'.join(p_dates) or NOTHING}",
        f"- ルールの版：{formatVersions(x_run.rules.versions)}",
    ]
    return [
        ["## 付記"],
        p_lines,
        ["### 判定日の指標の値"],
        markdown.buildTable(
            ("指標", "値", "計算を始めた日"), listIndicators(x_run, x_company)
        ),
        ["### データ不足の一覧"],
        listLacks(x_company) or [NOTHING],
    ]


def listIndicators(x_run: "TimingRun", x_company: "TimedCompany") -> list[tuple]:
    p_judge = len(x_company.series.days) - 1
    p_rows = []
    for plainName, name, key, field, format in INDICATOR_ROWS:
        p_entry = x_run.rules.get(key)
        if not isinstance(p_entry, RuleValues):
            p_reason = (
                f"{getItemName(key)} の{UNDECIDED_VALUE}"
                if p_entry == UNDECIDED_VALUE
                else describeProblem(p_entry.file, p_entry.rule_id)
            )
            p_rows.append((plainName, p_reason, None))
            continue
        p_column = getattr(x_company.indicators, field)
        p_value = p_column.values[p_judge]
        p_text = (
            f"{figures.MISSING}（{p_column.explain(p_judge)}）"
            if p_value is None
            else format(p_value)
        )
        p_start = describeDate(p_column.startDate) if field in CARRIED_FIELDS else None
        p_rows.append((name.format(*p_entry.values.values()), p_text, p_start))
    return p_rows


def formatNumber(x_number) -> str:
    return roundTo(x_number, PRICE_PLACES)


# (設定を使えないときの名前, 名前。{} に設定の数を入れる, 数値のルールの項目, 指標の名前, 書き方)。
INDICATOR_ROWS = (
    ("短期線", "{0}日線", "moving_average", "short", formatPrice),
    ("中期線", "{1}日線", "moving_average", "middle", formatPrice),
    ("長期線", "{2}日線", "moving_average", "long", formatPrice),
    (
        "ボリンジャーバンドの中央線",
        "ボリンジャーバンドの中央線（{0}日）",
        "bollinger",
        "center",
        formatPrice,
    ),
    (
        "ボリンジャーバンドの σ",
        "ボリンジャーバンドの σ（{0}日）",
        "bollinger",
        "sigma",
        formatPrice,
    ),
    ("RSI", "RSI（{0}日）", "rsi", "rsi", formatNumber),
    ("MACD", "MACD（{0}・{1}日）", "macd", "macd", formatPrice),
    ("MACD のシグナル", "MACD のシグナル（{2}日）", "macd", "signal", formatPrice),
    ("雲の上限", "雲の上限（{0}・{1}・{2}日）", "ichimoku", "cloudTop", formatPrice),
    ("雲の下限", "雲の下限（{0}・{1}・{2}日）", "ichimoku", "cloudBottom", formatPrice),
    ("パラボリック", "パラボリック", "parabolic", "sar", formatPrice),
)
# 前の日の値を引き継ぐので、計算を始める日で値が少し変わる指標。
CARRIED_FIELDS = {"rsi", "macd", "signal", "sar"}


def listLacks(x_company: "TimedCompany") -> list[str]:
    """確かめられなかった条件、サイン、目安。"""
    p_findings = (*listConditions(x_company), *x_company.conditions.exit)
    return [
        *(
            f"- {each.ruleId}（{each.label}）：{describeStatus(each)}"
            for each in p_findings
            if not each.isKnown
        ),
        *(
            f"- {each.ruleId}（{each.label}）：{each.reason}"
            for each in x_company.targets
            if each.price is None
        ),
    ]
