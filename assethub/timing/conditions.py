"""ルールの条件を、状態と使った値と日付にして出す（006-SPEC-09、006-SPEC-14）。

どの条件も、判定できないときに「当てはまらない」としない。
"""

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from assethub.data import disclosure_store
from assethub.evaluate.figures import PRICE, TIMES
from assethub.integrations.jquants import MarginRow
from assethub.timing.bars import PriceSeries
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
