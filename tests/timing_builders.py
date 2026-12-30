"""006: 架空のルールのファイルと、狙った条件になる架空の株価を作る。"""

from datetime import date, timedelta
from decimal import Decimal

from assethub.data import store
from assethub.timing import rules

# 架空の株価の最後の日（木曜）。
LAST_DAY = date(2026, 12, 24)

# spec §3「context/rules-params.yaml に足す項目」。
TIMING_LINES = {
    "moving_average": "{short: 5, middle: 25, long: 75}",
    "bollinger": "{days: 25}",
    "rsi": "{days: 14}",
    "macd": "{fast: 12, slow: 26, signal: 9}",
    "ichimoku": "{conversion: 9, base: 26, span: 52}",
    "parabolic": "{step: 0.02, max: 0.20}",
    "band_walk": "{window: 5, min_days: 3, sigma: 2, end_sigma: 1}",
    "dead_cross": "{within: 25}",
    "peak": "{side_days: 5}",
    "divergence": "{window: 60}",
    "signal": "{within: 5}",
    "stale_price": "{over_days: 7}",
}
RULE_LINES = {
    "S-302": "{ratio_below: 1.0, high_months: 12, passed_months: 6}",
    "S-401": "{one_day_drop: 0.05, three_day_drop: 0.10, wait_days: 3}",
    "S-406": "{walk_within: 60, base_days: 10}",
    "S-407": "{gap_days: 3}",
    "S-501": "{sigmas: [2, 3, 4]}",
    "S-505": "{short_loss: 0.08}",
}


def buildParamsText(x_changes=None):
    """timing の項目と S-xxx の行。x_changes は {項目名: 書く文字 か None（消す）}。"""
    p_changes = x_changes or {}

    def buildLines(x_lines, x_indent):
        p_lines = {
            **x_lines,
            **{key: p_changes[key] for key in x_lines if key in p_changes},
        }
        return "".join(
            f"{x_indent}{key}: {line}\n"
            for key, line in p_lines.items()
            if line is not None
        )

    return "timing:\n" + buildLines(TIMING_LINES, "  ") + buildLines(RULE_LINES, "")


def buildRuleDocument(x_removed=()):
    """rules-sho.md。x_removed の番号の行は書かない。"""
    p_rows = [
        f"| {ruleId} | 判定 | 架空の文 {ruleId} |"
        for ruleId in rules.TEXT_IDS
        if ruleId not in x_removed
    ]
    p_head = ["---", "version: 3", "---", "", "| ID | 区分 | ルール |"]
    return "\n".join([*p_head, "| --- | --- | --- |", *p_rows, ""])


def saveTimingContext(x_contextDir, x_changes=None, x_removed=()):
    """timing が読む2つのファイル。rules-params.yaml があれば、後ろに足す。"""
    x_contextDir.mkdir(parents=True, exist_ok=True)
    p_params = x_contextDir / "rules-params.yaml"
    p_before = (
        p_params.read_text(encoding="utf-8") if p_params.exists() else "version: 3\n"
    )
    p_params.write_text(p_before + buildParamsText(x_changes), encoding="utf-8")
    (x_contextDir / "rules-sho.md").write_text(
        buildRuleDocument(x_removed), encoding="utf-8"
    )


def buildTimingRules(x_dir, x_changes=None, x_removed=()):
    saveTimingContext(x_dir, x_changes, x_removed)
    return rules.readTimingRules(x_dir)


def listDays(x_count, x_last=LAST_DAY):
    """x_last までの、土日を除いた x_count 日。古い順。"""
    p_days = []
    p_day = x_last
    while len(p_days) < x_count:
        if p_day.weekday() < 5:
            p_days.append(p_day)
        p_day -= timedelta(days=1)
    return p_days[::-1]


def toDecimal(x_value):
    return None if x_value is None else Decimal(str(x_value))


def buildBars(x_closes, x_width=0, x_last=LAST_DAY, x_factors=None):
    """終値の並びから四本値の並び。高値と安値は、終値から x_width だけ離す。

    終値が None の日は、四本値が全部ない（売買がない）日。
    x_factors は {何番目の日か: 調整の係数}。ほかの日は 1。
    """
    p_width = Decimal(str(x_width))
    p_bars = []
    for number, (day, close) in enumerate(
        zip(listDays(len(x_closes), x_last), x_closes, strict=True)
    ):
        p_close = toDecimal(close)
        p_high = None if p_close is None else p_close + p_width
        p_low = None if p_close is None else p_close - p_width
        p_factor = toDecimal((x_factors or {}).get(number, 1))
        p_bars.append(store.Bar(day, p_close, p_high, p_low, p_close, p_factor))
    return p_bars
