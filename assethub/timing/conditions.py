"""ルールの条件を、状態と使った値と日付にして出す（006-SPEC-09、006-SPEC-14）。

どの条件も、判定できないときに「当てはまらない」としない。
"""

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from assethub.data import disclosure_store
from assethub.evaluate.figures import PERCENT, PRICE, TIMES
from assethub.integrations.jquants import MarginRow
from assethub.timing.bars import PriceSeries
from assethub.timing.indicators import Column, Indicators, countRuns, describeLack
from assethub.timing.rules import TimingRules

# Finding.status。「未定」と「ルールを読み取れない」は timing.rules の文字。
MET = "当てはまる"
NOT_MET = "当てはまらない"
MISSING = "データ不足"
UNCOMPUTABLE = "計算できない"

# Value.unit。金額と比率は evaluate.figures の文字。
DATE = "日付"
NUMBER = "数"
DAYS = "日数"

MONTHS_IN_YEAR = 12
# S-401 の three_day_drop を比べる日。
DROP_DAYS = 3


@dataclass(frozen=True)
class Value:
    """条件の判定に使った1つの値。"""

    name: str
    value: Decimal | int | date
    unit: str


@dataclass(frozen=True)
class Finding:
    """1つの条件の結果。"""

    ruleId: str
    label: str
    status: str
    values: tuple[Value, ...] = ()
    reason: str | None = None

    @property
    def isKnown(self) -> bool:
        """当てはまるか当てはまらないかを確かめられたか。"""
        return self.status in (MET, NOT_MET)


def decide(x_ruleId, x_label, x_isMet: bool, *x_values: Value) -> Finding:
    return Finding(x_ruleId, x_label, MET if x_isMet else NOT_MET, x_values)


def lack(x_ruleId, x_label, x_reason: str) -> Finding:
    return Finding(x_ruleId, x_label, MISSING, reason=x_reason)


def stop(x_ruleId, x_label, x_rules: TimingRules, *x_keys) -> Finding | None:
    """使うルールを読めないか「未定」のときの結果。判定できるなら None。"""
    p_stop = x_rules.findStop(x_ruleId, *x_keys)
    return p_stop and Finding(x_ruleId, x_label, p_stop[0], reason=p_stop[1])


# S-302


def judgeMargin(
    x_judgeDate: date,
    x_margins: Sequence[MarginRow],
    x_isOutOfPlan: bool,
    x_rules: TimingRules,
) -> Finding:
    p_id = ("S-302", "制度信用倍率")
    p_stop = stop(*p_id, x_rules, "S-302")
    if p_stop:
        return p_stop
    if x_isOutOfPlan:
        return lack(*p_id, disclosure_store.OUT_OF_PLAN)
    p_rows = [row for row in x_margins if row.balance_date <= x_judgeDate]
    if not p_rows:
        return lack(*p_id, "判定日までの信用残高が保存されていない")
    p_row = max(p_rows, key=lambda x_row: x_row.balance_date)
    p_date = Value("信用残高の時点", p_row.balance_date, DATE)
    if p_row.long_std is None or p_row.short_std is None:
        return Finding(*p_id, MISSING, (p_date,), "制度信用の残高の値がない")
    if p_row.short_std == 0:
        return Finding(*p_id, UNCOMPUTABLE, (p_date,), "制度信用の売り残が0")
    p_ratio = p_row.long_std / p_row.short_std
    p_isMet = p_ratio < x_rules.get("S-302").values["ratio_below"]
    return decide(*p_id, p_isMet, Value("制度信用倍率", p_ratio, TIMES), p_date)


def judgeHighPassed(x_series: PriceSeries, x_rules: TimingRules) -> Finding:
    p_id = ("S-302", "高値からの期間")
    p_stop = stop(*p_id, x_rules, "S-302")
    if p_stop:
        return p_stop
    p_values = x_rules.get("S-302").values
    p_high, p_reason = findHigh(x_series, p_values["high_months"])
    if p_high is None:
        return lack(*p_id, p_reason)
    p_isMet = addMonths(p_high.date, p_values["passed_months"]) <= x_series.judgeDate
    return decide(
        *p_id,
        p_isMet,
        Value(
            f"直近{describeMonths(p_values['high_months'])}の高値", p_high.high, PRICE
        ),
        Value("高値の日", p_high.date, DATE),
    )


def judgeLending(x_rules: TimingRules) -> Finding:
    p_id = ("S-302", "貸株注意喚起")
    return stop(*p_id, x_rules) or lack(*p_id, "取得元がない")


def findHigh(x_series: PriceSeries, x_months: int):
    """直近 x_months か月の、最も高い高値の日。(日, None) か (None, 理由)。

    同じ高値が2日以上あれば、新しい日。
    """
    p_start = addMonths(x_series.judgeDate, -x_months) + timedelta(days=1)
    if x_series.days[0].date > p_start:
        p_first = x_series.days[0].date.isoformat()
        p_span = describeMonths(x_months)
        return None, f"株価が{p_span}分ない（最も古い日は {p_first}）"
    p_days = [day for day in x_series.days if day.date >= p_start]
    for day in p_days:
        if day.high is None:
            return None, f"高値がない日がある（{day.date.isoformat()}）"
    return max(p_days, key=lambda x_day: (x_day.high, x_day.date)), None


def describeMonths(x_months: int) -> str:
    p_years, p_rest = divmod(x_months, MONTHS_IN_YEAR)
    return f"{x_months}か月" if p_rest else f"{p_years}年"


def addMonths(x_date: date, x_months: int) -> date:
    """x_months か月後の同じ日。同じ日がない月は月末。"""
    p_year, p_month = divmod(
        x_date.year * MONTHS_IN_YEAR + x_date.month - 1 + x_months, MONTHS_IN_YEAR
    )
    p_lastDay = calendar.monthrange(p_year, p_month + 1)[1]
    return date(p_year, p_month + 1, min(x_date.day, p_lastDay))


# S-401


def judgeCrash(x_series: PriceSeries, x_rules: TimingRules) -> Finding:
    """判定日か、その wait_days 日前までに、急落の日があるか。"""
    p_id = ("S-401", "急落")
    p_stop = stop(*p_id, x_rules, "S-401")
    if p_stop:
        return p_stop
    p_values = x_rules.get("S-401").values
    p_closes = [day.close for day in x_series.days]
    p_limits = ((1, p_values["one_day_drop"]), (DROP_DAYS, p_values["three_day_drop"]))
    p_judge = len(p_closes) - 1
    p_isLacking = False
    for back in range(p_values["wait_days"] + 1):
        p_index = p_judge - back
        p_drops = []
        for days, limit in p_limits:
            p_before = p_closes[p_index - days] if p_index >= days else None
            if p_index < 0 or p_before is None or p_closes[p_index] is None:
                p_isLacking = True
            # 割り算をせずに比べ、境目の値を丸めない。
            elif p_closes[p_index] <= p_before * (1 - limit):
                p_name = "前の日" if days == 1 else f"{days}日前"
                p_drop = 1 - p_closes[p_index] / p_before
                p_drops.append(Value(f"{p_name}からの下落", p_drop, PERCENT))
        if p_drops:
            p_date = Value("急落の日", x_series.days[p_index].date, DATE)
            return decide(*p_id, True, p_date, *p_drops)
    if p_isLacking:
        p_need = p_values["wait_days"] + DROP_DAYS + 1
        return lack(*p_id, describeLack(countRuns(p_closes), p_judge, p_need))
    return decide(*p_id, False)


# S-402


def judgeBandWalk(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> Finding:
    p_id = ("S-402", "下方向のバンドウォーク")
    p_stop = stop(*p_id, x_rules, "bollinger", "band_walk")
    if p_stop:
        return p_stop
    p_values = x_rules.get("band_walk").values
    p_walk = BandWalk(x_series, x_indicators, p_values, -1)
    p_judge = len(x_series.days) - 1
    p_count = p_walk.count(p_judge)
    if p_count is None:
        return lack(*p_id, p_walk.explain(p_judge))
    return decide(
        *p_id,
        p_count >= p_values["min_days"],
        Value(f"−{p_values['sigma']}σ以下の日", p_count, DAYS),
        Value("終値", x_series.close, PRICE),
        Value(f"−{p_values['sigma']}σ", p_walk.getLine(p_judge), PRICE),
    )


@dataclass(frozen=True)
class BandWalk:
    """sign が −1 なら下方向、1 なら上方向のバンドウォーク。"""

    series: PriceSeries
    indicators: Indicators
    # timing.band_walk の数値。
    values: dict
    sign: int

    def getLine(self, x_index: int, x_name: str = "sigma") -> Decimal | None:
        """その日の ±Nσ の線。N は数値のルールの x_name。"""
        p_center = self.indicators.center.values[x_index]
        p_sigma = self.indicators.sigma.values[x_index]
        if p_center is None or p_sigma is None:
            return None
        return p_center + self.sign * self.values[x_name] * p_sigma

    def isOutside(self, x_index: int, x_name: str = "sigma") -> bool | None:
        """終値が線の上か、線より外側にあるか。分からなければ None。"""
        p_line = self.getLine(x_index, x_name)
        p_close = self.series.days[x_index].close
        if p_line is None or p_close is None:
            return None
        return (p_close - p_line) * self.sign >= 0

    def count(self, x_index: int) -> int | None:
        """その日を含む window 日のうち、線の外側にある日数。分からなければ None。"""
        p_first = x_index - self.values["window"] + 1
        if p_first < 0:
            return None
        p_days = [self.isOutside(index) for index in range(p_first, x_index + 1)]
        return None if None in p_days else sum(p_days)

    def isWalking(self, x_index: int) -> bool | None:
        p_count = self.count(x_index)
        return None if p_count is None else p_count >= self.values["min_days"]

    def explain(self, x_index: int, x_back: int = 0) -> str:
        """x_index の日から x_back 日前までを見るのに、値が足りない理由。"""
        p_column = self.indicators.sigma
        p_need = p_column.need + self.values["window"] - 1 + x_back
        return describeLack(p_column.runs, x_index, p_need)


# S-403、S-405


def judgeLongCross(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> Finding:
    p_id = ("S-403", "長期線とのデッドクロス")
    p_stop = stop(*p_id, x_rules, "moving_average", "dead_cross")
    if p_stop:
        return p_stop
    p_judge = len(x_series.days) - 1
    p_isMet, p_values, p_reason = findDeadCross(
        x_series, x_indicators.short, x_indicators.long, "長期線", x_rules, p_judge
    )
    if p_isMet is None:
        return lack(*p_id, p_reason)
    return decide(*p_id, p_isMet, *p_values)


def judgeMiddleCross(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> Finding:
    p_id = ("S-405", "25日線割れとデッドクロス")
    p_stop = stop(*p_id, x_rules, "moving_average", "dead_cross")
    if p_stop:
        return p_stop
    p_judge = len(x_series.days) - 1
    p_isMet, p_values, p_reason = isBelowMiddle(
        x_series, x_indicators, x_rules, p_judge
    )
    if p_isMet is None:
        return lack(*p_id, p_reason)
    return decide(*p_id, p_isMet, *p_values)


def isBelowMiddle(x_series, x_indicators, x_rules, x_index):
    """x_index の日に S-405 の条件に当てはまるか。(当否, 値, 理由)。"""
    p_middle = x_indicators.middle
    p_close = x_series.days[x_index].close
    p_line = p_middle.values[x_index]
    if p_close is None or p_line is None:
        p_reason = describeLack(p_middle.runs, x_index, p_middle.need)
        return None, (), f"{describeLine(p_middle, '中期線')}：{p_reason}"
    p_closeValue = Value("終値", p_close, PRICE)
    if p_close >= p_line:
        return False, (p_closeValue, Value(f"{p_middle.need}日線", p_line, PRICE)), None
    p_isMet, p_values, p_reason = findDeadCross(
        x_series, x_indicators.short, p_middle, "中期線", x_rules, x_index
    )
    return p_isMet, (p_closeValue, *p_values), p_reason


def findDeadCross(x_series, x_short: Column, x_line: Column, x_name, x_rules, x_index):
    """x_index の日に、短期線が相手の線とデッドクロスした後か。(当否, 値, 理由)。

    交差は、dead_cross.within 日前以降のものだけを見る。
    """
    p_within = x_rules.get("dead_cross").values["within"]

    # 短期線は、相手の線が出る日には必ず出る。
    def explain(x_back):
        p_reason = describeLack(x_line.runs, x_index, x_line.need + x_back)
        return f"{describeLine(x_line, x_name)}：{p_reason}"

    p_values = ()
    for back in range(p_within + 2):
        p_index = x_index - back
        p_shortValue = x_short.values[p_index] if p_index >= 0 else None
        p_lineValue = x_line.values[p_index] if p_index >= 0 else None
        if p_shortValue is None or p_lineValue is None:
            # 要る日数は、見る日の全部がそろう日数で書く。
            return None, (), explain(p_within + 1 if back else 0)
        if back == 0:
            p_values = (
                Value(f"{x_short.need}日線", p_shortValue, PRICE),
                Value(f"{x_line.need}日線", p_lineValue, PRICE),
            )
        if p_shortValue >= p_lineValue:
            # 上にいた最も新しい日。その次の日に交差した。
            if back == 0:
                return False, p_values, None
            p_date = x_series.days[p_index + 1].date
            return True, (*p_values, Value("交差した日", p_date, DATE)), None
    return False, p_values, None


def describeLine(x_column: Column, x_name: str) -> str:
    return f"{x_name}（{x_column.need}日）"


# S-404


@dataclass(frozen=True)
class Divergence:
    """終値の山が高くなり、RSI の山が低くなった2つの山。"""

    laterPeak: int
    # 下値ライン。2つの山の間の最も低い終値。
    line: Decimal
    values: tuple[Value, ...]


def findDivergence(x_series: PriceSeries, x_indicators: Indicators, x_rules):
    """判定日までの新しい2つの山のダイバージェンス。(あれば Divergence, 理由)。

    どちらも None なら、確かめられたが、なかった。
    """
    p_window = x_rules.get("divergence").values["window"]
    p_judge = len(x_series.days) - 1
    p_rsi = x_indicators.rsi
    p_closes = [day.close for day in x_series.days]
    p_runs = countRuns(p_closes)
    # 期間の最も古い日が山かどうかは、その前の日も見て決める。
    p_need = p_window + x_rules.get("peak").values["side_days"]
    if p_runs[p_judge] < p_need:
        return None, describeLack(p_runs, p_judge, p_need)
    p_peaks = [peak for peak in x_indicators.closePeaks if peak > p_judge - p_window]
    if len(p_peaks) < 2:
        return None, None
    p_first, p_second = p_peaks[-2:]
    if p_rsi.values[p_first] is None:
        return None, f"RSI：{p_rsi.explain(p_judge, p_judge - p_first)}"
    if (
        p_closes[p_second] <= p_closes[p_first]
        or p_rsi.values[p_second] >= p_rsi.values[p_first]
    ):
        return None, None
    p_line = min(p_closes[p_first + 1 : p_second])
    p_values = tuple(
        value
        for name, index in (("前", p_first), ("後", p_second))
        for value in (
            Value(f"{name}の山の日", x_series.days[index].date, DATE),
            Value(f"{name}の山の終値", p_closes[index], PRICE),
            Value(f"{name}の山の RSI", p_rsi.values[index], NUMBER),
        )
    )
    p_values += (Value("下値ライン", p_line, PRICE),)
    return Divergence(p_second, p_line, p_values), None


def judgeDivergence(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> Finding:
    p_id = ("S-404", "ダイバージェンス後の下値ライン割れ")
    p_stop = stop(*p_id, x_rules, "rsi", "peak", "divergence")
    if p_stop:
        return p_stop
    p_divergence, p_reason = findDivergence(x_series, x_indicators, x_rules)
    if p_reason:
        return lack(*p_id, p_reason)
    if p_divergence is None:
        return decide(*p_id, False)
    p_close = x_series.close
    return decide(
        *p_id,
        p_close < p_divergence.line,
        *p_divergence.values,
        Value("終値", p_close, PRICE),
    )


# S-503


def judgeExit(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> tuple[Finding, ...]:
    """トレンド終了の3つのサイン。「当てはまる」は、サインが出ていること。"""
    p_ruleId = "S-503"
    p_signs = (
        (
            "ダイバージェンス後の下値ライン割れ",
            ("rsi", "peak", "divergence"),
            findLineBreak,
        ),
        (
            "25日線割れとデッドクロス",
            ("moving_average", "dead_cross"),
            findMiddleBreak,
        ),
        ("上方向のバンドウォークの終わり", ("bollinger", "band_walk"), findWalkEnd),
    )
    p_findings = []
    for label, keys, find in p_signs:
        p_finding = stop(p_ruleId, label, x_rules, *keys, "signal")
        if p_finding is None:
            p_within = x_rules.get("signal").values["within"]
            p_index, p_values, p_reason = find(
                x_series, x_indicators, x_rules, p_within
            )
            if p_reason:
                p_finding = lack(p_ruleId, label, p_reason)
            elif p_index is None:
                p_finding = decide(p_ruleId, label, False)
            else:
                p_date = Value("サインの日", x_series.days[p_index].date, DATE)
                p_finding = decide(p_ruleId, label, True, p_date, *p_values)
        p_findings.append(p_finding)
    return tuple(p_findings)


# 次の3つは、(直近 x_within 日の中のサインの日, 値, 確かめられない理由) を返す。


def findLineBreak(x_series, x_indicators, x_rules, x_within):
    p_divergence, p_reason = findDivergence(x_series, x_indicators, x_rules)
    if p_divergence is None:
        return None, (), p_reason
    p_judge = len(x_series.days) - 1
    for index in range(p_divergence.laterPeak + 1, p_judge + 1):
        if x_series.days[index].close < p_divergence.line:
            # 初めて下回った日だけを見る。
            p_found = index if index > p_judge - x_within else None
            return p_found, p_divergence.values, None
    return None, (), None


def findMiddleBreak(x_series, x_indicators, x_rules, x_within):
    p_judge = len(x_series.days) - 1
    p_firstReason = None
    # 日ごとの (当否, 値, 理由)。新しい順で、最後は期間の前の日。
    p_states = []
    for back in range(x_within + 1):
        if back > p_judge:
            p_middle = x_indicators.middle
            p_reason = describeLack(p_middle.runs, p_judge, p_middle.need + x_within)
            p_states.append((None, (), p_reason))
            continue
        p_states.append(isBelowMiddle(x_series, x_indicators, x_rules, p_judge - back))
    for back in range(x_within):
        p_isMet, p_values, p_reason = p_states[back]
        p_isMetBefore, _, p_reasonBefore = p_states[back + 1]
        if p_isMet and p_isMetBefore is False:
            return p_judge - back, p_values, None
        p_firstReason = p_firstReason or p_reason or p_reasonBefore
    return None, (), p_firstReason


def findWalkEnd(x_series, x_indicators, x_rules, x_within):
    """バンドウォークの後、終値が内側の線を初めて下回った日。"""
    p_bandValues = x_rules.get("band_walk").values
    p_walk = BandWalk(x_series, x_indicators, p_bandValues, 1)
    p_judge = len(x_series.days) - 1
    p_isLacking = False
    for back in range(x_within):
        p_end = p_judge - back
        p_isAbove = p_walk.isOutside(p_end, "end_sigma") if p_end >= 0 else None
        if p_isAbove is None:
            p_isLacking = True
        if p_isAbove is not False:
            continue
        # 内側の線より上に続けていた間に、バンドウォークの日があったか。
        p_index = p_end - 1
        while p_index >= 0 and p_walk.isOutside(p_index, "end_sigma"):
            p_isWalking = p_walk.isWalking(p_index)
            if p_isWalking:
                p_line = p_walk.getLine(p_end, "end_sigma")
                return (
                    p_end,
                    (
                        Value("バンドウォークの日", x_series.days[p_index].date, DATE),
                        Value("その日の終値", x_series.days[p_end].close, PRICE),
                        Value(f"+{p_bandValues['end_sigma']}σ", p_line, PRICE),
                    ),
                    None,
                )
            if p_isWalking is None:
                break
            p_index -= 1
        if p_index < 0 or p_walk.isOutside(p_index, "end_sigma") is not False:
            p_isLacking = True
    return None, (), p_walk.explain(p_judge, x_within) if p_isLacking else None


# S-406


def judgeBase(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> Finding:
    """下方向のバンドウォークが終わった後の、4つの工程がそろったか。"""
    p_id = ("S-406", "バンドウォーク終了の4つの工程")
    p_stop = stop(
        *p_id,
        x_rules,
        "S-406",
        "bollinger",
        "band_walk",
        "moving_average",
        "macd",
        "parabolic",
        "signal",
    )
    if p_stop:
        return p_stop
    p_values = []

    def fail(x_reason):
        return Finding(*p_id, NOT_MET, tuple(p_values), x_reason)

    def addDate(x_name, x_index):
        p_values.append(Value(x_name, x_series.days[x_index].date, DATE))

    p_ruleValues = x_rules.get("S-406").values
    p_judge = len(x_series.days) - 1
    p_walk = BandWalk(x_series, x_indicators, x_rules.get("band_walk").values, -1)

    # ① 前にバンドウォークがあり、今は終わっている。
    p_walkEnd = None
    for back in range(p_ruleValues["walk_within"] + 1):
        p_index = p_judge - back
        p_isWalking = p_walk.isWalking(p_index) if p_index >= 0 else None
        if p_isWalking is None:
            return lack(*p_id, p_walk.explain(p_judge, p_ruleValues["walk_within"]))
        if p_isWalking:
            p_walkEnd = p_index
            break
    if p_walkEnd is None:
        p_within = p_ruleValues["walk_within"]
        return fail(f"{p_within}日前以降に下方向のバンドウォークがない")
    addDate("最後のバンドウォークの日", p_walkEnd)
    if p_walkEnd == p_judge:
        return fail("判定日もバンドウォークが続いている")

    # ② 日柄調整。直近の日数の間、それまでの安値を更新していない。
    p_baseDays = p_ruleValues["base_days"]
    p_lows = [day.low for day in x_series.days[p_walkEnd:]]
    if None in p_lows:
        p_date = x_series.days[p_walkEnd + p_lows.index(None)].date
        return lack(*p_id, f"安値の値がない日がある（{p_date.isoformat()}）")
    if len(p_lows) <= p_baseDays:
        return fail(f"日柄調整（{p_baseDays}日）が済んでいない")
    p_recentLow = min(p_lows[-p_baseDays:])
    p_earlierLow = min(p_lows[:-p_baseDays])
    p_values += [
        Value(f"直近{p_baseDays}日の安値", p_recentLow, PRICE),
        Value("それまでの安値", p_earlierLow, PRICE),
    ]
    if p_recentLow < p_earlierLow:
        return fail(f"日柄調整（{p_baseDays}日）の間に安値を更新した")

    # ③ パラボリックと MACD の転換。
    p_turns = []
    for column, states, name in (
        (
            x_indicators.isRising,
            x_indicators.isRising.values,
            "パラボリックが上向きに変わった",
        ),
        (x_indicators.signal, listAbove(x_indicators), "MACD がシグナルを上に抜けた"),
    ):
        p_turn, p_isLacking = findTurn(states, p_judge, p_walkEnd)
        if p_isLacking:
            p_reason = describeLack(
                column.runs, p_judge, column.need + p_judge - p_walkEnd
            )
            return lack(*p_id, p_reason)
        if p_turn is None:
            return fail(f"{name}状態が、バンドウォークの後から続いていない")
        addDate(f"{name}日", p_turn)
        p_turns.append(p_turn)
    p_parabolicTurn = p_turns[0]
    p_center = x_indicators.center.values[p_parabolicTurn]
    if x_series.days[p_parabolicTurn].close >= p_center:
        return fail("パラボリックの転換が中央線より下でない")

    # ④ ①〜③がそろった後、25日線まで戻って間もない。
    p_middle = x_indicators.middle
    p_lineName = f"{p_middle.need}日線"
    p_isBack = [
        x_series.days[index].close >= p_middle.values[index]
        for index in range(max(p_turns), p_judge + 1)
    ]
    if not p_isBack[-1]:
        return fail(f"判定日の終値が{p_lineName}より下")
    p_return = max(p_turns) + p_isBack.index(True)
    addDate(f"{p_lineName}に戻った日", p_return)
    p_within = x_rules.get("signal").values["within"]
    if p_return <= p_judge - p_within:
        return fail(f"{p_lineName}に戻った日が直近{p_within}日より前")
    return decide(*p_id, True, *p_values)


def listAbove(x_indicators: Indicators) -> list[bool | None]:
    """日ごとの、MACD がシグナルより上か。"""
    return [
        None if macd is None or signal is None else macd > signal
        for macd, signal in zip(
            x_indicators.macd.values, x_indicators.signal.values, strict=True
        )
    ]


def findTurn(x_states, x_judge: int, x_after: int) -> tuple[int | None, bool]:
    """判定日まで続く状態が始まった日。x_after の日までに始まっていれば None。

    2つ目は、値がなくて確かめられないか。
    """
    for index in range(x_judge, x_after, -1):
        if x_states[index] is None or (x_states[index] and x_states[index - 1] is None):
            return None, True
        if not x_states[index]:
            return None, False
        if not x_states[index - 1]:
            return index, False
    return None, False


# S-407


# バンド幅は、+2σ と −2σ の間で測る。
BAND_WIDTH_SIGMAS = 2


def judgeCross(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> Finding:
    """RSI の上値ライン抜けと、MACD のゴールデンクロスが、ほぼ同時か。"""
    p_id = ("S-407", "RSI の上値ライン抜けと MACD のゴールデンクロス")
    p_stop = stop(*p_id, x_rules, "S-407", "rsi", "macd", "peak", "signal", "bollinger")
    if p_stop:
        return p_stop
    p_judge = len(x_series.days) - 1
    p_gap = x_rules.get("S-407").values["gap_days"]
    # 後の方の日の範囲と、2つの日を探す範囲。
    p_within = x_rules.get("signal").values["within"]
    p_backs = range(p_within + p_gap)
    p_isAbove = listAbove(x_indicators)
    p_width = findBandWidth(x_indicators, p_judge)
    if p_isAbove[p_judge] is False:
        p_reason = "判定日の MACD がシグナルより上でない"
        return Finding(*p_id, NOT_MET, p_width, p_reason)
    if p_judge <= p_backs[-1] or any(
        p_isAbove[p_judge - back - 1] is None for back in p_backs
    ):
        p_column = x_indicators.signal
        p_reason = describeLack(p_column.runs, p_judge, p_column.need + len(p_backs))
        return lack(*p_id, p_reason)
    p_sideDays = x_rules.get("peak").values["side_days"]
    p_macdDays = [
        p_judge - back
        for back in p_backs
        if p_isAbove[p_judge - back] and not p_isAbove[p_judge - back - 1]
    ]
    p_rsiDays = [
        p_judge - back
        for back in p_backs
        if isBreakout(x_indicators, p_judge - back, p_sideDays)
    ]
    p_pairs = [
        (rsiDay, macdDay)
        for rsiDay in p_rsiDays
        for macdDay in p_macdDays
        if abs(rsiDay - macdDay) <= p_gap and max(rsiDay, macdDay) > p_judge - p_within
    ]
    if not p_pairs:
        return Finding(*p_id, NOT_MET, p_width)
    p_rsiDay, p_macdDay = max(p_pairs, key=max)
    return decide(
        *p_id,
        True,
        Value("RSI が上値ラインを抜けた日", x_series.days[p_rsiDay].date, DATE),
        Value("MACD がシグナルを上に抜けた日", x_series.days[p_macdDay].date, DATE),
        *p_width,
    )


def isBreakout(x_indicators: Indicators, x_index: int, x_sideDays: int) -> bool:
    """RSI が、その日までに決まった最も新しい山の値を上に抜けた日か。"""
    p_peaks = [peak for peak in x_indicators.rsiPeaks if peak + x_sideDays <= x_index]
    if not p_peaks:
        return False
    p_rsi = x_indicators.rsi.values
    return p_rsi[x_index - 1] <= p_rsi[p_peaks[-1]] < p_rsi[x_index]


def findBandWidth(x_indicators: Indicators, x_index: int) -> tuple[Value, ...]:
    p_center = x_indicators.center.values[x_index]
    if not p_center:
        return ()
    p_sigma = x_indicators.sigma.values[x_index]
    p_width = 2 * BAND_WIDTH_SIGMAS * p_sigma / p_center
    return (Value("バンド幅", p_width, PERCENT),)


@dataclass(frozen=True)
class Conditions:
    """1社の全部の条件。"""

    # S-302 の3つ。
    supply: tuple[Finding, ...]
    # S-401。
    crash: Finding
    # S-402〜S-405。
    avoid: tuple[Finding, ...]
    # S-406 と S-407。
    entry: tuple[Finding, ...]
    # S-503 の3つのサイン。
    exit: tuple[Finding, ...]


def judgeAll(
    x_series: PriceSeries,
    x_indicators: Indicators,
    x_margins: Sequence[MarginRow],
    x_isOutOfPlan: bool,
    x_rules: TimingRules,
) -> Conditions:
    p_inputs = (x_series, x_indicators, x_rules)
    return Conditions(
        supply=(
            judgeMargin(x_series.judgeDate, x_margins, x_isOutOfPlan, x_rules),
            judgeHighPassed(x_series, x_rules),
            judgeLending(x_rules),
        ),
        crash=judgeCrash(x_series, x_rules),
        avoid=(
            judgeBandWalk(*p_inputs),
            judgeLongCross(*p_inputs),
            judgeDivergence(*p_inputs),
            judgeMiddleCross(*p_inputs),
        ),
        entry=(judgeBase(*p_inputs), judgeCross(*p_inputs)),
        exit=judgeExit(*p_inputs),
    )
