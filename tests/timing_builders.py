"""006: 架空のルールのファイルと、狙った条件になる架空の株価を作る。"""

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from assethub.clock import JST
from assethub.data import store
from assethub.integrations import jquants
from assethub.timing import bars, indicators, rules, service
from tests import evaluate_builders, judge_builders
from tests.conftest import FakeClock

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


# どの条件にも当てはまらない株価と指標。日を指定して、一部だけを変えて使う。
NEUTRAL_CLOSE = 102
NEUTRAL_COLUMNS = {
    "short": (110, 5),
    "middle": (100, 25),
    "long": (90, 75),
    "center": (100, 25),
    "sigma": (5, 25),
    "rsi": (50, 15),
    "macd": (1, 26),
    "signal": (2, 34),
    "cloudTop": (120, 77),
    "cloudBottom": (80, 77),
    "sar": (130, 2),
    "isRising": (False, 2),
}


def fillDays(x_count, x_value, x_changes):
    """x_changes は {何日前か（判定日は0）: 値}。ほかの日は x_value。"""
    p_values = [x_value] * x_count
    for back, value in (x_changes or {}).items():
        p_values[x_count - 1 - back] = value
    return p_values


def buildPrices(x_changes=None, x_count=300, x_width=0, x_lows=None, x_highs=None):
    """終値、安値、高値を、何日前かで変えた株価の列。"""
    p_bars = buildBars(fillDays(x_count, NEUTRAL_CLOSE, x_changes), x_width)
    for name, changes in (("low", x_lows), ("high", x_highs)):
        for back, value in (changes or {}).items():
            p_index = x_count - 1 - back
            p_bars[p_index] = replace(p_bars[p_index], **{name: toDecimal(value)})
    return bars.buildSeries(p_bars)


def buildIndicators(x_series, x_closePeaks=(), x_rsiPeaks=(), **x_columns):
    """x_columns は {列の名前: {何日前か: 値} か None（列がない）}。山も何日前か。"""
    p_count = len(x_series.days)
    p_columns = {}
    for name, (value, need) in NEUTRAL_COLUMNS.items():
        p_changes = x_columns.get(name, {})
        if p_changes is None:
            p_columns[name] = None
            continue
        p_values = [
            item if item is None or isinstance(item, bool) else toDecimal(item)
            for item in fillDays(p_count, value, p_changes)
        ]
        # 値がないと指定した日は、株価も途切れていたことにする。
        p_inputs = [None if item is None else 1 for item in p_values]
        p_values[: need - 1] = [None] * min(need - 1, p_count)
        p_columns[name] = indicators.buildColumn(x_series, p_values, need, p_inputs)
    return indicators.Indicators(
        **p_columns,
        closePeaks=tuple(p_count - 1 - back for back in x_closePeaks),
        rsiPeaks=tuple(p_count - 1 - back for back in x_rsiPeaks),
    )


def buildMargins(x_long=100, x_short=200, x_date=LAST_DAY):
    return [jquants.MarginRow(x_date, x_date, toDecimal(x_long), toDecimal(x_short))]


def listLater(x_back, x_value):
    """x_back 日前から判定日まで、同じ値。"""
    return {back: x_value for back in range(x_back + 1)}


def buildBaseSeries(x_walkEnd=40, x_return=0, x_closes=None, x_lows=None, **x_columns):
    """S-406 の4つの工程がすべてそろう株価と指標。

    x_walkEnd 日前にバンドウォークが終わり、12日前にパラボリック、11日前に MACD が
    転換し、x_return 日前に25日線（100）へ戻る。
    """
    # 線の外側が3日あれば、終わりの日の後も2日はバンドウォークの日になる。
    p_closes = {back: 95 for back in range(x_return + 1, x_walkEnd + 1)}
    p_closes |= {x_walkEnd + day: 90 for day in (2, 3, 4)}
    p_series = buildPrices(p_closes | (x_closes or {}), x_lows=x_lows)
    p_columns = {
        "isRising": listLater(12, True),
        "macd": listLater(11, 3),
        **x_columns,
    }
    return p_series, buildIndicators(p_series, **p_columns)


def buildCrossSeries(x_rsiBack=1, x_macdBack=1, x_closes=None, **x_columns):
    """S-407 のサインが出る株価と指標。RSI の山は20日前で 60。"""
    p_series = buildPrices(x_closes)
    p_columns = {
        "rsi": {20: 60, **listLater(x_rsiBack, 65)},
        "macd": listLater(x_macdBack, 3),
        **x_columns,
    }
    return p_series, buildIndicators(p_series, x_rsiPeaks=(20,), **p_columns)


# ここから、命令を通したテストの保存データ。
RUN_TIME = datetime(2026, 12, 25, 10, 0, 0, tzinfo=JST)


def buildRunDeps(x_dataDir, x_now=RUN_TIME, x_changes=None, x_removed=()):
    """`timing` の命令の部品。ルールの3つのファイルも書く。"""
    judge_builders.saveJudgeContext(x_dataDir / "context")
    saveTimingContext(x_dataDir / "context", x_changes, x_removed)
    return service.Deps(x_dataDir, x_dataDir / "context", FakeClock(x_now))


def buildWaveBars(x_count=300, x_last=LAST_DAY):
    """上下しながら動く、どの日も値がある株価。"""
    p_closes = [1000 + (day * 37) % 41 - (day * 13) % 17 for day in range(x_count)]
    return buildBars(p_closes, x_width=5, x_last=x_last)


def saveBars(x_conn, x_code, x_bars, x_hasRange=True):
    """x_hasRange が False なら、高値と安値がまだ取られていない株価。"""
    p_rows = [
        jquants.PriceRow(
            bar.tradeDate,
            bar.close,
            bar.close,
            bar.adjFactor,
            **(
                {"open": bar.open, "high": bar.high, "low": bar.low}
                if x_hasRange
                else {}
            ),
        )
        for bar in x_bars
    ]
    store.save_prices(x_conn, x_code, p_rows, evaluate_builders.NOW)


def saveRunCompany(x_dataDir, x_code="8035", x_bars=None, x_sector="電気機器"):
    """財務と株価があり、価格の目安も出る会社。"""
    with evaluate_builders.openSavedDb(x_dataDir) as p_conn:
        judge_builders.savePricedCompany(p_conn, x_code, x_sector)
        # 一緒に入る1日分の株価は使わない。
        p_conn.execute("DELETE FROM price WHERE code = ?", (x_code,))
        saveBars(p_conn, x_code, buildWaveBars() if x_bars is None else x_bars)
