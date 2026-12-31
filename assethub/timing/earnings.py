"""四半期の業績、会社の予想と修正の履歴、進み具合（006-SPEC-13〜15）。

J-Quants の決算の要約の四半期の数字は、期首からの累計。
"""

from dataclasses import dataclass
from datetime import date
from operator import sub

from assethub.evaluate import figures
from assethub.integrations.jquants import StatementRow
from assethub.timing import judging

QUARTERS = ("1Q", "2Q", "3Q", "FY")
# (見出し, 実績の項目, 今期の予想の項目, 来期の予想の項目, 単位)。
PROFIT_ITEMS = (
    ("売上高", "Sales", "FSales", "NxFSales", figures.YEN),
    ("営業利益", "OP", "FOP", "NxFOP", figures.YEN),
    ("経常利益", "OdP", "FOdP", "NxFOdP", figures.YEN),
    ("純利益", "NP", "FNP", "NxFNp", figures.YEN),
)
FORECAST_ITEMS = (
    *PROFIT_ITEMS,
    ("1株利益", "EPS", "FEPS", "NxFEPS", figures.PRICE),
    ("1株配当", "DivAnn", "FDivAnn", "NxFDivAnn", figures.PRICE),
)
# 中間期（2Q までの累計）の予想。会社が中間期の予想だけを直すことがある。
HALF_ITEMS = tuple(
    (label, actual, f"{current}2Q", f"{following}2Q", unit)
    for label, actual, current, following, unit in FORECAST_ITEMS[:-1]
)
# レポートに出す四半期の数。
SHOWN_QUARTERS = 9
NO_VALUE = "開示に値がない"
NO_PREVIOUS = "前の四半期の累計がない"
FIRST = "最初の予想"
UNCHANGED = "変更なし"
DOC_LABELS = (
    ("EarnForecastRevision", "業績予想の修正"),
    ("DividendForecastRevision", "配当予想の修正"),
    ("REITDividendForecastRevision", "分配金予想の修正"),
    ("REITEarnForecastRevision", "業績予想の修正"),
)


@dataclass(frozen=True)
class Quarter:
    fyEnd: date
    # 1Q、2Q、3Q、FY。
    kind: str
    row: StatementRow
    # PROFIT_ITEMS の順。
    totals: tuple[figures.Figure, ...]
    singles: tuple[figures.Figure, ...]
    # 営業利益率（累計、四半期だけ）。
    totalMargin: figures.Figure
    singleMargin: figures.Figure


@dataclass(frozen=True)
class Forecast:
    """開示1件の、1つの決算期の予想（通期か中間期）。"""

    fyEnd: date
    row: StatementRow
    # 通期は FORECAST_ITEMS、中間期は HALF_ITEMS の順。
    values: tuple[figures.Figure, ...]
    # 同じ決算期の前の予想からの変化。
    change: str


@dataclass(frozen=True)
class Progress:
    """最新の四半期の累計÷通期の予想。"""

    quarter: Quarter
    forecast: Forecast
    # PROFIT_ITEMS の順。
    rates: tuple[figures.Figure, ...]


@dataclass(frozen=True)
class Earnings:
    # 新しい順。
    quarters: tuple[Quarter, ...]
    # 決算期の新しい順、その中は開示の新しい順。
    forecasts: tuple[Forecast, ...]
    # 中間期の予想。並びは同じ。
    halfForecasts: tuple[Forecast, ...]
    progress: Progress | None
    # 前の年の同じ時期の開示から見た、次の決算の開示の目安。
    nextHint: str | None


def buildEarnings(x_rows: tuple[StatementRow, ...], x_today: date) -> Earnings:
    """x_rows は開示の古い順。"""
    with figures.exactContext():
        p_quarters = buildQuarters(x_rows)
        p_forecasts = buildForecasts(x_rows, FORECAST_ITEMS)
        return Earnings(
            p_quarters[:SHOWN_QUARTERS],
            p_forecasts,
            buildForecasts(x_rows, HALF_ITEMS),
            buildProgress(p_quarters, p_forecasts),
            hintNext(p_quarters, x_today),
        )


def isResult(x_row: StatementRow) -> bool:
    return "FinancialStatements" in x_row.doc_type


def describeDocument(x_row: StatementRow) -> str:
    """開示の種類。知らない種類は、もとの名前のまま。"""
    for prefix, label in DOC_LABELS:
        if x_row.doc_type.startswith(prefix):
            return label
    if isResult(x_row):
        return f"決算短信（{x_row.period_type}）"
    return x_row.doc_type


def read(x_row: StatementRow | None, x_item: str) -> figures.Figure:
    if x_row is None or x_item not in x_row.numbers:
        return figures.Figure(None, figures.MISSING, NO_VALUE)
    return figures.Figure(x_row.numbers[x_item], figures.HAS_VALUE)


def buildQuarters(x_rows) -> tuple[Quarter, ...]:
    """新しい順。同じ四半期の開示が2件以上あれば、新しいほう。"""
    p_rows = {
        (row.fy_end, QUARTERS.index(row.period_type)): row
        for row in x_rows
        if isResult(row) and row.fy_end and row.period_type in QUARTERS
    }
    p_quarters = []
    for (fyEnd, number), row in sorted(p_rows.items(), reverse=True):
        p_totals = tuple(read(row, each[1]) for each in PROFIT_ITEMS)
        p_singles = p_totals
        if number:
            p_previous = p_rows.get((fyEnd, number - 1))
            p_singles = tuple(
                subtract(total, p_previous, each[1])
                for total, each in zip(p_totals, PROFIT_ITEMS, strict=True)
            )
        p_quarters.append(
            Quarter(
                fyEnd,
                QUARTERS[number],
                row,
                p_totals,
                p_singles,
                figures.ratio(p_totals[1], p_totals[0]),
                figures.ratio(p_singles[1], p_singles[0]),
            )
        )
    return tuple(p_quarters)


def subtract(x_total, x_previous, x_item) -> figures.Figure:
    """累計から、前の四半期までの累計を引く。"""
    if x_previous is None:
        return figures.Figure(None, figures.MISSING, NO_PREVIOUS)
    return figures.combine(sub, x_total, read(x_previous, x_item))


def buildForecasts(x_rows, x_items) -> tuple[Forecast, ...]:
    p_forecasts = []
    p_latest = {}
    for row in x_rows:
        for fyEnd, column in ((row.fy_end, 2), (row.next_fy_end, 3)):
            p_values = tuple(read(row, each[column]) for each in x_items)
            if fyEnd is None or all(each.value is None for each in p_values):
                continue
            p_change = describeChange(x_items, p_latest.get(fyEnd), p_values)
            p_forecasts.append(Forecast(fyEnd, row, p_values, p_change))
            # 配当だけの修正などで空の項目は、前の予想を引き継いで比べる。
            p_before = p_latest.get(fyEnd, p_values)
            p_latest[fyEnd] = tuple(
                before if value.value is None else value
                for before, value in zip(p_before, p_values, strict=True)
            )
    # 並べ替えは安定なので、同じ決算期の中は開示の新しい順のまま。
    p_forecasts.reverse()
    return tuple(sorted(p_forecasts, key=lambda x_each: x_each.fyEnd, reverse=True))


def describeChange(x_items, x_before, x_values) -> str:
    """前の予想から変わった項目と、変わった割合。"""
    if x_before is None:
        return FIRST
    p_changes = []
    for item, before, value in zip(x_items, x_before, x_values, strict=True):
        if value.value is None or value.value == before.value:
            continue
        if before.value is None:
            p_changes.append(f"{item[0]} 新しく開示")
            continue
        p_direction = "上方" if value.value > before.value else "下方"
        p_text = f"{item[0]} {p_direction}"
        if before.value > 0:
            p_rate = judging.formatPercent(abs(value.value / before.value - 1))
            p_text += f" {p_rate}"
        p_changes.append(p_text)
    return "、".join(p_changes) or UNCHANGED


def buildProgress(x_quarters, x_forecasts) -> Progress | None:
    """最新の決算が通期なら、進み具合はない。"""
    if not x_quarters or x_quarters[0].kind == "FY":
        return None
    p_quarter = x_quarters[0]
    # 新しい順に見て、項目ごとに最後に開示された予想を使う。
    p_same = [each for each in x_forecasts if each.fyEnd == p_quarter.fyEnd]
    if not p_same:
        return None
    p_rates = []
    for index, total in enumerate(p_quarter.totals):
        p_forecast = next(
            (each.values[index] for each in p_same if each.values[index].value),
            p_same[0].values[index],
        )
        p_rates.append(figures.ratio(total, p_forecast))
    return Progress(p_quarter, p_same[0], tuple(p_rates))


def hintNext(x_quarters, x_today) -> str | None:
    """次の四半期の、前の年の開示日。会社の予定ではない。"""
    if not x_quarters:
        return None
    p_latest = x_quarters[0]
    p_isLast = p_latest.kind == "FY"
    p_kind = "1Q" if p_isLast else QUARTERS[QUARTERS.index(p_latest.kind) + 1]
    p_year = p_latest.fyEnd.year - (0 if p_isLast else 1)
    p_found = next(
        (
            each
            for each in x_quarters
            if each.kind == p_kind and each.fyEnd.year == p_year
        ),
        None,
    )
    if p_found is None:
        return None
    p_day = judging.addMonths(p_found.row.disc_date, 12)
    p_text = f"前の年の{p_kind}の開示は{p_found.row.disc_date}"
    # 同じ時期が過ぎていれば、目安にしない。
    if p_day < x_today:
        return f"{p_text}。今年の同じ日は過ぎている（timing fetch で取り直す）"
    return f"{p_text}。今年も同じころなら{p_day}ごろ"
