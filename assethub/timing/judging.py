"""買い時の参考のサインと、利確・撤退の目安（006-SPEC-07〜12、23）。

「今が買い時か」の結果は entry が決める。
会社の質と価格の区分は使わず、変えもしない。
入口は judgeTiming。1つの判定に要る値がなければ、その判定だけを止める。
「直近N日」は判定日（株価の最後の日）を1日目、「N日前」は前の取引日を1日前と数える。
"""

import calendar
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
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

# 参考のサインの結果。
SKIP = "見送り"
WAIT = "待つ"
BUY = "買い時"
UNDETERMINABLE = "判定できない"

# 見送りのサイン。1つでも出ていれば買わない。
SKIP_IDS = ("S-402", "S-403", "S-404", "S-405")
BUY_IDS = ("S-406", "S-407")
NO_SUPPLY = "需給を確かめられない"

UPPER = 1
LOWER = -1
MONTHS_IN_YEAR = 12
# バンド幅は、+2σ と −2σ の間で測る。
WIDTH_SIGMAS = 4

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
    # 今の終値からの差の割合。値がなければ None。
    gap: Decimal | None

    @property
    def isPassed(self) -> bool:
        """今の終値が、もう届いているか。"""
        return self.gap is not None and self.gap <= 0


@dataclass(frozen=True)
class Purchase:
    """実行するときに指定した、買値、期間、根拠にしたライン。保存しない。"""

    price: Decimal | None = None
    term: str | None = None
    line: Decimal | None = None


@dataclass(frozen=True)
class ExitLine:
    label: str
    price: figures.Figure
    # 終値が下回っているか。値がなければ None。
    isBelow: bool | None


@dataclass(frozen=True)
class ExitPlan:
    """撤退ライン。"""

    # 買値の指定。なければ None。
    purchase: Purchase | None
    lines: tuple[ExitLine, ...]
    # 足りない指定と、今の状態から言えること。
    messages: tuple[str, ...]
    # 半分を利確する価格。買値がなければ None。
    goal: Level | None = None


@dataclass(frozen=True)
class Timing:
    """1社の参考のサインと、利確・撤退の目安。"""

    # 参考のサインの結果。
    result: str
    reasons: tuple[str, ...]
    supply: tuple[Finding, ...]
    entries: tuple[Finding, ...]
    endings: tuple[Finding, ...]
    levels: tuple[Level, ...]
    exitPlan: ExitPlan
    marginRatio: figures.Figure
    # 一般信用倍率と合算信用倍率。判定には使わない。
    generalMarginRatio: figures.Figure
    totalMarginRatio: figures.Figure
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
        """5日線、25日線、75日線。最後の日の値がある。"""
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
        self.checkDays(max(p_short, p_long) + p_signal - 1)
        return technical.trendSignal(self.closes, p_short, p_long, p_signal)

    @cached_property
    def gaps(self) -> list[bool | None]:
        """日ごとの、MACD がシグナルより上か。"""
        return [
            None if macd is None or signal is None else macd > signal
            for macd, signal in zip(*self.trends, strict=True)
        ]

    @cached_property
    def ranges(self) -> tuple[list[Decimal], list[Decimal], list[Decimal]]:
        """高値と安値が続けてそろっている、最後の期間の (高値, 安値, 終値)。"""
        p_found = []
        for bar in reversed(self.bars):
            if bar.high is None or bar.low is None:
                break
            p_found.append(bar)
        if not p_found:
            raise Stopped(figures.MISSING, NO_RANGE)
        p_found.reverse()
        return (
            [bar.high for bar in p_found],
            [bar.low for bar in p_found],
            [bar.close for bar in p_found],
        )

    @cached_property
    def rising(self) -> list[bool | None]:
        """日ごとの、パラボリックが上向きか。"""
        p_sar = technical.parabolic(
            *self.ranges, self.rules.period("sar_step"), self.rules.period("sar_max")
        )
        p_blank = [None] * (len(self.bars) - len(p_sar))
        return p_blank + [None if each is None else each[1] for each in p_sar]

    def checkDays(self, x_days: int) -> None:
        if len(self.bars) < x_days:
            raise self.shortOf(x_days)

    def shortOf(self, x_days: int) -> Stopped:
        return Stopped(
            figures.MISSING,
            f"株価が{len(self.bars)}日分しかない（要る日数：{x_days}）",
        )

    def latest(self, x_values: list) -> Decimal:
        return x_values[self.last]

    def isRecent(self, x_index: int) -> bool:
        """直近の signal_days 日の中か。"""
        return self.last - x_index < self.rules.period("signal_days")

    def dayText(self, x_index: int) -> str:
        return self.bars[x_index].day.isoformat()

    def bandLine(self, x_index: int, x_side: int, x_field: str) -> Decimal | None:
        """その日の ±Nσ の線。N は S-402 の x_field。"""
        p_middle = self.average("middle_days")[x_index]
        p_width = self.deviations[x_index]
        if p_middle is None or p_width is None:
            return None
        return p_middle + x_side * p_width * self.rules.number("S-402", x_field)

    def isOutside(self, x_index: int, x_side: int, x_field: str) -> bool | None:
        """終値が線の上か、線より外側にあるか。分からなければ None。"""
        p_line = self.bandLine(x_index, x_side, x_field)
        return None if p_line is None else (self.closes[x_index] - p_line) * x_side >= 0

    def countOutside(self, x_index: int, x_side: int) -> int | None:
        """その日を含む within_days 日のうち、線の外側の日数。分からなければ None。"""
        p_first = x_index - self.rules.number("S-402", "within_days") + 1
        if p_first < 0 or self.deviations[p_first] is None:
            return None
        # 値動きのない日は、バンドに沿っているとはみなさない。
        return sum(
            self.isOutside(index, x_side, "sigma") and self.deviations[index] > 0
            for index in range(p_first, x_index + 1)
        )

    def isWalking(self, x_index: int, x_side: int) -> bool | None:
        """その日がバンドウォークか。分からなければ None。"""
        p_count = self.countOutside(x_index, x_side)
        if p_count is None:
            return None
        return p_count >= self.rules.number("S-402", "touch_days")

    def stopForWalk(self, x_back: int = 0) -> Stopped:
        """x_back 日前までのバンドウォークを見る日数がないときの例外。"""
        p_days = self.rules.period("middle_days") + x_back - 1
        return self.shortOf(p_days + self.rules.number("S-402", "within_days"))


def judgeTiming(
    x_data: saved.TimingData,
    x_rules: TimingRules,
    x_today: date,
    x_purchase: Purchase | None,
) -> Timing:
    with figures.exactContext():
        p_chart = Chart(x_data.bars, x_rules)
        p_margin, p_marginDate = calculateMarginRatio(x_data)
        p_supply = judgeSupply(x_data, x_rules, p_margin)
        p_entries = (
            judge("S-401", "急落から日がたっていない", lambda: judgePlunge(p_chart)),
            judge("S-402", "−2σに沿った下落", lambda: judgeWalk(p_chart)),
            judge(
                "S-403",
                "5日線と長期線のデッドクロス",
                lambda: findDeadCross(p_chart, "long_days", p_chart.last),
            ),
            judge(
                "S-404",
                "ダイバージェンスの後の下値ライン割れ",
                lambda: judgeDivergence(p_chart),
            ),
            judge(
                "S-405",
                "25日線割れと、5日・25日線のデッドクロス",
                lambda: isMiddleBroken(p_chart, p_chart.last),
            ),
            judge(
                "S-406",
                "バンドウォーク終了の4工程",
                lambda: judgeRecovery(p_chart),
            ),
            judge("S-407", "強い買いサイン", lambda: judgeStrongSign(p_chart)),
        )
        p_result, p_reasons = decideResult(p_supply, p_entries)
        p_endings = (
            judge(
                "S-503",
                "ダイバージェンスの後の下値ライン割れ",
                lambda: judgeLineBreak(p_chart),
            ),
            judge(
                "S-503",
                "25日線割れと、5日・25日線のデッドクロス",
                lambda: judgeNewMiddleBreak(p_chart),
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
            generalMarginRatio=calculateMarginRatio(x_data, saved.GENERAL_MARGIN)[0],
            totalMarginRatio=calculateMarginRatio(x_data, saved.TOTAL_MARGIN)[0],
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


def decideResult(
    x_supply: tuple[Finding, ...], x_entries: tuple[Finding, ...]
) -> tuple[str, tuple[str, ...]]:
    """(参考のサインの結果, 理由)。上から順に見て、最初に当たったものにする。"""

    def pick(x_findings, x_isMatch=lambda x_status: True):
        return tuple(
            f"{each.ruleId} {each.label}：{each.status}（{each.basis}）"
            for each in x_findings
            if x_isMatch(each.status)
        )

    def isMet(x_status):
        return x_status == MET

    def isUnknown(x_status):
        return x_status not in (MET, NOT_MET)

    p_skips = [each for each in x_entries if each.ruleId in SKIP_IDS]
    p_plunge = [each for each in x_entries if each.ruleId == "S-401"]
    p_signs = [each for each in x_entries if each.ruleId in BUY_IDS]
    for result, findings, isMatch in (
        (SKIP, p_skips, isMet),
        # 見送りの条件を全部確かめられなければ、買ってよいとは言わない。
        (UNDETERMINABLE, p_skips, isUnknown),
        (WAIT, p_plunge, isMet),
        (UNDETERMINABLE, p_plunge, isUnknown),
    ):
        p_found = pick(findings, isMatch)
        if p_found:
            return result, p_found
    if all(isUnknown(each.status) for each in x_supply):
        return WAIT, (NO_SUPPLY, *pick(x_supply))
    p_metSupply = pick(x_supply, isMet)
    p_metSigns = pick(p_signs, isMet)
    if p_metSupply and p_metSigns:
        return BUY, p_metSupply + p_metSigns
    # そろっていない側の条件を、全部出す。
    p_lacking = () if p_metSupply else ("需給の条件が足りない", *pick(x_supply))
    if not p_metSigns:
        p_lacking += ("買いのサインが足りない", *pick(p_signs))
    return WAIT, p_lacking


# 需給


def calculateMarginRatio(
    x_data: saved.TimingData,
    x_kind: str = saved.STANDARD_MARGIN,
) -> tuple[figures.Figure, date | None]:
    """(x_kind の信用倍率, 申込日)。買い残÷売り残。判定日より後の残高は使わない。"""
    p_state = x_data.states.get(saved.MARGINS)
    p_rows = [
        row
        for row in x_data.margins
        if not x_data.bars or row.margin_date <= x_data.bars[-1].day
    ]
    if not p_rows:
        if p_state is None:
            return figures.Figure(None, figures.MISSING, NOT_FETCHED), None
        if p_state.reason == jquants.OUT_OF_PLAN_REASON:
            return figures.Figure(None, OUT_OF_PLAN, p_state.reason), None
        p_reason = p_state.reason or "判定日までの信用残高の行がない"
        return figures.Figure(None, figures.MISSING, p_reason), None
    p_row = p_rows[-1]
    return divideMargin(p_row, x_kind), p_row.margin_date


def divideMargin(x_row: jquants.MarginRow, x_kind: str) -> figures.Figure:
    """1つの申込日の、x_kind の買い残÷売り残。"""
    p_long, p_short = dict(saved.MARGIN_KINDS)[x_kind](x_row)
    if p_long is None or p_short is None:
        p_reason = "残高の値が空"
        if x_kind != saved.STANDARD_MARGIN:
            p_reason = f"{x_kind}の残高をまだ取得していない"
        return figures.Figure(None, figures.MISSING, p_reason)
    if p_short == 0:
        return figures.Figure(None, figures.UNCOMPUTABLE, f"{x_kind}の売り残が0")
    return figures.Figure(p_long / p_short, figures.HAS_VALUE)


def judgeSupply(x_data, x_rules, x_ratio) -> tuple[Finding, ...]:
    """需給の3つの条件（S-302）。"""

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
        return x_data.bars[-1].day >= p_day, (
            f"高値は{p_bar.day}の{formatPrice(p_bar.high)}。{p_months}か月後は{p_day}"
        )

    return (
        judge("S-302", "制度信用倍率が線より低い", judgeRatio),
        judge("S-302", "高値から半年が経過", judgeElapsed),
        Finding("S-302", "貸株注意喚起が出ている", figures.MISSING, NO_NOTICE_SOURCE),
    )


def findHigh(x_bars, x_rules) -> saved.Bar:
    """判定日までの high_months か月で、高値が最も高い日。同じ高さなら新しい日。"""
    p_months = x_rules.period("high_months")
    if not x_bars:
        raise Stopped(figures.MISSING, "株価が保存されていない")
    p_start = addMonths(x_bars[-1].day, -p_months) + timedelta(days=1)
    if x_bars[0].day > p_start:
        raise Stopped(
            figures.MISSING,
            f"株価が{describeMonths(p_months)}分ない（最も古い日は{x_bars[0].day}）",
        )
    p_recent = [bar for bar in x_bars if bar.day >= p_start]
    if any(bar.high is None for bar in p_recent):
        raise Stopped(figures.MISSING, NO_RANGE)
    return max(p_recent, key=lambda x_bar: (x_bar.high, x_bar.day))


def describeMonths(x_months: int) -> str:
    p_years, p_rest = divmod(x_months, MONTHS_IN_YEAR)
    return f"{x_months}か月" if p_rest else f"{p_years}年"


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
    """急落の日か、その wait_days 日後までか。"""
    p_wait = x_chart.rules.number("S-401", "wait_days")
    p_window = x_chart.rules.number("S-401", "window_days")
    p_limits = (
        (1, x_chart.rules.number("S-401", "day_drop")),
        (p_window, x_chart.rules.number("S-401", "drop")),
    )
    for back in range(p_wait + 1):
        p_index = x_chart.last - back
        p_drops = [
            f"{days}日前から{formatPercent(1 - x_chart.closes[p_index] / before)}"
            for days, limit in p_limits
            if p_index >= days
            for before in [x_chart.closes[p_index - days]]
            if x_chart.closes[p_index] <= before * (1 - limit)
        ]
        if p_drops:
            return True, (
                f"{x_chart.dayText(p_index)}に急落（{'、'.join(p_drops)}の下げ）。"
                f"{back}営業日たった"
            )
    x_chart.checkDays(p_wait + p_window + 1)
    return False, f"{p_wait}日前から判定日までに、急落の日はない"


def judgeWalk(x_chart: Chart) -> tuple[bool, str]:
    p_sigma = x_chart.rules.number("S-402", "sigma")
    p_within = x_chart.rules.number("S-402", "within_days")
    p_isWalking = x_chart.isWalking(x_chart.last, LOWER) if x_chart.closes else None
    if p_isWalking is None:
        raise x_chart.stopForWalk()
    p_line = x_chart.bandLine(x_chart.last, LOWER, "sigma")
    return p_isWalking, (
        f"直近{p_within}日のうち{x_chart.countOutside(x_chart.last, LOWER)}日が"
        f"−{p_sigma}σ以下。終値 {formatPrice(x_chart.closes[-1])}、"
        f"−{p_sigma}σ {formatPrice(p_line)}"
    )


def findDeadCross(x_chart: Chart, x_field: str, x_index: int) -> tuple[bool, str]:
    """x_index の日に、短期線が相手の線を下へ抜けた後か。

    交差は、cross_days 日前以降のものだけを見る。
    """
    p_short = x_chart.average("short_days")
    p_other = x_chart.average(x_field)
    p_shortName = x_chart.lineName("short_days")
    p_name = x_chart.lineName(x_field)
    p_within = x_chart.rules.period("cross_days")
    for back in range(p_within + 2):
        p_day = x_index - back
        if p_day < 0 or p_other[p_day] is None or p_short[p_day] is None:
            p_need = x_chart.rules.period(x_field) + p_within + 1
            raise x_chart.shortOf(p_need + x_chart.last - x_index)
        if p_short[p_day] >= p_other[p_day]:
            if not back:
                return False, f"{p_shortName}が{p_name}以上"
            return True, (
                f"{x_chart.dayText(p_day + 1)}に{p_shortName}が{p_name}を下へ抜けた"
            )
    return False, (f"{p_shortName}は{p_name}より下。{p_within}日前以降に抜けた日はない")


@dataclass(frozen=True)
class Divergence:
    """終値の山が高くなり、RSI の山が低くなった2つの山。"""

    later: int
    # 下値ライン。2つの山の間の最も低い終値。
    line: Decimal
    basis: str


def findDivergence(x_chart: Chart) -> Divergence | None:
    """判定日までの新しい2つの山のダイバージェンス。なければ None。"""
    p_within = x_chart.rules.number("S-404", "within_days")
    p_days = x_chart.rules.period("pivot_days")
    p_strengths = x_chart.strengths
    x_chart.checkDays(p_within + p_days)
    p_peaks = [
        peak
        for peak in technical.findPeaks(x_chart.closes, p_days)
        if peak > x_chart.last - p_within
    ][-2:]
    if len(p_peaks) < 2:
        return None
    p_first, p_second = p_peaks
    if p_strengths[p_first] is None:
        p_back = x_chart.last - p_first
        raise x_chart.shortOf(x_chart.rules.period("rsi_days") + 1 + p_back)
    if (
        x_chart.closes[p_second] <= x_chart.closes[p_first]
        or p_strengths[p_second] >= p_strengths[p_first]
    ):
        return None
    p_line = min(x_chart.closes[p_first + 1 : p_second])
    p_tops = "→".join(
        f"{x_chart.dayText(peak)}（終値 {formatPrice(x_chart.closes[peak])}、"
        f"RSI {formatNumber(p_strengths[peak])}）"
        for peak in p_peaks
    )
    return Divergence(
        p_second,
        p_line,
        f"ダイバージェンスの山 {p_tops}、下値ライン {formatPrice(p_line)}",
    )


NO_DIVERGENCE = "直近の2つの山に、ダイバージェンスはない"


def judgeDivergence(x_chart: Chart) -> tuple[bool, str]:
    """ダイバージェンスの後で、終値が下値ラインを下回っているか。"""
    p_found = findDivergence(x_chart)
    if p_found is None:
        return False, NO_DIVERGENCE
    p_close = x_chart.closes[-1]
    return p_close < p_found.line, f"{p_found.basis}、終値 {formatPrice(p_close)}"


def isMiddleBroken(x_chart: Chart, x_index: int) -> tuple[bool, str]:
    """x_index の日に、25日線割れと、5日・25日線のデッドクロスがそろっているか。"""
    p_middle = x_chart.average("middle_days")[x_index] if x_index >= 0 else None
    if p_middle is None:
        p_need = x_chart.rules.period("middle_days")
        raise x_chart.shortOf(p_need + x_chart.last - x_index)
    p_name = x_chart.lineName("middle_days")
    p_text = (
        f"終値 {formatPrice(x_chart.closes[x_index])}、{p_name} {formatPrice(p_middle)}"
    )
    if x_chart.closes[x_index] >= p_middle:
        return False, p_text
    p_isCrossed, p_basis = findDeadCross(x_chart, "middle_days", x_index)
    return p_isCrossed, f"{p_text}。{p_basis}"


def judgeRecovery(x_chart: Chart) -> tuple[bool, str]:
    """下方向のバンドウォークが終わった後の、4つの工程がそろったか（S-406）。"""
    p_walkDays = x_chart.rules.number("S-406", "walk_days")
    p_calm = x_chart.rules.number("S-406", "calm_days")
    p_last = x_chart.last
    p_done = []

    def fail(x_reason):
        return False, "。".join((*p_done, x_reason))

    # ① 前にバンドウォークがあり、今は終わっている。
    p_walk = None
    for index in range(p_last, p_last - p_walkDays - 1, -1):
        p_isWalking = x_chart.isWalking(index, LOWER) if index >= 0 else None
        if p_isWalking is None:
            raise x_chart.stopForWalk(p_walkDays)
        if p_isWalking:
            p_walk = index
            break
    if p_walk is None:
        return fail(f"{p_walkDays}日前以降に、下方向のバンドウォークはない")
    if p_walk == p_last:
        return fail("下方向のバンドウォークが続いている")
    p_done.append(f"バンドウォークは{x_chart.dayText(p_walk)}まで")

    # ② 日柄調整。直近の日数の間、それまでの安値を更新していない。
    p_lows = [bar.low for bar in x_chart.bars[p_walk:]]
    if None in p_lows:
        raise Stopped(figures.MISSING, NO_RANGE)
    if len(p_lows) <= p_calm:
        return fail(f"日柄調整（{p_calm}日）が済んでいない")
    if min(p_lows[-p_calm:]) < min(p_lows[:-p_calm]):
        return fail(f"日柄調整（{p_calm}日）の間に安値を更新した")
    p_done.append("日柄調整は済み")

    # ③ パラボリックと MACD の転換。
    p_turns = []
    for name, states in (
        ("パラボリックの上向き", x_chart.rising),
        ("MACD のシグナル超え", x_chart.gaps),
    ):
        p_turn = findTurn(x_chart, states, p_walk)
        if p_turn is None:
            return fail(f"{name}が、バンドウォークの後から続いていない")
        p_done.append(f"{name}は{x_chart.dayText(p_turn)}から")
        p_turns.append(p_turn)
    p_middles = x_chart.average("middle_days")
    if x_chart.closes[p_turns[0]] >= p_middles[p_turns[0]]:
        return fail("パラボリックの転換が中央線より下でない")

    # ④ ①〜③がそろった後、25日線まで戻って間もない。
    p_name = x_chart.lineName("middle_days")
    if x_chart.closes[-1] < p_middles[-1]:
        return fail(f"終値が{p_name}まで戻っていない")
    p_return = next(
        index
        for index in range(max(p_turns), p_last + 1)
        if x_chart.closes[index] >= p_middles[index]
    )
    p_done.append(f"{p_name}に戻った日は{x_chart.dayText(p_return)}")
    if not x_chart.isRecent(p_return):
        return fail(f"直近{x_chart.rules.period('signal_days')}日より前に戻っている")
    return True, "。".join(p_done)


def findTurn(x_chart: Chart, x_states: list[bool | None], x_after: int) -> int | None:
    """判定日まで続く状態が始まった日。x_after の日までに始まっていれば None。"""
    for index in range(x_chart.last, x_after, -1):
        if x_states[index] is None or (x_states[index] and x_states[index - 1] is None):
            raise x_chart.shortOf(len(x_chart.bars) + 1)
        if not x_states[index]:
            return None
        if not x_states[index - 1]:
            return index
    return None


def judgeStrongSign(x_chart: Chart) -> tuple[bool, str]:
    """RSI の上値ライン抜けと、MACD のゴールデンクロスが、ほぼ同時か（S-407）。

    上値ラインは、その日までに決まった最も新しい RSI の山の値。
    バンド幅は条件に入れず、数字だけを根拠に添える。
    """
    p_gap = x_chart.rules.number("S-407", "gap_days")
    p_within = x_chart.rules.period("signal_days")
    p_days = x_chart.rules.period("pivot_days")
    p_isAbove = x_chart.gaps
    p_strengths = x_chart.strengths
    p_width = describeWidth(x_chart)
    if not p_isAbove[-1]:
        return False, f"MACD がシグナルより上でない。{p_width}"
    p_first = x_chart.last - p_within - p_gap + 1
    if p_first < 1 or p_isAbove[p_first - 1] is None:
        p_need = x_chart.rules.period("macd_long_days")
        p_need += x_chart.rules.period("macd_signal_days") - 1
        raise x_chart.shortOf(p_need + p_within + p_gap)
    p_peaks = technical.findPeaks(p_strengths, p_days)

    def isBreak(x_index):
        p_known = [peak for peak in p_peaks if peak + p_days <= x_index]
        return bool(p_known) and (
            p_strengths[x_index - 1] <= p_strengths[p_known[-1]] < p_strengths[x_index]
        )

    p_range = range(p_first, x_chart.last + 1)
    p_goldens = [
        index for index in p_range if p_isAbove[index] and not p_isAbove[index - 1]
    ]
    p_pairs = [
        (index, golden)
        for index in p_range
        if isBreak(index)
        for golden in p_goldens
        if abs(index - golden) <= p_gap and x_chart.isRecent(max(index, golden))
    ]
    if not p_pairs:
        return False, (
            f"直近{p_within}日に、RSI の上値ライン抜けと MACD のゴールデンクロスの"
            f"同時のサインがない。{p_width}"
        )
    p_break, p_golden = max(p_pairs, key=max)
    return True, (
        f"RSI の上値ライン抜け {x_chart.dayText(p_break)}、"
        f"MACD のゴールデンクロス {x_chart.dayText(p_golden)}。{p_width}"
    )


def describeWidth(x_chart: Chart) -> str:
    p_middle = x_chart.latest(x_chart.average("middle_days"))
    if not p_middle:
        return "バンド幅は計算できない"
    p_width = WIDTH_SIGMAS * x_chart.latest(x_chart.deviations) / p_middle
    return f"バンド幅（−2σから+2σ、中央線比）{formatPercent(p_width)}"


# 利確・撤退


def judgeLineBreak(x_chart: Chart) -> tuple[bool, str]:
    """ダイバージェンスの後、終値が下値ラインを初めて下回った日が、直近か。"""
    p_found = findDivergence(x_chart)
    if p_found is None:
        return False, NO_DIVERGENCE
    for index in range(p_found.later + 1, x_chart.last + 1):
        if x_chart.closes[index] < p_found.line:
            return x_chart.isRecent(index), (
                f"{x_chart.dayText(index)}に初めて下値ラインを下回った。{p_found.basis}"
            )
    return False, f"下値ラインを下回っていない。{p_found.basis}"


def judgeNewMiddleBreak(x_chart: Chart) -> tuple[bool, str]:
    """25日線割れとデッドクロスが、そろっていない日からそろった日に変わったのが直近か。"""
    p_within = x_chart.rules.period("signal_days")
    p_stop = None
    p_later = None
    for index in range(x_chart.last, x_chart.last - p_within - 1, -1):
        try:
            p_state = isMiddleBroken(x_chart, index)
        except Stopped as p_err:
            p_stop = p_stop or p_err
            p_state = None
        if p_later and p_later[0] and p_state and not p_state[0]:
            return True, f"{x_chart.dayText(index + 1)}にそろった。{p_later[1]}"
        p_later = p_state
    if p_stop is not None:
        raise p_stop
    return False, f"直近{p_within}日に、新しくそろった日はない"


def judgeWalkEnd(x_chart: Chart) -> tuple[bool, str]:
    """上方向のバンドウォークの後、終値が内側の線を初めて下回った日が、直近か。"""
    p_within = x_chart.rules.period("signal_days")
    p_sigma = x_chart.rules.number("S-402", "end_sigma")

    def isAbove(x_index):
        return x_chart.isOutside(x_index, UPPER, "end_sigma") if x_index >= 0 else None

    p_isLacking = False
    for back in range(p_within):
        p_end = x_chart.last - back
        p_isLacking |= isAbove(p_end) is None
        if isAbove(p_end) is not False:
            continue
        # 内側の線以上に続けていた間に、バンドウォークの日があったか。
        p_index = p_end - 1
        while isAbove(p_index):
            p_isWalking = x_chart.isWalking(p_index, UPPER)
            if p_isWalking:
                return True, (
                    f"{x_chart.dayText(p_index)}までバンドウォーク、"
                    f"{x_chart.dayText(p_end)}に終値が+{p_sigma}σを初めて下回った"
                )
            if p_isWalking is None:
                break
            p_index -= 1
        # 日数が足りずに、さかのぼれなかった。
        p_isLacking |= isAbove(p_index) is not False
    if p_isLacking:
        raise x_chart.stopForWalk(p_within)
    if x_chart.isWalking(x_chart.last, UPPER):
        return False, "上方向のバンドウォークが続いている"
    return False, f"直近{p_within}日に、上方向のバンドウォークの終わりはない"


def buildLevels(x_chart: Chart) -> tuple[Level, ...]:
    """利確の目安（S-501）。価格の低い順で、価格がないものは最後。"""
    p_rules = x_chart.rules

    def middle():
        return x_chart.latest(x_chart.average("middle_days"))

    def cloudAt(x_index):
        p_days = [
            p_rules.period(f"cloud_{name}_days")
            for name in ("conversion", "base", "span")
        ]
        p_cloud = technical.cloud(*x_chart.ranges[:2], *p_days)
        if p_cloud is None:
            raise Stopped(figures.MISSING, "雲に要る日数の高値と安値がない")
        return p_cloud[x_index]

    def nameHigh():
        try:
            return f"直近{describeMonths(p_rules.period('high_months'))}の高値"
        except Stopped:
            return "直近の高値"

    p_named = [
        (x_chart.lineName("middle_days"), middle),
        ("一目の雲の下限", lambda: cloudAt(0)),
        ("一目の雲の上限", lambda: cloudAt(1)),
        (nameHigh(), lambda: findHigh(x_chart.bars, p_rules).high),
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
    p_levels = []
    for label, function in p_named:
        p_price = calculate(function)
        p_gap = None
        if p_price.status == figures.HAS_VALUE:
            p_gap = p_price.value / x_chart.closes[-1] - 1
        p_levels.append(Level(label, p_price, p_gap))
    return tuple(
        sorted(
            p_levels,
            key=lambda x_each: (x_each.gap is None, x_each.price.value or 0),
        )
    )


def buildExitPlan(x_chart, x_rules, x_purchase, x_endings) -> ExitPlan:
    """撤退ラインと半分利確の価格（S-505、S-907）。期間に関係なく、買値から出す。"""
    p_given = x_purchase or Purchase()
    if p_given.price is None:
        return ExitPlan(x_purchase, (), ("買値の指定がない",))

    def toLine(x_label, x_price):
        p_isBelow = None
        if x_price.status == figures.HAS_VALUE and x_chart.closes:
            p_isBelow = x_chart.closes[-1] < x_price.value
        return ExitLine(x_label, x_price, p_isBelow)

    p_loss = calculate(
        lambda: p_given.price * (1 - x_rules.number("S-505", "loss_rate"))
    )
    p_lines = [toLine("買値からの撤退ライン", p_loss)]
    if p_given.line is not None:
        p_figure = figures.Figure(p_given.line, figures.HAS_VALUE)
        p_lines.append(toLine("根拠にしたライン", p_figure))
    p_goal = calculate(lambda: p_given.price * (1 + x_rules.number("S-907", "goal")))
    p_gap = None
    if p_goal.status == figures.HAS_VALUE and x_chart.closes:
        p_gap = p_goal.value / x_chart.closes[-1] - 1
    p_messages = []
    if any(each.isBelow for each in p_lines):
        p_messages.append("終値が撤退ラインを下回っている。撤退の目安に当たる")
    p_signs = [each.label for each in x_endings if each.status == MET]
    if p_signs:
        p_messages.append(
            f"参考：トレンド終了のサインが出ている（{'、'.join(p_signs)}）。"
            "売るかどうかは S-505、S-906、S-907 で決める"
        )
    elif all(each.status == NOT_MET for each in x_endings):
        p_messages.append("トレンド終了のサインは出ていない")
    else:
        p_messages.append("確かめられないトレンド終了のサインがある")
    return ExitPlan(
        x_purchase,
        tuple(p_lines),
        tuple(p_messages),
        Level("半分を利確する価格", p_goal, p_gap),
    )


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


def formatPrice(x_value: Decimal) -> str:
    return formatValue(x_value, figures.PRICE)


def formatNumber(x_value: Decimal) -> str:
    return f"{x_value:.1f}"


def formatPercent(x_value: Decimal) -> str:
    return formatValue(x_value, figures.PERCENT)


def formatValue(x_value: Decimal | int, x_unit: str) -> str:
    p_figure = figures.Figure(Decimal(x_value), figures.HAS_VALUE)
    return markdown.formatFigure(p_figure, x_unit)
