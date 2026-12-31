"""「今が買い時か」の判定と、利確・撤退の目安（006-SPEC-07〜12）。

会社の質と価格の区分は使わず、変えもしない。
入口は judgeTiming。1つの判定に要る値がなければ、その判定だけを止める。
"""

import calendar
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from functools import cached_property

from assethub.evaluate import figures, markdown
from assethub.integrations import jquants
from assethub.timing import saved, technical
from assethub.timing.rules import Stopped, TimingRules

MET = "該当"
NOT_MET = "該当しない"
OUT_OF_PLAN = "データ不足（契約外）"
NO_NOTICE_SOURCE = "貸株注意喚起は取得元がない。自分で確かめる"
NOT_FETCHED = "まだ取得していない（timing fetch を実行する）"
NO_RANGE = "高値と安値が保存されていない（timing fetch を実行する）"

# 「今が買い時か」の結果。
SKIP = "見送り"
WAIT = "待つ"
BUY_SIGN = "買いのサインあり"
WATCH = "様子見（買いのサインなし）"
UNDETERMINABLE = "判定できない"

# 見送りのサイン。1つでも出ていれば買わない。
SKIP_IDS = ("S-402", "S-403", "S-404", "S-405")
BUY_IDS = ("S-302", "S-406", "S-407")

# 日数を読めないときの、線の名前。
LINE_NAMES = {
    "short_days": "短い移動平均線",
    "middle_days": "中くらいの移動平均線",
    "long_days": "長期線",
}

SHORT_TERM = "短期"
LONG_TERM = "長期"


@dataclass(frozen=True)
class Finding:
    """1つの判定。basis は状態の根拠。"""

    ruleId: str
    label: str
    status: str
    basis: str


@dataclass(frozen=True)
class Level:
    """利確の目安になる価格の1つ。"""

    label: str
    price: figures.Figure
    # 株価より上か。値がなければ None。
    isAbove: bool | None


@dataclass(frozen=True)
class Purchase:
    """実行するときに指定した買値。保存しない。"""

    price: Decimal
    term: str


@dataclass(frozen=True)
class ExitPlan:
    """撤退ライン。"""

    # 買値の指定。なければ None。
    purchase: Purchase | None
    # 買値から計算したライン。
    line: figures.Figure
    # 根拠にしたラインの候補。(名前, 値, 終値がもう下にあるか)。
    bases: tuple[tuple[str, figures.Figure, bool], ...]
    # 指定と今の状態から言えること。
    advice: str | None


@dataclass(frozen=True)
class Timing:
    """1社の「今が買い時か」と、利確・撤退の目安。"""

    result: str
    reasons: tuple[str, ...]
    supply: tuple[Finding, ...]
    entries: tuple[Finding, ...]
    endings: tuple[Finding, ...]
    levels: tuple[Level, ...]
    exitPlan: ExitPlan
    marginRatio: figures.Figure
    marginDate: date | None
    # 株価の最後の日。保存がなければ None。
    priceDate: date | None
    close: figures.Figure
    # 年の後半の注意書き。後半でなければ None。
    protectNote: str | None


class Chart:
    """1社の株価から、使うときに指標を計算する。足りなければ Stopped。"""

    def __init__(self, x_bars: tuple[saved.Bar, ...], x_rules: TimingRules) -> None:
        self.bars = x_bars
        self.rules = x_rules
        self.closes = [bar.close for bar in x_bars]
        self.last = len(x_bars) - 1

    def average(self, x_field: str) -> list[Decimal | None]:
        """5日線、25日線、200日線。最後の日の値がある。"""
        p_days = self.rules.period(x_field)
        self.checkDays(p_days)
        if x_field not in self.averages:
            self.averages[x_field] = technical.movingAverage(self.closes, p_days)
        return self.averages[x_field]

    def lineName(self, x_field: str) -> str:
        """「25日線」の形。日数を読めなければ、日数のない名前。"""
        try:
            return f"{self.rules.period(x_field)}日線"
        except Stopped:
            return LINE_NAMES[x_field]

    @cached_property
    def averages(self) -> dict:
        return {}

    @cached_property
    def deviations(self) -> list[Decimal | None]:
        p_days = self.rules.period("middle_days")
        self.checkDays(p_days)
        return technical.deviation(self.closes, p_days)

    @cached_property
    def strengths(self) -> list[Decimal | None]:
        p_days = self.rules.period("rsi_days")
        self.checkDays(p_days + 1)
        return technical.relativeStrength(self.closes, p_days)

    @cached_property
    def trends(self) -> tuple[list, list]:
        """(MACD, シグナル)。"""
        p_short = self.rules.period("macd_short_days")
        p_long = self.rules.period("macd_long_days")
        p_signal = self.rules.period("macd_signal_days")
        self.checkDays(max(p_short, p_long) + p_signal)
        return technical.trendSignal(self.closes, p_short, p_long, p_signal)

    @cached_property
    def ranges(self) -> tuple[list[Decimal], list[Decimal]]:
        """高値と安値が続けてそろっている、最後の期間の (高値, 安値)。"""
        p_found = []
        for bar in reversed(self.bars):
            if bar.high is None or bar.low is None:
                break
            p_found.append(bar)
        if not p_found:
            raise Stopped(figures.MISSING, NO_RANGE)
        p_found.reverse()
        return [bar.high for bar in p_found], [bar.low for bar in p_found]

    def checkDays(self, x_days: int) -> None:
        if len(self.bars) < x_days:
            raise Stopped(
                figures.MISSING,
                f"株価が{len(self.bars)}日分しかない（要る日数：{x_days}）",
            )

    def latest(self, x_values: list) -> Decimal:
        return x_values[self.last]

    def isRecent(self, x_index: int) -> bool:
        """直近の signal_days 営業日の中か。"""
        return self.last - x_index < self.rules.period("signal_days")

    def dayText(self, x_index: int) -> str:
        return self.bars[x_index].day.isoformat()

    def touchBand(self, x_index: int, x_isUpper: bool) -> bool:
        """その日の高値（安値）か終値が、±σのバンドに触れたか。"""
        p_middle = self.average("middle_days")[x_index]
        p_width = self.deviations[x_index]
        # 値動きのない日は、バンドに沿っているとはみなさない。
        if p_middle is None or not p_width:
            return False
        p_sigma = self.rules.number("S-402", "sigma")
        p_bar = self.bars[x_index]
        if x_isUpper:
            return (p_bar.high or p_bar.close) >= p_middle + p_width * p_sigma
        return (p_bar.low or p_bar.close) <= p_middle - p_width * p_sigma

    def isBandWalk(self, x_index: int, x_isUpper: bool) -> bool:
        """その日までの within_days 日のうち、touch_days 日以上触れたか。"""
        p_within = self.rules.number("S-402", "within_days")
        p_days = range(max(0, x_index - p_within + 1), x_index + 1)
        p_count = sum(self.touchBand(index, x_isUpper) for index in p_days)
        return p_count >= self.rules.number("S-402", "touch_days")

    def findRecentWalk(self, x_isUpper: bool) -> int | None:
        """直近のバンドウォークの、最後にバンドに触れた日。"""
        for index in range(self.last, -1, -1):
            if not self.isRecent(index):
                return None
            if self.touchBand(index, x_isUpper) and self.isBandWalk(index, x_isUpper):
                return index
        return None


def judgeTiming(
    x_data: saved.TimingData,
    x_rules: TimingRules,
    x_today: date,
    x_purchase: Purchase | None,
) -> Timing:
    with figures.exactContext():
        p_chart = Chart(x_data.bars, x_rules)
        p_margin, p_marginDate = calculateMarginRatio(x_data)
        p_supply = judgeSupply(x_data, x_rules, x_today, p_margin)
        p_entries = (
            judge("S-401", "急落から3日待つ", lambda: judgePlunge(p_chart)),
            judge("S-402", "−2σに沿った下落", lambda: judgeWalk(p_chart)),
            judge(
                "S-403",
                "5日線と長期線のデッドクロス",
                lambda: judgeDeadCross(p_chart, "long_days"),
            ),
            judge(
                "S-404",
                "RSI のダイバージェンスの後の下値ライン割れ",
                lambda: judgeDivergence(p_chart),
            ),
            judge(
                "S-405",
                "25日線割れと、5日・25日線のデッドクロス",
                lambda: judgeMiddleBreak(p_chart),
            ),
            judge(
                "S-406",
                "バンドウォーク終了の4工程",
                lambda: judgeRecovery(p_chart),
            ),
            judge("S-407", "強い買いサイン", lambda: judgeStrongSign(p_chart)),
        )
        p_result, p_reasons = decideResult((p_supply[0], *p_entries))
        p_endings = (
            judge(
                "S-503",
                "RSI のダイバージェンスの後の下値ライン割れ",
                lambda: judgeDivergence(p_chart),
            ),
            judge(
                "S-503",
                "25日線割れと、5日・25日線のデッドクロス",
                lambda: judgeMiddleBreak(p_chart),
            ),
            judge(
                "S-503",
                "上方向のバンドウォークの終了",
                lambda: judgeWalkEnd(p_chart),
            ),
        )
        p_close = calculate(lambda: getClose(p_chart))
        return Timing(
            result=p_result,
            reasons=p_reasons,
            supply=p_supply,
            entries=p_entries,
            endings=p_endings,
            levels=buildLevels(p_chart),
            exitPlan=buildExitPlan(p_chart, x_rules, x_purchase, p_endings),
            marginRatio=p_margin,
            marginDate=p_marginDate,
            priceDate=x_data.bars[-1].day if x_data.bars else None,
            close=p_close,
            protectNote=buildProtectNote(x_rules, x_today),
        )


def judge(
    x_ruleId: str, x_label: str, x_function: Callable[[], tuple[bool, str]]
) -> Finding:
    """x_function は (該当するか, 根拠) を返す。"""
    try:
        p_isMet, p_basis = x_function()
    except Stopped as p_err:
        return Finding(x_ruleId, x_label, p_err.status, p_err.reason)
    return Finding(x_ruleId, x_label, MET if p_isMet else NOT_MET, p_basis)


def calculate(x_function: Callable[[], Decimal]) -> figures.Figure:
    try:
        return figures.Figure(x_function(), figures.HAS_VALUE)
    except Stopped as p_err:
        return figures.Figure(None, p_err.status, p_err.reason)


def decideResult(x_findings: tuple[Finding, ...]) -> tuple[str, tuple[str, ...]]:
    """(今が買い時か, 理由)。見送り、待つ、買いのサインの順に決める。"""

    def pick(x_ids, x_isMatch):
        return tuple(
            f"{each.ruleId} {each.label}：{each.status}（{each.basis}）"
            for each in x_findings
            if each.ruleId in x_ids and x_isMatch(each.status)
        )

    p_skips = pick(SKIP_IDS, lambda x_status: x_status == MET)
    if p_skips:
        return SKIP, p_skips
    p_waits = pick(("S-401",), lambda x_status: x_status == MET)
    if p_waits:
        return WAIT, p_waits
    # 見送りのサインを全部確かめられなければ、買ってよいとは言わない。
    p_unknown = pick(
        ("S-401", *SKIP_IDS), lambda x_status: x_status not in (MET, NOT_MET)
    )
    if p_unknown:
        return UNDETERMINABLE, p_unknown
    p_signs = pick(BUY_IDS, lambda x_status: x_status == MET)
    if p_signs:
        return BUY_SIGN, p_signs
    return WATCH, ("見送りのサインも、買いのサインも出ていない",)


# 需給


def calculateMarginRatio(
    x_data: saved.TimingData,
) -> tuple[figures.Figure, date | None]:
    """(制度信用倍率, 申込日)。買い残÷売り残。"""
    p_state = x_data.states.get(saved.MARGINS)
    if not x_data.margins:
        if p_state is None:
            return figures.Figure(None, figures.MISSING, NOT_FETCHED), None
        if p_state.reason == jquants.OUT_OF_PLAN_REASON:
            return figures.Figure(None, OUT_OF_PLAN, p_state.reason), None
        p_reason = p_state.reason or "信用残高の行がない"
        return figures.Figure(None, figures.MISSING, p_reason), None
    p_row = x_data.margins[-1]
    if p_row.std_long is None or p_row.std_short is None:
        p_ratio = figures.Figure(None, figures.MISSING, "残高の値が空")
    elif p_row.std_short == 0:
        p_ratio = figures.Figure(None, figures.UNCOMPUTABLE, "制度信用の売り残が0")
    else:
        p_value = p_row.std_long / p_row.std_short
        p_ratio = figures.Figure(p_value, figures.HAS_VALUE)
    return p_ratio, p_row.margin_date


def judgeSupply(x_data, x_rules, x_today, x_ratio) -> tuple[Finding, ...]:
    """狙い目（S-302）の全体と、3つの条件。"""

    def judgeRatio():
        if x_ratio.status != figures.HAS_VALUE:
            raise Stopped(x_ratio.status, x_ratio.reason)
        p_line = x_rules.number("S-302", "margin_ratio_below")
        return (
            x_ratio.value < p_line,
            f"制度信用倍率 {formatTimes(x_ratio.value)}、線 {formatTimes(p_line)}未満",
        )

    def judgeElapsed():
        p_bar = findHigh(x_data.bars, x_rules)
        p_months = x_rules.number("S-302", "months_after_high")
        p_day = addMonths(p_bar.day, p_months)
        return x_today >= p_day, f"高値は{p_bar.day}。{p_months}か月後は{p_day}"

    p_conditions = (
        judge("S-302", "制度信用倍率が線より低い", judgeRatio),
        judge("S-302", "高値から半年が経過", judgeElapsed),
        Finding("S-302", "貸株注意喚起が出ている", figures.MISSING, NO_NOTICE_SOURCE),
    )
    p_unmet = [each for each in p_conditions if each.status == NOT_MET]
    p_unknown = [each for each in p_conditions if each.status not in (MET, NOT_MET)]
    if p_unmet:
        p_status = NOT_MET
        p_basis = f"満たさない条件：{'、'.join(each.label for each in p_unmet)}"
    elif p_unknown:
        p_status = figures.MISSING
        p_basis = "確かめられない条件：" + "、".join(each.label for each in p_unknown)
    else:
        p_status = MET
        p_basis = "3つの条件を全部満たす"
    return (Finding("S-302", "狙い目", p_status, p_basis), *p_conditions)


def findHigh(x_bars, x_rules) -> saved.Bar:
    """直近の high_months か月で、最も高い日。高値がない日は終値で比べる。"""
    p_months = x_rules.period("high_months")
    if not x_bars:
        raise Stopped(figures.MISSING, "株価が保存されていない")
    p_start = addMonths(x_bars[-1].day, -p_months)
    if x_bars[0].day > p_start:
        raise Stopped(figures.MISSING, f"株価が{p_months}か月分ない")
    p_recent = [bar for bar in x_bars if bar.day >= p_start]
    # 同じ高さなら新しい日。
    return max(p_recent, key=lambda x_bar: (x_bar.high or x_bar.close, x_bar.day))


def describeRepayment(x_data, x_rules) -> figures.Figure:
    """高値の月と、信用の返済期限、仕込みの目安の期間（S-303）。"""
    try:
        p_bar = findHigh(x_data.bars, x_rules)
        p_limit = addMonths(p_bar.day, x_rules.number("S-303", "repay_months"))
        p_from = p_limit - timedelta(weeks=x_rules.number("S-303", "weeks_from"))
        p_to = p_limit - timedelta(weeks=x_rules.number("S-303", "weeks_to"))
    except Stopped as p_err:
        return figures.Figure(None, p_err.status, p_err.reason)
    return figures.Figure(
        f"{p_bar.day.month}月高値（{p_bar.day}）。返済期限の目安は{p_limit}、"
        f"仕込みの目安は{p_from}〜{p_to}",
        figures.HAS_VALUE,
    )


def addMonths(x_day: date, x_months: int) -> date:
    """x_months か月後の同じ日。その日がない月は月末。"""
    p_index = x_day.year * 12 + x_day.month - 1 + x_months
    p_year, p_month = p_index // 12, p_index % 12 + 1
    p_last = calendar.monthrange(p_year, p_month)[1]
    return date(p_year, p_month, min(x_day.day, p_last))


# エントリー


def getClose(x_chart: Chart) -> Decimal:
    x_chart.checkDays(1)
    return x_chart.closes[-1]


def judgePlunge(x_chart: Chart) -> tuple[bool, str]:
    """window_days 日の間に drop 以上下げた日から、wait_days 営業日の間。"""
    p_drop = x_chart.rules.number("S-401", "drop")
    p_window = x_chart.rules.number("S-401", "window_days")
    p_wait = x_chart.rules.number("S-401", "wait_days")
    x_chart.checkDays(p_window + p_wait + 2)

    def isPlunge(x_index):
        p_before = x_chart.closes[max(0, x_index - p_window) : x_index]
        return bool(p_before) and (
            x_chart.closes[x_index] <= max(p_before) * (1 - p_drop)
        )

    p_text = f"{p_window}日で{formatPercent(p_drop)}以上の下げ"
    for index in range(x_chart.last, 0, -1):
        # 急落が続いた日は、最初の日から数える。
        if isPlunge(index) and not isPlunge(index - 1):
            p_elapsed = x_chart.last - index
            return p_elapsed <= p_wait, (
                f"{p_text}が{x_chart.dayText(index)}にあり、{p_elapsed}営業日たった"
            )
    return False, f"{p_text}はない"


def judgeWalk(x_chart: Chart) -> tuple[bool, str]:
    p_sigma = x_chart.rules.number("S-402", "sigma")
    p_within = x_chart.rules.number("S-402", "within_days")
    x_chart.checkDays(x_chart.rules.period("middle_days") + p_within)
    p_count = sum(
        x_chart.touchBand(index, x_isUpper=False)
        for index in range(x_chart.last - p_within + 1, x_chart.last + 1)
    )
    return (
        x_chart.isBandWalk(x_chart.last, x_isUpper=False),
        f"直近{p_within}日のうち{p_count}日が−{p_sigma}σに触れた",
    )


def judgeDeadCross(x_chart: Chart, x_field: str) -> tuple[bool, str]:
    """5日線が下にあり、直近の signal_days 営業日の中で下へ抜けた。"""
    p_short = x_chart.average("short_days")
    p_other = x_chart.average(x_field)
    p_name = x_chart.lineName(x_field)
    p_shortName = x_chart.lineName("short_days")
    if x_chart.latest(p_short) >= x_chart.latest(p_other):
        return False, f"{p_shortName}が{p_name}以上"
    p_crosses = technical.findCross(p_short, p_other, x_isUp=False)
    if p_crosses and x_chart.isRecent(p_crosses[-1]):
        return True, (
            f"{x_chart.dayText(p_crosses[-1])}に{p_shortName}が{p_name}を下へ抜けた"
        )
    return False, (f"{p_shortName}は{p_name}より下。直近の期間に抜けた日はない")


def judgeDivergence(x_chart: Chart) -> tuple[bool, str]:
    """ダイバージェンスの後に、RSI の下値ラインを割った。"""
    p_days = x_chart.rules.period("pivot_days")
    p_within = x_chart.rules.number("S-404", "within_days")
    p_strengths = x_chart.strengths
    x_chart.checkDays(p_within + x_chart.rules.period("rsi_days"))
    p_tops = technical.findDivergences(x_chart.closes, p_strengths, p_days, p_within)
    for each in reversed(
        technical.findLineBreaks(p_strengths, p_days, x_isUpper=False)
    ):
        if not x_chart.isRecent(each.index):
            break
        # 山は、後ろの日数がそろって初めて分かる。
        p_before = [
            top for top in p_tops if top + p_days <= each.index <= top + p_within
        ]
        if p_before:
            return True, (
                f"{x_chart.dayText(p_before[-1])}の山でダイバージェンス、"
                f"{x_chart.dayText(each.index)}に下値ラインを割った"
            )
    if p_tops and x_chart.isRecent(p_tops[-1]):
        p_text = f"{x_chart.dayText(p_tops[-1])}の山でダイバージェンス"
        return False, f"{p_text}。下値ラインは割っていない"
    return False, "直近の期間に、組になるサインはない"


def judgeMiddleBreak(x_chart: Chart) -> tuple[bool, str]:
    p_middle = x_chart.latest(x_chart.average("middle_days"))
    p_isCrossed, p_basis = judgeDeadCross(x_chart, "middle_days")
    p_name = x_chart.lineName("middle_days")
    if x_chart.closes[-1] >= p_middle:
        return False, f"終値が{p_name}以上。{p_basis}"
    return p_isCrossed, f"終値が{p_name}を下回る。{p_basis}"


def judgeRecovery(x_chart: Chart) -> tuple[bool, str]:
    """下方向のバンドウォークの後の4工程が、全部終わったか。"""
    p_calm = x_chart.rules.number("S-406", "calm_days")
    x_chart.checkDays(
        x_chart.rules.period("middle_days") + x_chart.rules.period("signal_days")
    )
    p_walk = x_chart.findRecentWalk(x_isUpper=False)
    if p_walk is None:
        return False, "直近の期間に、下方向のバンドウォークはない"
    p_highs, p_lows = x_chart.ranges
    p_sar = technical.parabolic(
        p_highs,
        p_lows,
        x_chart.rules.period("sar_step"),
        x_chart.rules.period("sar_max"),
    )[-1]
    if p_sar is None:
        raise Stopped(figures.MISSING, NO_RANGE)
    p_macd, p_signal = x_chart.trends
    p_golden = technical.findCross(p_macd, p_signal, x_isUp=True)
    p_isAbove = x_chart.latest(p_macd) > x_chart.latest(p_signal)
    p_middle = x_chart.latest(x_chart.average("middle_days"))
    p_steps = (
        ("日柄調整", x_chart.last - p_walk >= p_calm),
        ("パラボリックの転換", p_sar[1] and p_sar[0] < p_middle),
        (
            "MACD の転換",
            p_isAbove and bool(p_golden) and p_golden[-1] > p_walk,
        ),
        (f"{x_chart.lineName('middle_days')}まで戻る", x_chart.closes[-1] >= p_middle),
    )
    p_done = [name for name, isDone in p_steps if isDone]
    p_left = [name for name, isDone in p_steps if not isDone]
    return not p_left, (
        f"最後に触れた日は{x_chart.dayText(p_walk)}。"
        f"済み：{'、'.join(p_done) or 'なし'}、まだ：{'、'.join(p_left) or 'なし'}"
    )


def describeAge(x_days: int) -> str:
    """サインが出てから何営業日たったか。"""
    return f"出てから{x_days}営業日" if x_days else "最新の取引日に出た"


def judgeStrongSign(x_chart: Chart) -> tuple[bool, str]:
    """RSI と MACD がほぼ同時に出たか、狭いバンドが急に広がった初動。"""
    p_gap = x_chart.rules.number("S-407", "gap_days")
    p_fresh = x_chart.rules.number("S-407", "fresh_days")
    p_narrow = x_chart.rules.number("S-407", "narrow_days")
    p_ratio = x_chart.rules.number("S-407", "expand_ratio")
    p_days = x_chart.rules.period("pivot_days")
    x_chart.checkDays(x_chart.rules.period("middle_days") + p_narrow)
    p_macd, p_signal = x_chart.trends
    p_breaks = technical.findLineBreaks(x_chart.strengths, p_days, x_isUpper=True)
    p_pairs = [
        (each.index, golden)
        for golden in technical.findCross(p_macd, p_signal, x_isUp=True)
        for each in p_breaks
        if abs(each.index - golden) <= p_gap
        and x_chart.last - max(each.index, golden) <= p_fresh
    ]
    # サインの後に MACD が下へ戻っていれば、消えたとみなす。
    if p_pairs and x_chart.latest(p_macd) > x_chart.latest(p_signal):
        p_break, p_golden = p_pairs[-1]
        return True, (
            f"RSI の上値ライン抜け {x_chart.dayText(p_break)}、"
            f"MACD のゴールデンクロス {x_chart.dayText(p_golden)}。"
            f"{describeAge(x_chart.last - max(p_break, p_golden))}"
        )
    p_widths = [
        width / middle
        for width, middle in zip(
            x_chart.deviations[-p_narrow:],
            x_chart.average("middle_days")[-p_narrow:],
            strict=True,
        )
    ]
    p_within = x_chart.rules.number("S-402", "within_days")
    p_least = min(p_widths)
    p_isExpanded = (
        p_least > 0
        and min(p_widths[-p_within:]) == p_least
        and p_widths[-1] >= p_least * p_ratio
        and x_chart.closes[-1] > x_chart.latest(x_chart.average("middle_days"))
    )
    if p_isExpanded:
        return True, (
            f"直近{p_narrow}日で最も狭いバンドが、{p_within}日以内に"
            f"{formatTimes(p_widths[-1] / p_least)}に広がった"
        )
    return False, (
        f"直近{p_fresh}営業日に RSI と MACD の同時のサインがなく、バンドの急拡大もない"
    )


# 利確・撤退


def judgeWalkEnd(x_chart: Chart) -> tuple[bool, str]:
    """直近に上方向のバンドウォークがあり、今は続いていない。"""
    x_chart.checkDays(
        x_chart.rules.period("middle_days") + x_chart.rules.period("signal_days")
    )
    p_walk = x_chart.findRecentWalk(x_isUpper=True)
    if p_walk is None:
        return False, "直近の期間に、上方向のバンドウォークはない"
    p_text = f"最後に触れた日は{x_chart.dayText(p_walk)}"
    if x_chart.isBandWalk(x_chart.last, x_isUpper=True):
        return False, f"上方向のバンドウォークが続いている。{p_text}"
    return True, f"上方向のバンドウォークが終わった。{p_text}"


def buildLevels(x_chart: Chart) -> tuple[Level, ...]:
    """利確の目安（S-501）。25日線、雲、+2σ〜+4σ、節目。"""
    p_rules = x_chart.rules

    def middle():
        return x_chart.latest(x_chart.average("middle_days"))

    def cloudAt(x_index):
        p_days = [
            p_rules.period(f"cloud_{name}_days")
            for name in ("conversion", "base", "span")
        ]
        p_cloud = technical.cloud(*x_chart.ranges, *p_days)
        if p_cloud is None:
            raise Stopped(figures.MISSING, "雲に要る日数の高値と安値がない")
        return p_cloud[x_index]

    def nextRound():
        p_close = getClose(x_chart)
        p_step = Decimal(1).scaleb(p_close.adjusted()) / p_rules.number(
            "S-501", "round_divisions"
        )
        p_count = (p_close / p_step).to_integral_value(ROUND_CEILING)
        # ちょうど節目にいるときは、次の節目。
        return (p_count + (p_count * p_step == p_close)) * p_step

    def highest():
        p_bar = findHigh(x_chart.bars, p_rules)
        return p_bar.high or p_bar.close

    p_named = [
        (x_chart.lineName("middle_days"), middle),
        ("一目の雲の下限", lambda: cloudAt(0)),
        ("一目の雲の上限", lambda: cloudAt(1)),
    ]
    try:
        p_sigmas = range(
            p_rules.number("S-501", "sigma_from"),
            p_rules.number("S-501", "sigma_to") + 1,
        )
    except Stopped as p_err:
        p_stop = p_err

        def stopAgain():
            raise p_stop

        p_named.append(("+σ", stopAgain))
    else:
        p_named += [
            (
                f"+{sigma}σ",
                lambda x_sigma=sigma: (
                    middle() + x_chart.latest(x_chart.deviations) * x_sigma
                ),
            )
            for sigma in p_sigmas
        ]
    p_named += [("節目の価格", nextRound), ("直近の高値", highest)]
    p_levels = []
    for label, function in p_named:
        p_price = calculate(function)
        p_isAbove = None
        if p_price.status == figures.HAS_VALUE:
            p_isAbove = p_price.value > x_chart.closes[-1]
        p_levels.append(Level(label, p_price, p_isAbove))
    return tuple(p_levels)


def buildExitPlan(x_chart, x_rules, x_purchase, x_endings) -> ExitPlan:
    """撤退ライン（S-504、S-505）。"""

    def baseOf(x_field):
        p_price = calculate(lambda: x_chart.latest(x_chart.average(x_field)))
        p_isBroken = p_price.value is not None and x_chart.closes[-1] < p_price.value
        return f"{x_chart.lineName(x_field)}（終値で割ったら）", p_price, p_isBroken

    p_bases = tuple(baseOf(field) for field in ("middle_days", "long_days"))

    def lineOf():
        if x_purchase is None:
            raise Stopped(figures.UNCOMPUTABLE, "買値の指定がない")
        if x_purchase.term == LONG_TERM:
            raise Stopped(
                figures.UNCOMPUTABLE, "長期には、買値からの割合のルールがない（S-504）"
            )
        return x_purchase.price * (1 - x_rules.number("S-505", "short_loss"))

    p_line = calculate(lineOf)
    return ExitPlan(
        x_purchase, p_line, p_bases, adviseExit(x_chart, x_purchase, p_line, x_endings)
    )


def adviseExit(x_chart, x_purchase, x_line, x_endings) -> str | None:
    """指定と今の状態から言えること。指定がなければ None。"""
    if x_purchase is None:
        return None
    if x_purchase.term == LONG_TERM:
        return "長期は、安値で仕込めていれば持ち続ける。根拠にしたラインで見直す"
    p_signs = [each.label for each in x_endings if each.status == MET]
    p_parts = []
    if x_line.status == figures.HAS_VALUE and x_chart.closes:
        p_isBelow = x_chart.closes[-1] <= x_line.value
        p_parts.append(
            "株価が撤退ライン以下。撤退の目安に当たる"
            if p_isBelow
            else "株価は撤退ラインより上"
        )
    if p_signs:
        p_parts.append(
            f"短期は危険サインで即撤退。出ているサイン：{'、'.join(p_signs)}"
        )
    elif all(each.status == NOT_MET for each in x_endings):
        p_parts.append("トレンド終了のサインは出ていない")
    else:
        p_parts.append("確かめられないトレンド終了のサインがある")
    return "。".join(p_parts)


def buildProtectNote(x_rules: TimingRules, x_today: date) -> str | None:
    """年の後半の注意書き（S-004）。月を読めなければ、その理由。"""
    try:
        p_from = x_rules.number("S-004", "from_month")
        p_to = x_rules.number("S-004", "to_month")
    except Stopped as p_err:
        return f"年の後半かを確かめられない：{p_err.reason}"
    if not p_from <= x_today.month <= p_to:
        return None
    return x_rules.text("S-004")


def formatTimes(x_value: Decimal) -> str:
    return formatValue(x_value, figures.TIMES)


def formatPercent(x_value: Decimal) -> str:
    return formatValue(x_value, figures.PERCENT)


def formatValue(x_value: Decimal | int, x_unit: str) -> str:
    p_figure = figures.Figure(Decimal(x_value), figures.HAS_VALUE)
    return markdown.formatFigure(p_figure, x_unit)
