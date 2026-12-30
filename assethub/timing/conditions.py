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

    def explain(x_back):
        p_reason = x_line.explain(x_index, x_back) or x_short.explain(x_index, x_back)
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
