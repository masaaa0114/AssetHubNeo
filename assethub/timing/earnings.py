"""四半期の業績、会社の予想と修正の履歴、進捗率（006-SPEC-13〜15）。

J-Quants の決算の要約の四半期の数字は、期首からの累計。
"""

from dataclasses import dataclass
from datetime import date, timedelta
from operator import sub

from assethub.evaluate import figures, markdown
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
# レポートに出す四半期の数（3年分）と、予想の開示をさかのぼる月数。
SHOWN_QUARTERS = 12
FORECAST_MONTHS = 36
MONTHS_IN_YEAR = 12
RESULTS = "FinancialStatements"
NO_ROW = "開示がない"
NO_VALUE = "開示に値がない"
NOT_APPLICABLE = "該当なし"
NO_PREVIOUS = "前の四半期の累計がない"
NO_YEAR_AGO = "前の年の同じ四半期の3か月分がない"
OTHER_BASIS = "会計基準か連結・単体が違う"
WITHDRAWN = "業績の予想なしに変わった"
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
    # 開示が抜けた四半期は None。
    row: StatementRow | None
    # PROFIT_ITEMS の順。期首からの累計、3か月分、3か月分の前の年との差。
    totals: tuple[figures.Figure, ...]
    singles: tuple[figures.Figure, ...]
    differences: tuple[figures.Figure, ...]
    # 営業利益率（累計、3か月分）。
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


def buildEarnings(x_rows: tuple[StatementRow, ...], x_today: date) -> Earnings:
    """x_rows は開示の古い順。"""
    with figures.exactContext():
        p_quarters = buildQuarters(x_rows)
        p_forecasts = buildForecasts(x_rows, FORECAST_ITEMS)
        p_halves = buildForecasts(x_rows, HALF_ITEMS)
        p_start = judging.addMonths(x_today, -FORECAST_MONTHS)

        def pickRecent(x_forecasts):
            return tuple(each for each in x_forecasts if each.row.disc_date > p_start)

        return Earnings(
            p_quarters,
            pickRecent(p_forecasts),
            pickRecent(p_halves),
            buildProgress(p_quarters, p_forecasts),
        )


def isResult(x_row: StatementRow) -> bool:
    return RESULTS in x_row.doc_type


def describeDocument(x_row: StatementRow) -> str:
    """開示の種類。知らない種類は、もとの名前のまま。"""
    for prefix, label in DOC_LABELS:
        if x_row.doc_type.startswith(prefix):
            return label
    if isResult(x_row):
        return f"決算短信（{x_row.period_type}）"
    return x_row.doc_type


def getBasis(x_row: StatementRow) -> str:
    """連結か単体かと、会計基準。開示の種類の、決算の名前より後ろ。"""
    return x_row.doc_type.partition(RESULTS)[2]


def read(x_row: StatementRow | None, x_item: str) -> figures.Figure:
    if x_row is None:
        return figures.Figure(None, figures.MISSING, NO_ROW)
    if x_item in x_row.numbers:
        return figures.Figure(x_row.numbers[x_item], figures.HAS_VALUE)
    if x_item == "OdP" and isResult(x_row) and not x_row.doc_type.endswith("_JP"):
        return figures.Figure(None, NOT_APPLICABLE, "日本基準でない決算")
    return figures.Figure(None, figures.MISSING, NO_VALUE)


def countMonths(x_day: date) -> int:
    """年月の通し番号。月末の日の違い（うるう年）を見ない。"""
    return x_day.year * MONTHS_IN_YEAR + x_day.month - 1


def toMonthEnd(x_months: int) -> date:
    p_year, p_month = divmod(x_months + 1, MONTHS_IN_YEAR)
    return date(p_year, p_month + 1, 1) - timedelta(days=1)


def buildQuarters(x_rows) -> tuple[Quarter, ...]:
    """新しい順に SHOWN_QUARTERS 個。開示が抜けた四半期も入れる。

    同じ四半期の開示が2件以上あれば、新しいほう。
    """
    p_rows = {
        (countMonths(row.fy_end), QUARTERS.index(row.period_type)): row
        for row in x_rows
        if isResult(row) and row.fy_end and row.period_type in QUARTERS
    }
    if not p_rows:
        return ()
    p_years = {year for year, _number in p_rows}
    p_keys = [max(p_rows)]
    while len(p_keys) < SHOWN_QUARTERS and p_keys[-1] > min(p_rows):
        p_keys.append(stepBack(p_keys[-1], p_years))
    return tuple(buildQuarter(key, p_rows) for key in p_keys)


def stepBack(x_key: tuple[int, int], x_years: set[int]) -> tuple[int, int]:
    """1つ前の四半期。決算月を変えた会社は、開示がある前の決算期へ移る。"""
    p_year, p_number = x_key
    if p_number:
        return p_year, p_number - 1
    p_before = p_year - MONTHS_IN_YEAR
    p_closer = [year for year in x_years if p_before < year < p_year]
    return max(p_closer, default=p_before), len(QUARTERS) - 1


def buildQuarter(x_key: tuple[int, int], x_rows) -> Quarter:
    p_row = x_rows.get(x_key)
    p_yearAgo = (x_key[0] - MONTHS_IN_YEAR, x_key[1])
    p_totals = tuple(read(p_row, each[1]) for each in PROFIT_ITEMS)
    p_singles = listSingles(x_key, x_rows)
    p_differences = tuple(
        subtract(single, p_row, before, x_rows.get(p_yearAgo), NO_YEAR_AGO)
        for single, before in zip(
            p_singles, listSingles(p_yearAgo, x_rows), strict=True
        )
    )
    return Quarter(
        toMonthEnd(x_key[0]) if p_row is None else p_row.fy_end,
        QUARTERS[x_key[1]],
        p_row,
        p_totals,
        p_singles,
        p_differences,
        figures.ratio(p_totals[1], p_totals[0]),
        figures.ratio(p_singles[1], p_singles[0]),
    )


def listSingles(x_key: tuple[int, int], x_rows) -> tuple[figures.Figure, ...]:
    """3か月分。累計から、同じ期の前の四半期までの累計を引く。"""
    p_year, p_number = x_key
    p_row = x_rows.get(x_key)
    p_totals = tuple(read(p_row, each[1]) for each in PROFIT_ITEMS)
    if not p_number:
        return p_totals
    p_before = x_rows.get((p_year, p_number - 1))
    return tuple(
        subtract(total, p_row, read(p_before, each[1]), p_before, NO_PREVIOUS)
        for total, each in zip(p_totals, PROFIT_ITEMS, strict=True)
    )


def subtract(x_figure, x_row, x_other, x_otherRow, x_reason) -> figures.Figure:
    """引き算。引く相手がないか、会計基準や連結・単体が違えば「データ不足」。"""
    if x_figure.status != figures.HAS_VALUE:
        return x_figure
    if x_otherRow is None or x_other.status != figures.HAS_VALUE:
        return figures.Figure(None, figures.MISSING, x_reason)
    if getBasis(x_row) != getBasis(x_otherRow):
        return figures.Figure(None, figures.MISSING, OTHER_BASIS)
    return figures.combine(sub, x_figure, x_other)


def buildForecasts(x_rows, x_items) -> tuple[Forecast, ...]:
    p_forecasts = []
    p_latest = {}
    for row in x_rows:
        for fyEnd, column in ((row.fy_end, 2), (row.next_fy_end, 3)):
            if fyEnd is None or (column == 2 and isHalfOver(row, x_items)):
                continue
            p_values = tuple(read(row, each[column]) for each in x_items)
            p_before = p_latest.get(fyEnd)
            p_isWithdrawn = column == 2 and isWithdrawn(row, p_values, p_before)
            if all(each.value is None for each in p_values) and not p_isWithdrawn:
                continue
            p_change = describeChange(x_items, p_before, p_values)
            if p_isWithdrawn:
                p_change = WITHDRAWN
                p_before = None
            p_forecasts.append(Forecast(fyEnd, row, p_values, p_change))
            # 配当だけの修正などで空の項目は、前の予想を引き継いで比べる。
            p_latest[fyEnd] = tuple(
                before if value.value is None else value
                for before, value in zip(p_before or p_values, p_values, strict=True)
            )
    # 並べ替えは安定なので、同じ決算期の中は開示の新しい順のまま。
    p_forecasts.reverse()
    return tuple(sorted(p_forecasts, key=lambda x_each: x_each.fyEnd, reverse=True))


def isHalfOver(x_row, x_items) -> bool:
    """中間期の予想は、2Q の決算より前の開示だけを見る。"""
    return x_items is HALF_ITEMS and isResult(x_row) and x_row.period_type != "1Q"


def isWithdrawn(x_row, x_values, x_before) -> bool:
    """期の途中の決算で、前にあった業績の予想が全部なくなったか。"""
    p_count = len(PROFIT_ITEMS)
    return (
        x_before is not None
        and isResult(x_row)
        and x_row.period_type != "FY"
        and any(each.value is not None for each in x_before[:p_count])
        and all(each.value is None for each in x_values[:p_count])
    )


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
        p_text += f"（前 {markdown.formatFigure(before, item[-1])}）"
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
